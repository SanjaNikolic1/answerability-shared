"""Step 2: how does the STUDY define the groups? 

    LLM proposes: reads the paper's relevant sentences (from tools/paper.py) and
                  maps the dataset's labels (e.g. PRCR, SD, PD, UNK) to the two
                  groups the way the authors did for the comparison that matches
                  the question - quoting the sentence it based this on.
    Code checks:  the quote must really be one of the paper's sentences, every
                  label must exist in the dataset, every group name must be one
                  of the agent's two groups (or "exclude").

Labels whose role the paper leaves ambiguous go into "unclear" and keep the agent's choice (they are never overridden).
"""

import json
import os

from agent.llm import get_client
from tools.grouping import _extract_json
from tools.treatment import _normalise

PROMPT = """A researcher asks: {question}

The dataset's samples are labelled in the field "{field}" with these values: {labels}
The two comparison groups are called: {groups}

Below are sentences from the paper that produced this dataset. Did the authors
define how these labels form the two groups, for the comparison that matches the
question? A paper can contain several comparisons (e.g. one before treatment,
one during treatment) - use the one that matches the question.

Answer with JSON only:
{{"found": true or false,
  "comparison": "<the authors' comparison, in a few words>",
  "mapping": {{"<label>": "<one of the two group names, or exclude>"}},
  "unclear": ["<labels whose group the paper does not state explicitly>"],
  "evidence": "<copy ONE sentence exactly as it appears below>",
  "reason": "<one sentence>"}}
Rules:
- Map EVERY label. Labels the paper doesn't mention (e.g. unknown) -> "exclude".
- If the sentences don't define the groups, set "found" to false.
- Only put a label into a group if the paper EXPLICITLY puts it there for this
  comparison. If a label is compared separately (e.g. "A compared with B or C"
  can mean two comparisons) or its role is ambiguous, map it to "exclude" and
  list it in "unclear".
Sentences:
{sentences}"""


def check_definition(question, field, labels, groups, paper_info, model=None):
    """labels: the values of the group field (e.g. ["PRCR", "SD", "PD", "UNK"]).
    groups: the agent's two group names. paper_info: from find_definition_text()."""
    if not paper_info.get("found") or not paper_info.get("sentences"):
        return {"checked": False, "reason": paper_info.get("reason", "no paper sentences")}

    sentences = paper_info["sentences"]
    text = PROMPT.format(question=question, field=field, labels=labels, groups=groups,
                         sentences="\n".join(f"- {s}" for s in sentences))
    response = get_client().chat.completions.create(
        model=model or os.getenv("DEFAULT_MODEL"),
        temperature=0,
        timeout=180,
        messages=[{"role": "user", "content": text}],
    )
    raw = response.choices[0].message.content or ""
    try:
        answer = _extract_json(raw)
    except (ValueError, json.JSONDecodeError):
        return {"checked": True, "found": False, "warning": "could not read the answer",
                "raw": raw}

    problems = []
    mapping = answer.get("mapping") or {}
    evidence = answer.get("evidence") or ""

    # Code checks
    source = _normalise(" ".join(sentences))
    evidence_found = bool(evidence) and _normalise(evidence) in source
    if not evidence_found:
        problems.append("evidence is not one of the paper's sentences")
    unknown = [l for l in mapping if l not in labels]
    if unknown:
        problems.append(f"labels not in the dataset: {unknown}")
    missing = [l for l in labels if l not in mapping]
    if missing:
        problems.append(f"labels without a decision: {missing}")
    bad_groups = sorted({g for g in mapping.values() if g != "exclude" and g not in groups})
    if bad_groups:
        problems.append(f"unknown group names: {bad_groups}")

    usable = bool(answer.get("found")) and not problems
    return {"checked": True, "found": bool(answer.get("found")), "usable": usable,
            "comparison": answer.get("comparison"), "mapping": mapping,
            "unclear": [l for l in (answer.get("unclear") or []) if l in labels],
            "evidence": evidence, "evidence_found": evidence_found,
            "reason": answer.get("reason"), "problems": problems,
            "pmid": paper_info.get("pmid")}