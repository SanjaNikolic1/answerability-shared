"""
Answerability check: can a question be answered with public data?

Combines the tools built so far:
    question -> plan (LLM)
    -> for each candidate dataset:
         study summary -> suitability rules -> sample metadata
         -> grouping (LLM proposes, code checks)
    -> verdict: "answerable" (with dataset and groups)
                or "not_answerable" (with what is missing)

Version 2 (changes from version 1):
  - "missing" now says what data WOULD be needed (for Sanem's protocols);
    the reasons for each rejected dataset stay in "candidates_checked".
  - "choices" records the judgment calls (filters, mapping, notes),
    so every report states them explicitly.
  - temperature=0 makes the LLM's answers more repeatable.
  - If the grouping check fails, the problems are sent back to the LLM
    and it gets one more attempt (MAX_ATTEMPTS).

Version 4:
  - Vague questions get the verdict "unclear" plus a question to ask the user,
    instead of the agent silently inventing an interpretation.
    The LLM flags unclear questions, AND code checks that the plan names two
    groups and a measurement (the LLM proposes, code checks).

Version 5:
  - Pairing: the grouping step now sees patient IDs, answers "paired": true/false,
    and code checks it. The result reports shared and duplicate patients.

Version 6:
  - Patients per group are counted ("patient_counts"); the minimum group size
    applies to patients, because several samples from one patient are not independent.

Version 7:
  - Automatic dataset search: if no candidates are given, the agent searches
    GEO itself (plan -> search terms -> search -> pre-filter -> LLM shortlist).
    The plan has two new fields, "disease" and "search_terms".
    Giving candidates by hand still works, so old benchmark cases stay comparable.
  - The result contains "search" with the full search log (or None).

Version 8:
  - Patient counts are only reported when every sample has a patient ID;
    otherwise None ("unknown") instead of assuming one patient per sample.

Version 9:
  - Treatment check: the LLM compares the question's treatment with the
    dataset's GEO text and quotes its evidence; code checks the quote.
    Only a clear "no" with real evidence rejects a dataset; "partial" or
    unverified matches pass with a warning ("treatment_check").

Version 10:
  - "warnings": every point the user should double-check, in one list
    (judgement calls like SD, missing patient IDs, treatment, data).
  - Data availability: raw reads in SRA -> fetchngs + rnaseq; otherwise
    processed counts -> differentialabundance; neither -> rejected.
  - Study definition: the linked paper's group definition is used by default
    (LLM reads the paper, code checks the quote); labels the paper leaves
    unclear keep the agent's choice and get a warning.

Version 11:
  - Timing check (tools/timing.py): were the samples taken at the time point the
    question asks about (before / during / after treatment)? Reads the question,
    the sample metadata and the paper's timing sentences. Rejects a dataset only
    when code confirms the mismatch; warnings go into "warnings". If the time point
    was only interpreted from the question (e.g. "untreated"), the result contains
    a question for the user in "confirm_questions".
The result follows the format drafted for Sanem (shared/schemas.py).
"""

import json

from agent.llm import DEFAULT_MODEL, get_client
from tools.geo import get_geo_summary
from tools.geo_search import prefilter, search_geo
from tools.grouping import _extract_json, check_grouping, propose_grouping
from tools.samples import get_sample_metadata
from tools.shortlist import shortlist
from tools.suitability import check_suitability
from tools.treatment import check_treatment
from tools.data_availability import check_data_availability
from tools.paper import find_definition_text, find_timing_text
from tools.definition import check_definition
from tools.timing import check_timing

PLAN_PROMPT = """Turn a biological research question into an analysis plan.
Answer with JSON only:
{
  "organism": "<scientific name, e.g. Homo sapiens>",
  "tissue": "<tissue or cell type, or null>",
  "disease": "<disease or condition the question is about, e.g. melanoma, or null>",
  "groups": ["<group 1>", "<group 2>"],
  "data_type": "RNA-seq",
  "measurement": "<what is compared, e.g. gene expression>",
  "treatment": "<the treatment or intervention the question is about, e.g. anti-PD-1, or null>",
  "search_terms": ["<term 1>", "<term 2>"],
  "clear": true,
  "clarifying_question": null
}

"search_terms": 4-8 short terms for the treatment or condition being compared,
used to search GEO. Include drug names AND single broad words (e.g. "checkpoint",
"immunotherapy"). Do NOT repeat the disease or tissue, and do NOT include group
labels or outcomes (e.g. "responders").

If the question does not name something, use null. Do not guess.
If the question asks how a treatment or condition changes something, the second group is the untreated control - fill it in, that is not a guess.
Set "clear" to false if the question does not say which two groups to compare
or what to measure. Then write one short question for the user in
"clarifying_question", e.g. "Which groups should be compared?"."""

