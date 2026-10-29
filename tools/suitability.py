"""
Suitability checks: is a GEO dataset usable for an RNA-seq comparison?

Project rule: the LLM proposes, code checks.
These checks are plain rules - no LLM involved.
"""

RNASEQ_TYPE = "Expression profiling by high throughput sequencing"
MIN_SAMPLES = 6  # roughly 3 per group for a two-group comparison


def check_suitability(summary, organism=None, min_samples=MIN_SAMPLES):
    """Check a GEO summary (from get_geo_summary) against simple rules.

    Returns a dictionary:
        {"accession": ..., "passed": True/False,
         "checks": [{"rule": ..., "passed": ..., "detail": ...}, ...]}
    Every rule is reported with its reason, so the agent (and I) can see
    exactly why a dataset was accepted or rejected.
    """
    # The lookup itself failed (e.g. accession not found)
    if "error" in summary:
        return {
            "accession": None,
            "passed": False,
            "checks": [{"rule": "found", "passed": False, "detail": summary["error"]}],
        }

    checks = []

    # Rule 1: it must be RNA-seq data
    data_type = summary.get("data_type") or ""
    checks.append({
        "rule": "data_type",
        "passed": RNASEQ_TYPE in data_type,
        "detail": f"data type is '{data_type}'",
    })

    # Rule 2: the right organism (only checked if the plan names one)
    if organism:
        found = summary.get("organism") or ""
        checks.append({
            "rule": "organism",
            "passed": organism.lower() in found.lower(),
            "detail": f"expected {organism}, found '{found}'",
        })

    # Rule 3: enough samples in total
    n = summary.get("n_samples") or 0
    checks.append({
        "rule": "sample_count",
        "passed": n >= min_samples,
        "detail": f"{n} samples (need at least {min_samples})",
    })

    return {
        "accession": summary.get("accession"),
        "passed": all(c["passed"] for c in checks),
        "checks": checks,
    }


if __name__ == "__main__":
    from tools.geo import get_geo_summary

    # A methylation study, an RNA-seq study, and an accession that doesn't exist
    for acc in ["GSE309002", "GSE91061", "GSE999999999"]:
        result = check_suitability(get_geo_summary(acc), organism="Homo sapiens")
        status = "PASS" if result["passed"] else "FAIL"
        print(f"\n{acc}: {status}")
        for c in result["checks"]:
            mark = "ok" if c["passed"] else "NO"
            print(f"  [{mark}] {c['rule']}: {c['detail']}")
