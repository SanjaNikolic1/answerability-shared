"""
Grouping step: which samples belong to which comparison group?

Project rule: the LLM proposes, code checks.
  1. propose_grouping() - the LLM reads the question and a summary of the
                          sample metadata and proposes a mapping, with reasons.
  2. check_grouping()   - plain code applies the mapping and checks it:
                          every value handled, two groups, enough samples.
"""

import json
from collections import Counter

from agent.llm import DEFAULT_MODEL, get_client
from tools.samples import pairing_summary, summarize_fields

MIN_PER_GROUP = 3

SYSTEM_PROMPT = """You help design gene expression comparisons.
You get a research question and a summary of a dataset's sample metadata
(each field with its values and how often they occur).

Decide how to split the samples into exactly two comparison groups.
Answer with JSON only, in this format:
{
  "group_field": "<metadata field that defines the groups>",
  "filters": {"<field>": "<value to keep>"},
  "mapping": {"<value>": "<group name, or exclude>"},
  "reasons": {"<value or field>": "<short reason>"},
  "paired": true or false,
  "notes": "<anything a human should double-check>",
  "uncertain": [{"value": "<a value from mapping>", "reason": "<one sentence>"}]

}
Rules:
- Decide for EVERY value of group_field: one of the two groups, or "exclude".
- Use filters to keep only comparable samples (e.g. one timepoint), or {} if not needed.
- Use exactly two group names.
- Set "paired" to true if the same patients end up in both groups (use the
  pairing info), otherwise false.
-List in "uncertain" every value whose group assignment is a judgement call
 (e.g. stable disease, unknown, mixed response). Use the value exactly as it
 appears in "mapping". Use an empty list if there is nothing uncertain.

"""

