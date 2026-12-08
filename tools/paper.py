"""Find the paper behind a GEO dataset and the sentences that define the groups.

By default the agent should follow the study's
own definition (e.g. how SD is handled). GEO rarely states it; the paper does
(Riaz et al.: "responders (CR/PR) compared with non-responders (PD)").

Step 1 (this file, code only):
    GEO series -> linked PubMed ID -> full text from PMC (if open) or abstract
    -> score sentences about response / group definitions, Methods first.
Step 2 (later): the LLM reads these sentences; code checks its quote.
"""

import html
import os
import re
import time

from Bio import Entrez
from dotenv import load_dotenv

load_dotenv()
Entrez.email = os.getenv("NCBI_EMAIL")

# Strong signals for a sentence that DEFINES groups (score 2 each)
STRONG = ("recist", "cr/pr", "stable disease", "complete response", "partial response",
          "progressive disease", "classified", "grouped", "defined as", "considered",
          "benefit", "non-responder", "responder", "resistant", "responsive")
# Weak signal: response is mentioned at all (score 1)
WEAK = ("respon",)
METHODS_BONUS = 3

# Signals for a sentence about WHEN samples were taken (used by tools/timing.py)
TIMING_STRONG = ("biops", "baseline", "pre-treatment", "pretreatment", "on-treatment",
                 "on treatment", "prior to", "before treatment", "before therapy",
                 "during treatment", "during therapy", "after the start", "after initiation",
                 "after start", "months after", "weeks after", "days after", "time point",
                 "timepoint", "resected", "collected", "obtained")
TIMING_WEAK = ("treat", "therap")
END_OF_METHODS = re.compile(r"data availability|acknowledg|references|author contributions"
                            r"|competing interests|supplementary", re.I)


def find_pubmed_ids(accession):
    """PubMed IDs that GEO lists as citations of the series."""
    uid = str(200000000 + int(accession[3:]))
    handle = Entrez.esummary(db="gds", id=uid)
    docs = Entrez.read(handle)
    handle.close()
    return [str(int(p)) for p in docs[0].get("PubMedIds", [])] if docs else []


def _pmc_id(pmid):
    """PMC ID of the paper's free full text, or None."""
    handle = Entrez.elink(dbfrom="pubmed", db="pmc", id=pmid, linkname="pubmed_pmc")
    result = Entrez.read(handle)
    handle.close()
    links = result[0].get("LinkSetDb", []) if result else []
    ids = [link["Id"] for link_set in links for link in link_set["Link"]]
    return ids[0] if ids else None


def _strip_xml(xml):
    text = re.sub(r"<[^>]+>", " ", xml)
    return " ".join(html.unescape(text).split())


def _methods_xml(body):
    """The part of the body from the first section titled '...Method...' to the
    end of the methods (data availability, references, ...). '' if none found."""
    titles = list(re.finditer(r"<title[^>]*>(.*?)</title>", body, re.S))
    start = next((t.start() for t in titles if "method" in t.group(1).lower()), None)
    if start is None:
        return ""
    end = next((t.start() for t in titles
                if t.start() > start and END_OF_METHODS.search(t.group(1))), len(body))
    return body[start:end]


def get_paper_text(pmid):
    """Full text (and its Methods part) from PMC if available, otherwise the abstract."""
    pmc = _pmc_id(pmid)
    time.sleep(0.4)
    if pmc:
        handle = Entrez.efetch(db="pmc", id=pmc, retmode="xml")
        xml = handle.read()
        handle.close()
        if isinstance(xml, bytes):
            xml = xml.decode("utf-8", errors="replace")
        body = xml.split("<body", 1)[1] if "<body" in xml else xml  # skip metadata
        text = _strip_xml(body)
        if len(text) > 2000:  # some PMC records only contain the abstract
            return {"source": "pmc_fulltext", "pmc_id": pmc, "text": text,
                    "methods": _strip_xml(_methods_xml(body))}
    handle = Entrez.efetch(db="pubmed", id=pmid, rettype="abstract", retmode="text")
    text = handle.read()
    handle.close()
    return {"source": "abstract", "pmc_id": pmc, "text": " ".join(text.split()),
            "methods": ""}


def _split_sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(‘'\"])", text) if len(s) > 20]


def _score(sentence, strong=STRONG, weak=WEAK):
    low = sentence.lower()
    return (2 * sum(k in low for k in strong)
            + sum(k in low for k in weak))


def relevant_sentences(text, methods="", max_sentences=30, min_score=3,
                       strong=STRONG, weak=WEAK):
    """The sentences most likely to define the groups, in reading order.
    Methods sentences get a bonus, because definitions usually live there.
    strong/weak: other keyword lists for other questions (e.g. TIMING_STRONG)."""
    methods_set = set(_split_sentences(methods))
    scored = []
    for i, s in enumerate(_split_sentences(text)):
        score = _score(s, strong, weak) + (METHODS_BONUS if s in methods_set else 0)
        if score >= min_score:
            scored.append((score, i, s))
    best = sorted(scored, key=lambda x: -x[0])[:max_sentences]
    return [s for _, _, s in sorted(best, key=lambda x: x[1])]


def find_definition_text(accession):
    """Everything step 2 needs: which paper, from where, and the relevant sentences."""
    pmids = find_pubmed_ids(accession)
    if not pmids:
        return {"found": False, "reason": "GEO lists no linked publication"}
    paper = get_paper_text(pmids[0])
    return {"found": True, "pmid": pmids[0], "source": paper["source"],
            "pmc_id": paper["pmc_id"], "n_characters": len(paper["text"]),
            "methods_found": bool(paper["methods"]),
            "sentences": relevant_sentences(paper["text"], paper["methods"])}


def find_timing_text(accession):
    """Like find_definition_text, but the sentences about WHEN samples were taken
    (biopsy timing, baseline, on-treatment ...). Used by tools/timing.py."""
    pmids = find_pubmed_ids(accession)
    if not pmids:
        return {"found": False, "reason": "GEO lists no linked publication"}
    paper = get_paper_text(pmids[0])
    return {"found": True, "pmid": pmids[0], "source": paper["source"],
            "pmc_id": paper["pmc_id"], "methods_found": bool(paper["methods"]),
            "sentences": relevant_sentences(paper["text"], paper["methods"],
                                            strong=TIMING_STRONG, weak=TIMING_WEAK)}