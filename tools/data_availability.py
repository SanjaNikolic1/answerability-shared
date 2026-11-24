"""Data availability: can the dataset actually be run, and with which pipeline?

GEO's "Sample type: SRA" label is not enough: GSE294272 says SRA, but its raw
reads are only in EGA (controlled access). So we check what really exists:

    SRA records linked to the series  -> raw reads  -> fetchngs + rnaseq
    raw count files on GEO            -> counts     -> differentialabundance
    neither                           -> not runnable

Prof. Nahnsen (19 Nov): processed counts are fine; EGA access is not an option.
"""

import os
import re
import urllib.error
import urllib.request

from Bio import Entrez
from dotenv import load_dotenv

load_dotenv()
Entrez.email = os.getenv("NCBI_EMAIL")

# File names that look like raw counts vs. already normalised values
COUNT_WORDS = ("count", "featurecounts", "htseq", "raw.csv", "raw.txt", "raw.tsv")
NORMALISED_WORDS = ("fpkm", "rpkm", "tpm", "rld", "vst", "norm", "cpm")


def _suppl_url(accession):
    """GEO keeps supplementary files in folders like GSE91nnn/GSE91061/suppl/."""
    digits = accession[3:]
    stub = "GSEnnn" if len(digits) <= 3 else f"GSE{digits[:-3]}nnn"
    return f"https://ftp.ncbi.nlm.nih.gov/geo/series/{stub}/{accession}/suppl/"


def count_sra_records(accession):
    """How many SRA records are linked to this GEO series? 0 = no public raw reads.

    Uses NCBI's own link from the GEO entry to SRA (elink), because a text
    search for the GSE number misses them (tested: GSE91061 gave 0).
    """
    uid = str(200000000 + int(accession[3:]))  # GEO series ID in Entrez: GSE91061 -> 200091061
    handle = Entrez.elink(dbfrom="gds", db="sra", id=uid)
    result = Entrez.read(handle)
    handle.close()
    links = result[0].get("LinkSetDb", []) if result else []
    return sum(len(link_set["Link"]) for link_set in links)


def list_supplementary_files(accession):
    """File names in the series' suppl/ folder. [] = none, None = could not check."""
    try:
        with urllib.request.urlopen(_suppl_url(accession), timeout=60) as response:
            html = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return [] if exc.code == 404 else None
    except (urllib.error.URLError, TimeoutError):
        return None
    names = re.findall(r'href="([^"?/][^"]*)"', html)
    return sorted({n for n in names if n.startswith(accession)})


def check_data_availability(accession):
    """Decide the route: raw_reads, processed_counts, or none."""
    sra = count_sra_records(accession)
    files = list_supplementary_files(accession)
    lower = [f.lower() for f in files or []]

    counts = [f for f, low in zip(files or [], lower)
              if any(w in low for w in COUNT_WORDS)
              and not any(w in low for w in NORMALISED_WORDS)]
    normalised = [f for f, low in zip(files or [], lower)
                  if any(w in low for w in NORMALISED_WORDS)]
    per_sample = [f for f in files or [] if f.upper().endswith("_RAW.TAR")]

    result = {"sra_records": sra, "supplementary_files": files,
              "count_files": counts, "normalised_files": normalised}

    if sra > 0:
        result.update(route="raw_reads", pipeline="fetchngs -> rnaseq")
    elif counts:
        result.update(route="processed_counts", pipeline="differentialabundance",
                      warning="no raw reads in SRA - using the processed count files")
    elif per_sample:
        result.update(route="processed_counts", pipeline="differentialabundance",
                      warning="no raw reads in SRA; processed data only as per-sample "
                              "files in _RAW.tar - check that they contain raw counts")
    elif files is None:
        result.update(route="unknown", pipeline=None,
                      warning="no raw reads in SRA and the GEO file list could not be read")
    elif normalised:
        result.update(route="none", pipeline=None,
                      reason="no raw reads in SRA and only normalised values "
                             "(e.g. FPKM/TPM), no raw counts")
    else:
        result.update(route="none", pipeline=None,
                      reason="no raw reads in SRA and no processed count files on GEO")
    return result