def _extract_json(text):
    """Take the JSON object out of the model's answer (ignores extra text)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in the answer")
    return json.loads(text[start:end + 1])


def propose_grouping(question, samples, model=DEFAULT_MODEL, feedback=None):
    """Ask the LLM for a grouping proposal.

    feedback: problems found by check_grouping in a previous attempt. They are
    sent back so the model can fix its proposal (like nfclaw --check errors).
    """
    # Send only the summary (fields and value counts), not all samples
    fields = {key: dict(counter) for key, counter in summarize_fields(samples).items()}
    user_msg = (f"Question: {question}\n\n"
                f"Sample metadata summary:\n{json.dumps(fields, indent=2)}\n\n"
                f"Pairing info (computed from patient IDs):\n"
                f"{json.dumps(pairing_summary(samples))}")
    if feedback:
        user_msg += ("\n\nYour previous proposal had these problems:\n- "
                     + "\n- ".join(feedback)
                     + "\nFix them. Use field names and values exactly as "
                       "written in the summary.")

    response = get_client().chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": user_msg}],
        temperature=0,  # as repeatable as possible
        timeout=180,
    )
    text = response.choices[0].message.content or ""
    try:
        return _extract_json(text)
    except (ValueError, json.JSONDecodeError) as exc:
        return {"error": f"Could not read the model's answer: {exc}", "raw": text}


def check_grouping(samples, proposal, min_per_group=MIN_PER_GROUP):
    """Apply the proposal with plain code and check it."""
    if "error" in proposal:
        return {"passed": False, "problems": [proposal["error"]]}

    problems = []
    field = proposal.get("group_field")
    filters = proposal.get("filters") or {}
    mapping = proposal.get("mapping") or {}

    # 0. Field names must exist exactly as in the metadata
    known = {key for s in samples for key in s["characteristics"]}
    if field not in known:
        problems.append(f"Unknown group field '{field}'. Available fields: {sorted(known)}")
    for key in filters:
        if key not in known:
            problems.append(f"Unknown filter field '{key}'. Available fields: {sorted(known)}")

    # 1. Keep only samples that match the filters (e.g. only "Pre")
    kept = [s for s in samples
            if all(s["characteristics"].get(k) == v for k, v in filters.items())]
    if not kept:
        problems.append(f"No samples left after filters {filters}")

    # 2. Every value of the group field must have a decision
    values = {s["characteristics"].get(field) for s in kept}
    unmapped = sorted(str(v) for v in values if v not in mapping)
    if unmapped:
        problems.append(f"Values without a decision: {unmapped}")

    # 3. Exactly two groups
    group_names = sorted({g for g in mapping.values() if g != "exclude"})
    if len(group_names) != 2:
        problems.append(f"Expected 2 groups, got {group_names}")

    # 4. Put every sample into its group (or the excluded list)
    groups = {name: [] for name in group_names}
    excluded = []
    for s in kept:
        target = mapping.get(s["characteristics"].get(field))
        if target in groups:
            groups[target].append(s["sample"])
        else:
            excluded.append(s["sample"])

    # 5. Enough samples per group
    for name, members in groups.items():
        if len(members) < min_per_group:
            problems.append(f"Group '{name}' has only {len(members)} samples")

    # 6. Pairing: do the same patients appear in both groups?
    patient_of = {s["sample"]: s.get("patient") for s in samples}
    group_patients = {name: [patient_of[x] for x in members if patient_of.get(x)]
                      for name, members in groups.items()}
    shared, actually_paired = set(), None
    if any(group_patients.values()) and len(group_names) == 2:
        shared = set(group_patients[group_names[0]]) & set(group_patients[group_names[1]])
        actually_paired = len(shared) > 0
        claimed = proposal.get("paired")
        if claimed is None:
            problems.append("The 'paired' field is missing")
        elif bool(claimed) != actually_paired:
            problems.append(f"'paired' is {claimed}, but {len(shared)} patients "
                            f"appear in both groups")
    duplicates = {name: sorted(p for p, c in Counter(ps).items() if c > 1)
                  for name, ps in group_patients.items()}

    # 7. Patients per group. Several samples from one patient are not
    #    independent, so the minimum applies to PATIENTS, not samples.
    #    If samples have no patient ID, the number of patients is unknown:
    #    report that instead of guessing (None = unknown).
    missing_ids = {name: len(members) - len(group_patients[name])
                   for name, members in groups.items()}
    patient_counts = {
        name: len(set(group_patients[name])) if missing_ids[name] == 0 else None
        for name in groups
    }
    for name, n in patient_counts.items():
        if n is not None and len(groups[name]) >= min_per_group and n < min_per_group:
            problems.append(f"Group '{name}' has {len(groups[name])} samples "
                            f"but only {n} patients")

    return {
        "passed": not problems,
        "problems": problems,
        "group_sizes": {name: len(m) for name, m in groups.items()},
        "patient_counts": patient_counts,
        "samples_with_missing_patient_id": {k: v for k, v in missing_ids.items() if v > 0},
        "n_filtered_out": len(samples) - len(kept),
        "n_excluded": len(excluded),
        "paired": actually_paired,
        "shared_patients": len(shared),
        "duplicate_patients": {k: v for k, v in duplicates.items() if v},
        "groups": groups,
    }


if __name__ == "__main__":
    from tools.samples import get_sample_metadata

    question = ("Do melanoma patients who respond to anti-PD-1 therapy differ from "
                "non-responders in gene expression before treatment?")
    data = get_sample_metadata("GSE91061")

    proposal = propose_grouping(question, data["samples"])
    print("LLM proposal:")
    print(json.dumps(proposal, indent=2))

    result = check_grouping(data["samples"], proposal)
    print("\nCode check:", "PASSED" if result["passed"] else "FAILED")
    for p in result.get("problems", []):
        print("  -", p)
    print("Group sizes:", result.get("group_sizes"))
    print("Filtered out:", result.get("n_filtered_out"),
          "| Excluded:", result.get("n_excluded"))