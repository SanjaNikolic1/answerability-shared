"""Treatment check: does the dataset's treatment match the question?

The suitability rules only check data type, organism and size. They cannot
see that a question about anti-PD-1 got a dataset about immune checkpoint
inhibitors in general (GSE294272). This step closes that gap.

    LLM proposes: reads the GEO title, summary and sample labels and says
                  whether the treatment matches ("yes", "partial", "no"),
                  quoting the sentence it based this on.
    Code checks:  the quoted evidence must really appear in the GEO text.
                  A dataset is only rejected for "no" with real evidence;
                  everything uncertain is accepted with a warning.
"""

import json
import os

from agent.llm import get_client
from tools.grouping import _extract_json

PROMPT = """A researcher asks a question about this treatment: {treatment}

Below is a public dataset. Does the dataset study the SAME treatment?
- "yes": the same treatment (e.g. a named anti-PD-1 drug for "anti-PD-1")
- "partial": broader, narrower or unclear (e.g. "checkpoint inhibitors" without
  saying which, or a combination that includes the treatment)
- "no": a different treatment

Answer with JSON only:
{{"dataset_treatment": "<what the dataset says, in a few words>",
  "match": "yes" | "partial" | "no",
  "evidence": "<copy ONE short phrase exactly as it appears in the text below>",
  "reason": "<one sentence>"}}

Title: {title}
Summary: {summary}
Sample labels: {labels}"""


def _normalise(text):
    """Lower case and single spaces, so line breaks or spacing don't break the match."""
    return " ".join(str(text).lower().split())


def _sample_labels(samples, max_labels=40):
    """Distinct 'field: value' labels from the sample metadata."""
    labels = sorted({f"{k}: {v}" for s in samples
                     for k, v in s.get("characteristics", {}).items()})
    return labels[:max_labels]


def check_treatment(question_treatment, summary, samples, model=None):
    """Compare the question's treatment with the dataset's.

    question_treatment: from the plan, e.g. "anti-PD-1"; None skips the check
    summary:            the dict from get_geo_summary()
    samples:            metadata["samples"] from get_sample_metadata()
    """
    if not question_treatment:
        return {"checked": False, "passed": True,
                "reason": "the question names no treatment"}

    labels = _sample_labels(samples)
    text = PROMPT.format(treatment=question_treatment,
                         title=summary.get("title", ""),
                         summary=summary.get("summary", ""),
                         labels="; ".join(labels))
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
        return {"checked": True, "passed": True, "match": "unknown",
                "warning": "could not read the treatment check", "raw": raw}

    match = answer.get("match")
    evidence = answer.get("evidence") or ""

    # Code check: the evidence must be a real phrase from the GEO text
    source = _normalise(" ".join([summary.get("title", ""),
                                  summary.get("summary", ""), *labels]))
    evidence_found = bool(evidence) and _normalise(evidence) in source

    # Only reject on a clear "no" that is backed by real evidence
    passed = not (match == "no" and evidence_found)

    result = {"checked": True, "passed": passed,
              "question_treatment": question_treatment,
              "dataset_treatment": answer.get("dataset_treatment"),
              "match": match, "evidence": evidence,
              "evidence_found": evidence_found,
              "reason": answer.get("reason")}
    if not evidence_found:
        result["warning"] = "evidence not found in the GEO text - match is unverified"
    elif match == "partial":
        result["warning"] = "treatment only partly matches the question"
    elif match not in ("yes", "no"):
        result["warning"] = f"unexpected match value: {match!r}"
    return result