"""
Tools for looking up datasets in NCBI GEO.

Uses NCBI's official API (E-utilities) through Biopython's Entrez module.
"""

import os

from Bio import Entrez
from dotenv import load_dotenv

load_dotenv()
Entrez.email = os.getenv("NCBI_EMAIL")  # NCBI requires an email address


def get_geo_summary(accession):
    """Return basic information about a GEO series, e.g. "GSE309002"."""
    # 1. Find NCBI's internal ID for the accession
    handle = Entrez.esearch(db="gds", term=f"{accession}[ACCN] AND gse[ETYP]")
    record = Entrez.read(handle)
    handle.close()
    ids = record["IdList"]

    # 2. Not found -> return an error instead of crashing
    if not ids:
        return {"error": f"{accession} not found in GEO"}

    # 3. Fetch the summary for that ID
    handle = Entrez.esummary(db="gds", id=ids[0])
    summary = Entrez.read(handle)[0]
    handle.close()

    # 4. Keep only the fields we need
    return {
        "accession": summary.get("Accession"),
        "title": summary.get("title"),
        "organism": summary.get("taxon"),
        "data_type": summary.get("gdsType"),
        "n_samples": int(summary.get("n_samples", 0)),
        "release_date": summary.get("PDAT"),
        "summary": summary.get("summary"),
    }


if __name__ == "__main__":
    print(get_geo_summary("GSE309002"))
    print(get_geo_summary("GSE999999999"))