MIN_PER_GROUP = 3
MAX_ATTEMPTS = 2  # first proposal + one correction


def make_plan(question, model=DEFAULT_MODEL):
    """Ask the LLM to turn the question into a structured plan."""
    response = get_client().chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": PLAN_PROMPT},
                  {"role": "user", "content": question}],
        temperature=0,  # as repeatable as possible
        timeout=180,  #fail after 3 min instead of hanging 
    )
    text = response.choices[0].message.content or ""
    try:
        return _extract_json(text)
    except (ValueError, json.JSONDecodeError) as exc:
        return {"error": f"Could not read the plan: {exc}", "raw": text}


def check_plan(plan):
    """Code check: is the plan specific enough to look for data?
    Checks that the LLM marked it clear, and that it names two groups and a measurement.
    Returns a list of problems (empty if none)."""
    problems = []
    if plan.get("clear") is False:
        problems.append("the model marked the question as unclear")
    groups = [g for g in (plan.get("groups") or []) if g]
    if len(groups) != 2:
        problems.append("the question does not name two groups to compare")
    if not plan.get("measurement"):
        problems.append("the question does not say what to measure")
    return problems


def describe_needed(plan):
    """Say in one sentence what data would answer the question.
    This is used when no candidate dataset was usable.
    Describes the data type, organism, tissue (if any), and the two groups to compare."""
    data_type = plan.get("data_type") or "RNA-seq"
    organism = plan.get("organism") or "an unspecified organism"
    text = f"Public {data_type} data from {organism}"
    if plan.get("tissue"):
        text += f" ({plan['tissue']})"
    groups = plan.get("groups") or []
    if len(groups) == 2 and all(groups):
        text += f", comparing {groups[0]} vs. {groups[1]}"
    return text + f", with at least {MIN_PER_GROUP} independent biological replicates per group."


def find_candidates(question, plan, model):
    """Search GEO for candidate datasets: search -> code pre-filter -> LLM shortlist."""
    topic = plan.get("disease") or plan.get("tissue")
    if not topic:
        return {"accessions": [], "log": {"error": "no disease or tissue in plan"}}
    # Safety net: the topic must not be a search term (OR would cancel the filter)
    terms = [t for t in plan.get("search_terms") or [] if t.lower() != topic.lower()]
    found = search_geo(plan["organism"], topic, terms)
    kept = prefilter(found["candidates"], plan["organism"])
    short = shortlist(question, kept["kept"], model=model)
    return {"accessions": [p["accession"] for p in short["shortlist"]],
            "log": {"terms": terms, "queries": found["queries_tried"],
                    "rejected": kept["rejected"], "shortlist": short["shortlist"],
                    "unknown": short["unknown_accessions"]}}

# Labels that just mean "no information" - excluding them is not a real choice
MISSING_LABELS = {"unk", "unknown", "ne", "na", "n/a"}


def _is_ambiguous(label):
    """Response labels that don't clearly mean 'responder' or 'non-responder'."""
    text = str(label).strip().lower()
    return (text == "sd" or text in MISSING_LABELS
            or "stable" in text or "mixed" in text)


