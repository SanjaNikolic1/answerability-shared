# 🔗 answerability-shared

> **The shared part between two bachelor theses (AG Nahnsen, Tübingen):**
> Sanja's answerability check decides whether a biological question can be answered with public data.
> If it can't, Sanem's part takes over and suggests experiments.

---

## 📦 What's in here

| File / folder | What it is |
| --- | --- |
| `schemas.py` | **The agreed output format** – the interface between the two theses |
| `examples/` | Three real results: `answerable`, `not_answerable`, `unclear` |
| `run_check.py` | Runs the check on your own question and saves the result as JSON |
| `agent/`, `tools/` | A **copy** of the answerability check (version in `VERSION`) |
| `VERSION` | Which version of the check this copy is |

**What the check does, step by step** (files in `agent/` and `tools/`):

| Step | File | What happens |
| --- | --- | --- |
| 1 | `agent/answerability.py` | The question becomes a plan (LLM); too vague → `unclear` |
| 2 | `tools/geo_search.py`, `tools/shortlist.py` | If no datasets are given: search GEO, filter by rules, LLM ranks the best candidates |
| 3 | `tools/geo.py`, `tools/suitability.py` | Study level: RNA-seq? right organism? enough samples? |
| 4 | `tools/samples.py`, `tools/grouping.py` | Sample level: split the samples into the two groups (LLM proposes, code checks) |
| 5 | `tools/paper.py`, `tools/definition.py` | Use the linked paper's own group definition when it states one clearly |
| 6 | `tools/treatment.py` | Does the dataset's treatment match the question? |
| 7 | `tools/data_availability.py` | Can the data be downloaded? Raw reads in SRA, or processed counts on GEO |

---

## 🧭 The three possible results

| Verdict | Meaning | Most important fields |
| --- | --- | --- |
| `answerable` | A suitable public dataset was found | `chosen_dataset`, `choices` (how samples were grouped), `group_sizes`, `patient_counts`, **`warnings`**, `data_availability` |
| `not_answerable` | No candidate dataset fits | **`missing`** – what data would be needed (starting point for an experiment) |
| `unclear` | The question is too vague to plan an analysis | `problems`, `clarifying_question` |

Every result also contains:

| Field | Meaning |
| --- | --- |
| `question` | The question as asked |
| `plan` | How the question was understood: organism, tissue, disease, two groups, treatment, data type, measurement, search terms |
| `candidates_checked` | Each dataset that was checked, whether it passed, and why |
| `search` | Log of the automatic GEO search (`null` if datasets were given by hand) |
| `model` | Which AI model produced the result |
| `check_version` | Which version of the check produced it |

**Extra fields when `answerable`:**

| Field | Meaning |
| --- | --- |
| `warnings` | **Read this first.** Every point to double-check, e.g. a judgement call on stable disease (SD), missing patient IDs, a treatment that only partly matches |
| `patient_counts` | Patients per group; `null` for a group = unknown (samples have no patient IDs) |
| `pairing` | Patients that appear in both groups, or with several samples in one group |
| `groups` | The GEO sample IDs in each group |
| `treatment_check` | How well the dataset's treatment matches the question's |
| `data_availability` | `route`: `raw_reads` (SRA), `processed_counts` (GEO files only), `unknown` |
| `study_definition` | Whether the paper's group definition was found and applied |

👉 Start with `examples/not_answerable.json` – it's the case that leads into experiment design.
For more detail on what data is missing, also read `plan` (it names the disease and treatment; `missing` is a short summary).

---

## ▶️ How to use it

**1. Read a result in your own code:**

```python
from schemas import load_result

result = load_result("examples/not_answerable.json")
if result.verdict == "not_answerable":
    print(result.missing)   # what data would be needed
    print(result.plan)      # organism, groups, measurement
```

`load_result` also checks that the file really matches the format.

**2. Run the check on a new question** (with your own ML Cloud key; the ML Cloud API needs the university network or VPN):

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env          # then put YOUR OWN values into .env
```

`.env` needs: `MLCLOUD_API_KEY`, `MLCLOUD_BASE_URL`, `DEFAULT_MODEL`, `NCBI_EMAIL`.

Let the check search GEO itself:

```
.venv\Scripts\python.exe run_check.py "Do melanoma patients who respond to anti-PD-1 therapy differ from non-responders in gene expression before treatment?"
```

Or give the datasets to check:

```
.venv\Scripts\python.exe run_check.py "How does heat shock change gene expression in mouse T cells?" GSE91061 GSE309002
```

The result is saved in `results/`. A run can take several minutes (LLM calls and GEO downloads).

> Calling `.venv\Scripts\python.exe` directly avoids PowerShell's "execution policy" error from `Activate.ps1`.

---

## 🤝 How we work together

| Rule | Why |
| --- | --- |
| **The check is developed in Sanja's own repository.** This folder only holds a copy. | There is always exactly one "real" version |
| **Want a change in the check?** Open an *Issue*, or propose it as a *Pull Request*. Sanja reviews it and takes it over into her repository. | No two versions drifting apart; GitHub records who changed what |
| **The format (`schemas.py`) is changed only together.** | Both theses depend on it |
| **Each of us uses our own API key.** `.env` is never committed. | Keys are personal |
| **Credit:** the answerability check is by S. Nikolic; work built on top of it is credited to its author. | Clear authorship for both theses |

---

## 📜 Versions of the check
| Version | Date | Change |
| --- | --- | --- |
| v5 | 2026-10-28 | First shared copy: plan, unclear check, dataset checks, grouping with self-correction, pairing |
| v6 | 2026-10-29 | Patients counted per group (`patient_counts`); minimum group size applies to patients |
| v7 | – | Automatic GEO search when no datasets are given (`search`; plan gets `disease`, `search_terms`) |
| v8 | – | `patient_counts` is `null` when samples have no patient IDs (instead of guessing) |
| v9 | – | Treatment check (`treatment_check`); plan gets `treatment` |
| v10 | 2026-11-24 | `warnings` list; data availability check (`data_availability`); paper's group definition (`study_definition`); schema updated (only new fields, `patient_counts` may be `null`) |
| v11 | 2026-12-08 | Timing check: were the samples taken at the time the question asks for (before / during / after treatment)? New fields `timing` and `confirm_questions` (questions the user should answer before using the result). Schema updated (only new fields) |

v7–v9 were not shared separately; v10 contains all of them.
Note: the `VERSION` file said `v5` until v11 by mistake; it is correct from v11 on.