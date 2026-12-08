"""Timing check: were the samples taken at the time point the question asks about?

Why this exists
    A question like "... before treatment?" needs samples taken BEFORE treatment.
    The other checks don't look at this. Two examples:
      - GSE91061 has samples from before ("Pre") and during ("On") treatment,
        so only the "Pre" samples may be used.
      - GSE294272 has only samples taken during treatment, so it cannot answer
        a "before treatment" question. GEO doesn't say this; only the paper does.

How it works (the LLM proposes, the code checks)
    1. Question: in a separate LLM call that sees ONLY the question, the LLM says
       which time point it asks about (before / during / after / any) and copies
       the words that say so. No such words in the question -> "any", and the
       dataset is not read at all.
    2. Dataset, case 1 - a sample field records the time point (e.g. "visit: Pre"):
       the LLM names the field and the matching values; the code checks that they
       exist, counts the matching samples and checks the chosen groups.
    3. Dataset, case 2 - no such field: the LLM reads the GEO text and sentences
       from the paper and quotes one phrase; the code checks the quote is really there.

    A dataset is only rejected when the code can confirm the mismatch.
    Anything the code cannot verify passes with a warning for the user.
    A time point that the LLM only INTERPRETED from the question (no standard time
    word like "before" or "on-treatment" in the quoted words, e.g. "untreated") never
    rejects a dataset; the result then contains a question for the user to confirm.
"""

import json
import os

from agent.llm import get_client
from tools.grouping import _extract_json
from tools.treatment import _normalise, _sample_labels

# Step 1: the question ALONE. It must not see the dataset or the paper: in tests, text
# about the dataset changed how the question was read (e.g. the LLM assumed "before"
# for a question that named no time point).
QUESTION_PROMPT = """A researcher asks: {question}

Does the question itself say WHEN the samples should be taken relative to the treatment?
- "before": taken before the treatment started (the patient had not received it yet)
- "during": taken while the patient was receiving the treatment
- "after":  taken after the treatment had ended or had stopped working
- "any":    the question does not say
Judge the meaning: the question does not have to use the words "before", "during" or "after".
Do not guess what would be best for the analysis: if the question does not say, answer "any".
Only WHEN the samples were taken relative to the treatment counts. These are NOT time points:
treatment history ("prior ipilimumab"), the timing of other events ("before metastasis"),
words that are not about time ("post-translational", "baseline expression level").

Answer with JSON only:
{{"question_timepoint": "before" | "during" | "after" | "any",
  "question_time_phrase": "<copy the exact words from the question that say it, or empty>"}}"""

# Step 2: the dataset, only if the question names a time point.
DATASET_PROMPT = """A researcher wants samples taken {timepoint} treatment.
Below is a public dataset.

1. If one sample field records the time point (e.g. "visit: Pre" / "visit: On"), name that
   field EXACTLY as written and list which of its values match "{timepoint} treatment".
2. If no field records it, say what the title, summary or paper sentences say about when
   ALL samples were taken, and whether that matches. Samples from patients who never
   received the treatment are not "before treatment" samples of treated patients.

Answer with JSON only:
{{"timing_field": "<field name exactly as written, or null>",
  "matching_values": ["<values of that field that match>"],
  "dataset_timepoint": "<when the samples were taken, in a few words>",
  "match": "yes" | "partial" | "no" | "unknown",
  "evidence": "<copy ONE short phrase exactly as it appears in the text below, or empty>",
  "reason": "<one sentence>"}}

Title: {title}
Summary: {summary}
Sample labels: {labels}
Sentences from the paper behind the dataset:
{paper}"""

# Standard words for a sampling time. If the quoted words from the question contain one,
# the time point is "explicit" and may reject a dataset. Otherwise it is only the LLM's
# interpretation (e.g. "untreated", "pre-existing") and can only lead to a warning plus
# a question to the user - a wrong interpretation must not throw a dataset away.
EXPLICIT_TIME_WORDS = ("before", "pre-treatment", "pretreatment", "pre-therapy", "baseline",
                       "prior to", "during", "on-treatment", "on treatment", "on-therapy",
                       "after", "post-treatment", "posttreatment", "post-therapy")


