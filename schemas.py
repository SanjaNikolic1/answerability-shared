"""
The agreed output format of the answerability check (matches answerability v11).

This file is the interface between the two theses: the check produces
results in this shape, and the protocol-generation part reads them.

Changes since v5 (all backward compatible - only additions and one widened type):
  - Plan: new fields disease, treatment, search_terms
  - patient_counts: a group's count can be None (= unknown, no patient IDs)
  - new result fields: groups, samples_with_missing_patient_id, treatment_check,
    data_availability, study_definition, warnings, search
Changes in v11 (backward compatible - only additions):
  - new result field timing: does the sampling time point match the question?
  - new result field confirm_questions: questions the user should answer before
    the result is used (e.g. "I read your question as ... Is that right?")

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
    disease: str | None = None
    groups: list[str | None] | None = None
    data_type: str | None = None
    measurement: str | None = None
    treatment: str | None = None
    search_terms: list[str] | None = None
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
    filters: dict[str, str] | None = Field(default_factory=dict)
    mapping: dict[str, str] = Field(default_factory=dict)
    paired: bool | None = None
    notes: str | None = None


class Pairing(BaseModel):
    """Patients counted by code (only when answerable)."""
    shared_patients: int = 0
    duplicate_patients: dict[str, list[str]] = Field(default_factory=dict)


class TreatmentCheck(BaseModel):
    """Does the dataset's treatment match the question? (answerable only)"""
    model_config = ConfigDict(extra="allow")
    passed: bool | None = None
    dataset_treatment: str | None = None
    warning: str | None = None


class DataAvailability(BaseModel):
    """Can the data be downloaded, and which pipeline route fits? (answerable only)"""
    model_config = ConfigDict(extra="allow")
    route: Literal["raw_reads", "processed_counts", "none", "unknown"] | None = None
    reason: str | None = None
    warning: str | None = None


class StudyDefinition(BaseModel):
    """The linked paper's group definition, and whether it was applied."""
    model_config = ConfigDict(extra="allow")
    checked: bool | None = None
    usable: bool | None = None
    applied: bool | None = None
    pmid: str | None = None
    comparison: str | None = None


class TimingCheck(BaseModel):
    """Does the time point of the samples match the question? (v11)

    question_timepoint: what the question asks for ("before", "during", "after", "any").
    timepoint_source:   "explicit" (standard time word in the question, may reject a
                        dataset) or "interpreted" (never rejects; asks the user instead).
    Either a sample field was checked (timing_field + matching_values) or a quote from
    GEO or the paper was used (evidence + evidence_source).
    """
    model_config = ConfigDict(extra="allow")
    checked: bool | None = None
    passed: bool | None = None
    question_timepoint: str | None = None
    question_time_phrase: str | None = None
    timepoint_source: Literal["explicit", "interpreted"] | None = None
    timing_field: str | None = None
    matching_values: list[str] | None = None
    samples_matching: int | None = None
    samples_wrong_timepoint: list[str] | None = None
    match: str | None = None
    evidence: str | None = None
    evidence_found: bool | None = None
    evidence_source: str | None = None
    reason: str | None = None
    needs_confirmation: bool | None = None
    confirm_question: str | None = None
    would_reject_reason: str | None = None
    paper_pmid: str | int | None = None
    warnings: list[str] = Field(default_factory=list)


class AnswerabilityResult(BaseModel):
    """The full result of one answerability check."""
    model_config = ConfigDict(extra="allow")
    question: str
    verdict: Literal["answerable", "not_answerable", "unclear"]
    plan: Plan
    candidates_checked: list[CandidateCheck] = Field(default_factory=list)
    chosen_dataset: str | None = None
    choices: Choices | None = None                          # answerable only
    pairing: Pairing | None = None                          # answerable only
    group_sizes: dict[str, int] | None = None               # answerable only
    patient_counts: dict[str, int | None] | None = None     # answerable only; None = unknown
    groups: dict[str, list[str]] | None = None              # answerable only: sample IDs per group
    samples_with_missing_patient_id: dict[str, int] | None = None  # answerable only
    treatment_check: TreatmentCheck | None = None           # answerable only
    data_availability: DataAvailability | None = None       # answerable only
    study_definition: StudyDefinition | None = None         # answerable only
    timing: TimingCheck | None = None                       # answerable only (v11)
    confirm_questions: list[str] = Field(default_factory=list)  # answerable only (v11)
    warnings: list[str] = Field(default_factory=list)       # answerable only: points to double-check
    search: dict | None = None                              # search log, None if candidates were given
    missing: str | None = None                              # not_answerable: data needed; unclear: plan error
    problems: list[str] | None = None                       # unclear only
    clarifying_question: str | None = None                  # unclear only


def load_result(path):
    """Read a result JSON file and check that it matches the format."""
    return AnswerabilityResult.model_validate_json(Path(path).read_text(encoding="utf-8"))