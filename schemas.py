"""
The agreed output format of the answerability check.

This file is the interface between the two theses: the check produces
results in this shape, and the protocol-generation part reads them.
Change it only together.

Usage:
    from schemas import load_result
    result = load_result("examples/not_answerable.json")
    print(result.verdict, result.missing)
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Plan(BaseModel):
    """What the question asks for, as understood by the LLM."""
    model_config = ConfigDict(extra="allow")
    organism: str | None = None
    tissue: str | None = None
    groups: list[str | None] | None = None
    data_type: str | None = None
    measurement: str | None = None
    clear: bool | None = None
    clarifying_question: str | None = None


class CandidateCheck(BaseModel):
    """One dataset that was checked, and why it passed or failed."""
    model_config = ConfigDict(extra="allow")
    accession: str
    passed: bool
    reason: str
    attempts: int | None = None


class Choices(BaseModel):
    """The judgment calls behind the grouping (only when answerable)."""
    model_config = ConfigDict(extra="allow")
    group_field: str | None = None
    filters: dict[str, str] = Field(default_factory=dict)
    mapping: dict[str, str] = Field(default_factory=dict)
    paired: bool | None = None
    notes: str | None = None


class Pairing(BaseModel):
    """Patients counted by code (only when answerable)."""
    shared_patients: int = 0
    duplicate_patients: dict[str, list[str]] = Field(default_factory=dict)


class AnswerabilityResult(BaseModel):
    """The full result of one answerability check."""
    model_config = ConfigDict(extra="allow")
    question: str
    verdict: Literal["answerable", "not_answerable", "unclear"]
    plan: Plan
    candidates_checked: list[CandidateCheck] = Field(default_factory=list)
    chosen_dataset: str | None = None
    choices: Choices | None = None                 # answerable only
    pairing: Pairing | None = None                 # answerable only
    group_sizes: dict[str, int] | None = None 
    patient_counts: dict[str, int] | None = None   # answerable only
    missing: str | None = None                     # not_answerable only
    problems: list[str] | None = None              # unclear only
    clarifying_question: str | None = None         # unclear only


def load_result(path):
    """Read a result JSON file and check that it matches the format."""
    return AnswerabilityResult.model_validate_json(Path(path).read_text(encoding="utf-8"))