def collect_warnings(proposal, grouping, treatment, availability=None, definition=None,
                     timing=None):
    """Everything the user should double-check, in one list.

    Code rules decide most warnings; the LLM may add its own uncertainties,
    but code keeps only those that refer to a value in the mapping.
    """
    warnings = []

    mapping = proposal.get("mapping") or {}
    flagged = set()
    d = definition or {}
    paper_mapping = ({l: g for l, g in (d.get("mapping") or {}).items()
                      if l not in (d.get("unclear") or [])}
                     if d.get("usable") else {})
    
     # Code rule: ambiguous labels are a judgement call, assigned OR excluded
    for label, group in mapping.items():
        if not _is_ambiguous(label):
            continue
        text = str(label).strip().lower()
        if group == "exclude" and text in MISSING_LABELS:
            continue  # excluding missing labels is not a real choice
        if paper_mapping and paper_mapping.get(label) == group:
            flagged.add(str(label))
            warnings.append(f"'{label}' -> '{group}' follows the study's definition "
                            f"(PMID {definition.get('pmid')})")
            continue  # backed by the paper - no "judgement call" warning
        flagged.add(str(label))
        if group != "exclude":
            warnings.append(
                f"'{label}' was assigned to '{group}' - a judgement call; "
                f"other studies exclude it or put it in the other group")
        else:
            warnings.append(
                f"'{label}' was excluded - a judgement call; other studies "
                f"count it as responder (clinical benefit) or non-responder")

            
    # LLM's own uncertainties - only kept if the value really is in the mapping
    for item in proposal.get("uncertain") or []:
        if isinstance(item, str):  # LLM gave just the value
            item = {"value": item}
        if not isinstance(item, dict):  # ignore anything else
            continue
        value = str(item.get("value", ""))
        if value in flagged:
            continue  # code already warned about it
        if value in mapping:
            if mapping[value] == "exclude" and value.strip().lower() in MISSING_LABELS:
                continue  # excluding missing labels is not a real choice
            warnings.append(f"LLM unsure about '{value}' -> '{mapping[value]}': "
                            f"{item.get('reason')}")
            flagged.add(value)

    # Independence could not be checked
    missing = grouping.get("samples_with_missing_patient_id") or {}
    if missing:
        warnings.append(
            f"no patient ID for {sum(missing.values())} samples - "
            f"could not check whether samples come from the same patient")

    # Treatment only partly matches, or could not be verified
    if treatment.get("warning"):
        warnings.append(f"treatment: {treatment['warning']} "
                        f"(dataset says: {treatment.get('dataset_treatment')})")

    # Raw reads missing, or availability could not be checked
    if availability and availability.get("warning"):
        warnings.append(f"data: {availability['warning']}")

    # Study definition: applied, or not usable
    if definition and definition.get("checked"):
        if definition.get("applied"):
            changed = {l: g for l, g in definition["agent_mapping"].items()
                       if definition["effective_mapping"].get(l) != g}
            warnings.append(f"grouping follows the paper (PMID {definition.get('pmid')}): "
                            f"{definition.get('comparison')}; the agent had proposed {changed}")
        elif definition.get("apply_problems"):
            warnings.append(f"the paper's grouping breaks the rules, kept the agent's: "
                            f"{definition['apply_problems']}")
        elif not definition.get("usable"):
            warnings.append("the paper's group definition was not found or could not be "
                            "verified - grouping is the agent's own proposal")

    # Timing: wrong time points in the groups, unverified evidence, interpreted time point
    for w in (timing or {}).get("warnings") or []:
        warnings.append(f"timing: {w}")
    return warnings

def apply_study_definition(question, accession, samples, proposal, grouping, model):
    """By default follow the study's own group definition.
    Returns (proposal, grouping, definition) - changed only if the paper's
    grouping is usable and also passes check_grouping."""
    mapping = proposal.get("mapping") or {}
    groups = sorted({g for g in mapping.values() if g != "exclude"})
    definition = check_definition(question, proposal.get("group_field"), list(mapping),
                                  groups, find_definition_text(accession), model)
    definition["applied"] = False
    if not definition.get("usable"):
        return proposal, grouping, definition
    
    definition["agent_mapping"] = mapping
    unclear = set(definition.get("unclear") or [])
    # Paper decides the clear labels; unclear ones keep the agent's choice
    effective = {l: (mapping[l] if l in unclear else definition["mapping"].get(l, mapping[l]))
                 for l in mapping}
    definition["effective_mapping"] = effective
    definition["agrees_with_agent"] = effective == mapping
    if definition["agrees_with_agent"]:
        return proposal, grouping, definition
    new_proposal = {**proposal, "mapping": effective}
    new_grouping = check_grouping(samples, new_proposal)
    if new_grouping["passed"]:
        definition["applied"] = True
        return new_proposal, new_grouping, definition
    definition["apply_problems"] = new_grouping["problems"]
    return proposal, grouping, definition

