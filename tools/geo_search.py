"""Automatic dataset search in GEO.

Turns the agent's plan into GEO search queries and returns candidate
series (GSE accessions) for the existing suitability check.

Search strategy: try the strictest query first; if it finds too few
series, relax it step by step. Every query that was tried is returned,
so the log shows exactly how the candidates were found.
"""

import os

from Bio import Entrez
from dotenv import load_dotenv

load_dotenv()
Entrez.email = os.getenv("NCBI_EMAIL")

RNASEQ_TYPE = '"expression profiling by high throughput sequencing"[DataSet Type]'


def build_queries(organism: str, topic: str, extra_terms: list[str]) -> list[str]:
    """Build search queries from strict to loose.

    organism:    e.g. "Homo sapiens"
    topic:       disease or tissue, e.g. "melanoma"
    extra_terms: words describing the comparison, including synonyms –
                 GEO records often use different words than the paper,
                 e.g. ["anti-PD-1", "nivolumab", "checkpoint", "immunotherapy"]
    """
    base = f'"{organism}"[Organism] AND gse[ETYP] AND "{topic}"'
    queries = []
    if extra_terms:
        extras = " OR ".join(f'"{t}"' for t in extra_terms)
        queries.append(f"{base} AND {RNASEQ_TYPE} AND ({extras})")  # 1: everything
    queries.append(f"{base} AND {RNASEQ_TYPE}")  # 2: drop the comparison words
    queries.append(base)  # 3: any data type – the suitability check filters later
    return queries


def _summaries(ids: list[str]) -> list[dict]:
    """Fetch title, sample count etc. for GEO internal IDs."""
    if not ids:
        return []
    with Entrez.esummary(db="gds", id=",".join(ids)) as handle:
        records = Entrez.read(handle)
    return [
        {
            "accession": r["Accession"],
            "title": r["title"],
            "summary": r["summary"],
            "n_samples": int(r["n_samples"]),
            "data_type": r["gdsType"],
            "organism": r["taxon"],
            "released": r["PDAT"],
        }
        for r in records
    ]


def search_geo(organism: str, topic: str, extra_terms: list[str],
               min_results: int = 3, max_results: int = 500) -> dict:
    """Search GEO, relaxing the query until at least min_results series are found.

    max_results is high on purpose: GEO returns the newest series first,
    so a small limit silently drops older studies.
    """
    tried = []
    for query in build_queries(organism, topic, extra_terms):
        with Entrez.esearch(db="gds", term=query, retmax=max_results) as handle:
            result = Entrez.read(handle)
        tried.append({"query": query, "hits": int(result["Count"])})
        if len(result["IdList"]) >= min_results:
            return {"candidates": _summaries(result["IdList"]), "queries_tried": tried}
    # Nothing reached min_results: return what the loosest query found.
    return {"candidates": _summaries(result["IdList"]), "queries_tried": tried}


def prefilter(candidates: list[dict], organism: str, min_samples: int = 10) -> dict:
    """Cheap rule-based filter before the LLM sees anything.

    Returns the kept candidates and, for the log, every rejected one with its reason.
    """
    kept, rejected = [], []
    for c in candidates:
        if c["organism"] != organism:
            reason = f"organism is {c['organism']}"
        elif c["data_type"] != "Expression profiling by high throughput sequencing":
            reason = f"data type is {c['data_type']}"
        elif c["n_samples"] < min_samples:
            reason = f"only {c['n_samples']} samples"
        else:
            kept.append(c)
            continue
        rejected.append({**c, "reason": reason})
    return {"kept": kept, "rejected": rejected}