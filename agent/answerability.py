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

The candidate datasets are still given by hand; a search step comes later.
The result follows the format drafted for Sanem (shared/schemas.py).
"""

import json

from agent.llm import DEFAULT_MODEL, get_client
from tools.geo import get_geo_summary
from tools.grouping import _extract_json, check_grouping, propose_grouping
from tools.samples import get_sample_metadata
from tools.suitability import check_suitability

PLAN_PROMPT = """Turn a biological research question into an analysis plan.
Answer with JSON only:
{
  "organism": "<scientific name, e.g. Homo sapiens>",
  "tissue": "<tissue or cell type, or null>",
  "groups": ["<group 1>", "<group 2>"],
  "data_type": "RNA-seq",
  "measurement": "<what is compared, e.g. gene expression>",
  "clear": true,
  "clarifying_question": null
}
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
    )
    text = response.choices[0].message.content or ""
    try:
        return _extract_json(text)
    except (ValueError, json.JSONDecodeError) as exc:
        return {"error": f"Could not read the plan: {exc}", "raw": text}


def check_plan(plan):
    """Code check: is the plan specific enough to look for data?"""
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
    """Say in one sentence what data would answer the question."""
    data_type = plan.get("data_type") or "RNA-seq"
    organism = plan.get("organism") or "an unspecified organism"
    text = f"Public {data_type} data from {organism}"
    if plan.get("tissue"):
        text += f" ({plan['tissue']})"
    groups = plan.get("groups") or []
    if len(groups) == 2 and all(groups):
        text += f", comparing {groups[0]} vs. {groups[1]}"
    return text + f", with at least {MIN_PER_GROUP} independent replicates (e.g. patients or animals) per group."

def check_answerability(question, candidates, model=DEFAULT_MODEL):
    """Try the candidate datasets one by one; stop at the first usable one."""
    plan = make_plan(question, model)
    if "error" in plan:
        return {"question": question, "verdict": "unclear", "plan": plan,
                "candidates_checked": [], "chosen_dataset": None,
                "missing": plan["error"]}

    # Stop early if the question is too vague to plan an analysis
    plan_problems = check_plan(plan)
    if plan_problems:
        return {"question": question, "verdict": "unclear", "plan": plan,
                "candidates_checked": [], "chosen_dataset": None,
                "problems": plan_problems,
                "clarifying_question": plan.get("clarifying_question")
                    or "Which two groups should be compared, and what should be measured?",
                "missing": None}

    checked = []
    for accession in candidates:
        # 1. Study level: right data type, organism, enough samples?
        suitability = check_suitability(get_geo_summary(accession),
                                        organism=plan.get("organism"))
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

        # 3. Found a usable dataset
        checked.append({"accession": accession, "passed": True,
                        "attempts": attempt,
                        "reason": f"samples: {grouping['group_sizes']}, "
                                  f"patients: {grouping['patient_counts']}"})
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
                "missing": None}

    # No candidate worked: say what WOULD be needed (reasons stay in "checked")
    return {"question": question, "verdict": "not_answerable", "plan": plan,
            "candidates_checked": checked, "chosen_dataset": None,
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