def check_answerability(question, candidates=None, model=DEFAULT_MODEL):
    """Try the candidate datasets one by one; stop at the first usable one.

    candidates: list of GEO accessions, or None to let the agent search itself.
    """
    plan = make_plan(question, model)
    if "error" in plan:
        return {"question": question, "verdict": "unclear", "plan": plan,
                "candidates_checked": [], "chosen_dataset": None,
                "search": None, "missing": plan["error"]}

    # Stop early if the question is too vague to plan an analysis
    plan_problems = check_plan(plan)
    if plan_problems:
        return {"question": question, "verdict": "unclear", "plan": plan,
                "candidates_checked": [], "chosen_dataset": None,
                "search": None,
                "problems": plan_problems,
                "clarifying_question": plan.get("clarifying_question")
                    or "Which two groups should be compared, and what should be measured?",
                "missing": None}

    search_log = None
    if candidates is None:  # no list given: the agent searches itself
        found = find_candidates(question, plan, model)
        candidates, search_log = found["accessions"], found["log"]

    checked = []
    for accession in candidates:
        # 1. Study level: right data type, organism, enough samples?
        summary = get_geo_summary(accession)
        suitability = check_suitability(summary, organism=plan.get("organism"))
        if not suitability["passed"]:
            failed = [c["detail"] for c in suitability["checks"] if not c["passed"]]
            checked.append({"accession": accession, "passed": False,
                            "reason": "; ".join(failed)})
            continue

        # 2. Sample level: can the samples be split into the two groups?
        metadata = get_sample_metadata(accession)
        if "error" in metadata:
            checked.append({"accession": accession, "passed": False,
                            "reason": metadata["error"]})
            continue
        feedback = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            proposal = propose_grouping(question, metadata["samples"], model,
                                        feedback=feedback)
            grouping = check_grouping(metadata["samples"], proposal)
            if grouping["passed"]:
                break
            feedback = grouping["problems"]  # send these back next time
        if not grouping["passed"]:
            checked.append({"accession": accession, "passed": False,
                            "attempts": attempt,
                            "reason": "; ".join(grouping["problems"])})
            continue

        # 2a. Follow the study's own group definition, if the paper gives one
        proposal, grouping, definition = apply_study_definition(
            question, accession, metadata["samples"], proposal, grouping, model)

        # 2b. Does the dataset's treatment match the question?
        treatment = check_treatment(plan.get("treatment"), summary, metadata["samples"], model)
        if not treatment["passed"]:
            checked.append({"accession": accession, "passed": False,
                            "attempts": attempt,
                            "reason": f"different treatment: {treatment['dataset_treatment']}"})
            continue

        # 2c. Were the samples taken at the time point the question asks about?
        #     (after grouping, so the chosen groups can be checked too)
        timing = check_timing(question, summary, metadata["samples"],
                              groups=grouping["groups"], model=model,
                              paper_info=find_timing_text(accession))
        if not timing["passed"]:
            checked.append({"accession": accession, "passed": False,
                            "attempts": attempt,
                            "reason": f"wrong time point: {timing.get('reason')}"})
            continue

        # 2d. Can it actually be run? Raw reads in SRA, or processed counts on GEO
        availability = check_data_availability(accession)
        if availability["route"] == "none":
            checked.append({"accession": accession, "passed": False,
                            "attempts": attempt,
                            "reason": availability["reason"]})
            continue

        # 3. Found a usable dataset
        counts = grouping["patient_counts"]
        patients = ("unknown (no patient IDs)" if None in counts.values() else counts)
        checked.append({"accession": accession, "passed": True,
                        "attempts": attempt,
                        "reason": f"samples: {grouping['group_sizes']}, "
                                  f"patients: {patients}"})
        return {"question": question, "verdict": "answerable", "plan": plan,
                "candidates_checked": checked, "chosen_dataset": accession,
                "choices": {
                    "group_field": proposal.get("group_field"),
                    "filters": proposal.get("filters"),
                    "mapping": proposal.get("mapping"),
                    "paired": proposal.get("paired"),
                    "notes": proposal.get("notes"),
                   },
                "pairing": {
                    "shared_patients": grouping["shared_patients"],
                    "duplicate_patients": grouping["duplicate_patients"],
                },
                "group_sizes": grouping["group_sizes"],
                "patient_counts": grouping["patient_counts"],
                "groups": grouping["groups"],
                "samples_with_missing_patient_id": grouping["samples_with_missing_patient_id"],
                "treatment_check": treatment,
                "data_availability": availability,
                "study_definition": definition,
                "timing": timing,
                "confirm_questions": ([timing["confirm_question"]]
                                      if timing.get("needs_confirmation") else []),
                "warnings": collect_warnings(proposal, grouping, treatment, availability,
                                             definition, timing),
                "search": search_log,
                "missing": None}

    # No candidate worked: say what WOULD be needed (reasons stay in "checked")
    return {"question": question, "verdict": "not_answerable", "plan": plan,
            "candidates_checked": checked, "chosen_dataset": None,
            "search": search_log,
            "missing": describe_needed(plan)}


if __name__ == "__main__":
    tests = [
        # Should be answerable: GSE309002 is rejected, GSE91061 fits
        ("Do melanoma patients who respond to anti-PD-1 therapy differ from "
         "non-responders in gene expression before treatment?",
         ["GSE309002", "GSE91061"]),
        # Should NOT be answerable: wrong organism
        ("How does heat stress change gene expression in Arabidopsis roots?",
         ["GSE91061"]),
    ]
    for question, candidates in tests:
        result = check_answerability(question, candidates)
        print("=" * 70)
        print(json.dumps(result, indent=2))