def _field_values(samples, field):
    """Return {sample ID: value of this field} for all samples that have the field."""
    return {s["sample"]: s.get("characteristics", {}).get(field)
            for s in samples if field in s.get("characteristics", {})}


def evaluate_timing(answer, summary, samples, groups=None, paper_sentences=None,
                    question=None):
    """Check the LLM's answer (see _evaluate), then apply the explicit/interpreted rule:
    a time point that is only interpreted from the question never rejects a dataset;
    the result then asks the user to confirm the interpretation."""
    result = _evaluate(answer, summary, samples, groups, paper_sentences, question)
    wanted = result.get("question_timepoint")
    phrase = result.get("question_time_phrase") or ""
    if question is None or wanted not in ("before", "during", "after"):
        return result

    explicit = any(word in phrase.lower() for word in EXPLICIT_TIME_WORDS)
    result["timepoint_source"] = "explicit" if explicit else "interpreted"
    if not explicit:
        result["needs_confirmation"] = True
        result["confirm_question"] = (f"I read your question as asking for samples taken "
                                      f"{wanted} treatment (because of '{phrase}'). Is that right?")
        if not result["passed"]:
            # would have been rejected - but only because of an interpretation: warn instead
            result["passed"] = True
            result["would_reject_reason"] = result["reason"]
            result.setdefault("warnings", []).append(
                f"dataset may not match '{wanted} treatment', but this time point is only "
                f"interpreted from '{phrase}' - not rejected, please confirm")
    return result


def _evaluate(answer, summary, samples, groups=None, paper_sentences=None, question=None):
    """Code check: verify the LLM's answer against metadata.

    answer: the LLM's JSON answer (dict)
    summary: the dict from get_geo_summary()
    samples: metadata["samples"] from get_sample_metadata()
    groups: optional chosen groups to check for wrong time points (dict of lists of sample IDs: GSM...)
    paper_sentences: optional sentences from the paper (paper.find_timing_text); a quote
                     from them counts as evidence, like a quote from the GEO text
    question: optional, the researcher's question; if given, a time point only counts
              when the LLM quotes the words from the question that state it
    """
    wanted = answer.get("question_timepoint")
    phrase = answer.get("question_time_phrase") or ""

    # Code check: the time point must come from the question, not from the LLM's own idea
    # of what would be best. (In a test with paper sentences, the LLM answered "before"
    # for a question that named no time point.) No quote, or an invented quote -> "any".
    if question is not None and wanted in ("before", "during", "after"):
        if not phrase:
            problem = "it quoted no words from the question"
        elif _normalise(phrase) not in _normalise(question):
            problem = f"the quoted words {phrase!r} are not in the question"
        else:
            problem = None
        if problem:
            return {"checked": True, "passed": True, "question_timepoint": "any",
                    "llm_timepoint": wanted, "question_time_phrase": phrase,
                    "reason": "the question names no time point",
                    "warnings": [f"LLM assumed '{wanted}', but {problem}"]}

    if wanted == "any":
        return {"checked": True, "passed": True, "question_timepoint": "any",
                "reason": "the question names no time point", "warnings": []}
    if wanted not in ("before", "during", "after"):
        # unexpected answer eg "pre-treatment" or missing: skip, but say it
        return {"checked": False, "passed": True, "question_timepoint": wanted,
                "reason": "timing check skipped",
                "warnings": [f"time point answer not understood: {wanted!r}"]}

    result = {"checked": True, "passed": True, "question_timepoint": wanted,
              "question_time_phrase": phrase,
              "dataset_timepoint": answer.get("dataset_timepoint"),
              "reason": answer.get("reason"), "warnings": []}
    field = answer.get("timing_field")
    values = _field_values(samples, field) if field else {}

    # Case 1: a sample field records the time point -> code counts and checks
    if values:
        real = set(values.values())
        proposed = answer.get("matching_values") or []
        matching = [v for v in proposed if v in real]
        invented = [v for v in proposed if v not in real]
        n_match = sum(v in matching for v in values.values())
        result.update({"timing_field": field, "field_values": sorted(real),
                       "matching_values": matching, "samples_matching": n_match})

        if invented:
            result["warnings"].append(f"ignored values not in the metadata: {invented}")
        if not proposed:
            # none of the real values match the LLM answer -> reject and show the values
            result["passed"] = False
            result["reason"] = (f"no '{field}' value matches the question's time point "
                                f"'{wanted}' (values in the dataset: {sorted(real)})")
            return result

        if not matching:
            # LLM answers with a value that doesn't exist eg "Baseline" -> answer cannot be verified,
            # pass with a warning, user decides whether to accept it
            result["passed"] = True
            result["warnings"].append("time point could not be verified: "
                                      f"field '{field}' has values {sorted(real)}")
            return result

        # normal case: real matching values -> pass, and check the groups (if given)
        result["passed"] = True
        if groups:
            wrong = [gsm for members in groups.values() for gsm in members
                     if values.get(gsm) not in matching]
            result["samples_wrong_timepoint"] = wrong
            if wrong:
                result["warnings"].append(f"{len(wrong)} grouped samples are not "
                                          f"'{'/'.join(matching)}' in field '{field}'")
        return result

    # Case 2: no usable field -> rely on the GEO text or the paper, with a quoted phrase
    if field:
        result["warnings"].append(f"field '{field}' is not in the sample metadata")

    labels = _sample_labels(samples)
    evidence = answer.get("evidence") or ""
    geo_text = _normalise(" ".join([summary.get("title", ""),
                                    summary.get("summary", ""), *labels]))
    paper_text = _normalise(" ".join(paper_sentences or []))
    norm = _normalise(evidence)
    # where the quote was found: GEO first, then the paper (None = invented quote)
    if evidence and norm in geo_text:
        found_in = "geo"
    elif evidence and norm in paper_text:
        found_in = "paper"
    else:
        found_in = None
    found = found_in is not None
    match = answer.get("match")
    result.update({"timing_field": None, "match": match, "evidence": evidence,
                   "evidence_found": found, "evidence_source": found_in})
    # only reject a clear "no" backed by real evidence
    result["passed"] = not (match == "no" and found)
    if not result["passed"]:
        result["reason"] = (f"samples were taken '{answer.get('dataset_timepoint')}', "
                            f"the question asks '{wanted}' (evidence: \"{evidence}\")")
    elif match != "yes" or not found:
        result["warnings"].append("time point of the samples could not be confirmed "
                                  "from the metadata")
    return result


