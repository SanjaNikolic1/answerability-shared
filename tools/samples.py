"""
Sample-level metadata for a GEO series.

get_geo_summary (tools/geo.py) describes the whole study.
This module fetches the details of every single sample - e.g. which patient
responded to treatment - which the grouping step needs later.

Uses the GEOparse library, which downloads the series' SOFT file from NCBI's
FTP server (not the website) and parses it.

Each sample also gets a "patient" ID if one can be found - either in a
characteristics field such as "patient id", or at the start of the sample
title (e.g. "Pt1_Pre_..." -> "Pt1"). This makes paired samples visible.
"""

import re
from collections import Counter
from pathlib import Path

import GEOparse

CACHE_DIR = Path("data/geo_cache")  # downloaded files are kept here

# Fields that usually hold a patient ID, and a title pattern like "Pt12_..."
PATIENT_FIELDS = ("patient id", "patient", "patient_id", "subject", "subject id",
                  "donor", "individual")
TITLE_PATTERN = re.compile(r"^(pt|patient|subject)[ _-]?(\d+)", re.IGNORECASE)


def parse_characteristics(lines):
    """Turn ["response: PD", "age: 54"] into {"response": "PD", "age": "54"}."""
    result = {}
    for line in lines:
        key, sep, value = line.partition(":")
        if sep:  # only lines that contain a colon
            result[key.strip().lower()] = value.strip()
    return result


def detect_patient(title, characteristics):
    """Find the patient a sample comes from, or None if unknown."""
    for key in PATIENT_FIELDS:
        if characteristics.get(key):
            return characteristics[key]
    match = TITLE_PATTERN.match(title)
    if match:
        return f"Pt{match.group(2)}"
    return None


def pairing_summary(samples):
    """Count how many patients contribute more than one sample."""
    counts = Counter(s["patient"] for s in samples if s.get("patient"))
    return {
        "samples_with_patient_id": sum(counts.values()),
        "n_patients": len(counts),
        "patients_with_several_samples": sum(1 for c in counts.values() if c > 1),
    }


def get_sample_metadata(accession):
    """Return one entry per sample: its ID, title and characteristics."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        gse = GEOparse.get_GEO(geo=accession, destdir=str(CACHE_DIR), silent=True)
    except Exception as exc:
        return {"error": f"Could not load {accession}: {exc}"}

    samples = []
    for sample_id, gsm in gse.gsms.items():
        title = gsm.metadata.get("title", [""])[0]
        characteristics = parse_characteristics(gsm.metadata.get("characteristics_ch1", []))
        samples.append({
            "sample": sample_id,
            "title": title,
            "patient": detect_patient(title, characteristics),
            "characteristics": characteristics,
        })
    return {"accession": accession, "n_samples": len(samples), "samples": samples}


def summarize_fields(samples):
    """Count the values of each characteristic, e.g. response: PD x23, CR x5."""
    counts = {}
    for s in samples:
        for key, value in s["characteristics"].items():
            counts.setdefault(key, Counter())[value] += 1
    return counts


if __name__ == "__main__":
    result = get_sample_metadata("GSE91061")
    if "error" in result:
        print(result["error"])
    else:
        print(f"{result['accession']}: {result['n_samples']} samples\n")
        print("First sample:", result["samples"][0], "\n")
        print("Pairing:", pairing_summary(result["samples"]), "\n")
        for key, counter in summarize_fields(result["samples"]).items():
            print(f"{key}: {dict(counter.most_common(8))}")
