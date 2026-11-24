"""LLM shortlist: pick the most promising GEO series for a question.

The search plus pre-filter can return 100+ series. Before the expensive
suitability check, the LLM reads only title and summary and picks the
best few. Code then checks the LLM's answer: accessions that were not
in the input are dropped and logged (a hallucination check).
"""

import json
import os

from agent.llm import get_client

PROMPT = """Research question: {question}

Below are GEO datasets (accession | title | summary). Pick at most {k} that are
most likely to answer the question with bulk RNA-seq. Ignore datasets that only
share keywords. Answer ONLY with a JSON list, no other text:
[{{"accession": "GSE...", "score": 0-10, "reason": "one short sentence"}}]

{datasets}"""


def _parse_json_list(text: str) -> list:
    """Take the part between the first '[' and the last ']' and parse it."""
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        return []
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []


def shortlist(question: str, candidates: list[dict], k: int = 10, max_k: int = 20,
              batch_size: int = 40, model: str | None = None) -> dict:
    client = get_client()
    model = model or os.getenv("DEFAULT_MODEL")
    picks, unknown = [], []

    for i in range(0, len(candidates), batch_size):
        batch = candidates[i:i + batch_size]
        valid = {c["accession"] for c in batch}
        lines = "\n".join(
            f"{c['accession']} | {c['title']} | {c['summary'][:300]}" for c in batch
        )
        print(f"  batch {i // batch_size + 1} of {-(-len(candidates) // batch_size)} ...", flush=True)
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            timeout=180,  # fail clearly instead of waiting forever
            messages=[{"role": "user", "content": PROMPT.format(
                question=question, k=k, datasets=lines)}],
        )
        for pick in _parse_json_list(response.choices[0].message.content):
            if pick.get("accession") in valid:
                picks.append(pick)
            else:
                unknown.append(pick)  # the LLM named something it wasn't given

        picks.sort(key=lambda p: p.get("score", 0), reverse=True)
    if len(picks) > k:
        cutoff = picks[k - 1].get("score", 0)  # score of the k-th pick
        top = [p for p in picks if p.get("score", 0) >= cutoff][:max_k]
    else:
        top = picks
    return {"shortlist": top, "all_picks": picks,
            "unknown_accessions": unknown,
            "batches": -(-len(candidates) // batch_size)}