def _ask(text, model):
    """One LLM call; returns (parsed JSON or None, raw text)."""
    response = get_client().chat.completions.create(
        model=model or os.getenv("DEFAULT_MODEL"),
        temperature=0,
        timeout=180,
        messages=[{"role": "user", "content": text}],
    )
    raw = response.choices[0].message.content or ""
    try:
        return _extract_json(raw), raw
    except (ValueError, json.JSONDecodeError):
        return None, raw


def check_timing(question, summary, samples, groups=None, model=None, paper_info=None):
    """Two LLM steps, each checked by code:
    1. read the question alone -> time point + the words that say it;
    2. only if there is a time point: read the dataset and the paper sentences.
    paper_info: optional, from paper.find_timing_text(accession)."""
    # Step 1: the question alone
    q, raw = _ask(QUESTION_PROMPT.format(question=question), model)
    if q is None:
        return {"checked": True, "passed": True, "raw": raw,
                "warnings": ["could not read the question's time point"]}
    first = evaluate_timing(q, summary, samples, question=question)
    if first.get("question_timepoint") not in ("before", "during", "after"):
        first["llm_answer"] = q            # "any" or not understood: no dataset step needed
        return first

    # Step 2: the dataset, for the time point found in the question
    paper_sentences = (paper_info or {}).get("sentences") or []
    text = DATASET_PROMPT.format(
        timepoint=q["question_timepoint"],
        title=summary.get("title", ""),
        summary=summary.get("summary", ""),
        labels="; ".join(_sample_labels(samples)),
        paper="\n".join(f"- {s}" for s in paper_sentences) or "(none)")
    d, raw = _ask(text, model)
    if d is None:
        return {"checked": True, "passed": True, "raw": raw,
                "question_timepoint": q["question_timepoint"],
                "warnings": ["could not read the dataset's time point"]}
    answer = {**q, **d}                    # one answer: question part + dataset part
    result = evaluate_timing(answer, summary, samples, groups, paper_sentences, question)
    result["paper_pmid"] = (paper_info or {}).get("pmid")
    result["llm_answer"] = answer
    return result