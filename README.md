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

---

## 🧭 The three possible results

| Verdict | Meaning | Most important fields |
| --- | --- | --- |
| `answerable` | A suitable public dataset was found | `chosen_dataset`, `choices` (how samples were grouped), `group_sizes`, `pairing` |
| `not_answerable` | No candidate dataset fits | **`missing`** – what data would be needed (starting point for an experiment) |
| `unclear` | The question is too vague to plan an analysis | `problems`, `clarifying_question` |

Every result also contains:

| Field | Meaning |
| --- | --- |
| `question` | The question as asked |
| `plan` | How the question was understood: organism, tissue, two groups, data type, measurement |
| `candidates_checked` | Each dataset that was checked, whether it passed, and why |
| `model` | Which AI model produced the result |
| `check_version` | Which version of the check produced it |

👉 Start with `examples/not_answerable.json` – it's the case that leads into experiment design.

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

**2. Run the check on a new question** (with your own ML Cloud key):

```
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env          # then put YOUR OWN key into .env
python run_check.py "How does heat shock change gene expression in mouse T cells?" GSE91061 GSE309002
```

The result is saved in `results/`.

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