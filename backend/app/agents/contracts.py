"""Validated public outputs exchanged by curriculum agents."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Plan(Contract):
    objective: str
    focus_areas: list[str] = Field(max_length=12)
    industry_query: str = Field(min_length=1, max_length=200)
    location: str = Field(default="India", max_length=100)
    benchmark_query: str = Field(default="", max_length=200)


class Finding(Contract):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    category: Literal["MISSING_SKILL", "WEAK_COVERAGE", "ACADEMIC_BENCHMARK", "PREREQUISITE", "PRACTICAL_GAP", "REDUNDANCY"]
    importance: float = Field(ge=0, le=1)
    coverage: float = Field(ge=0, le=1)
    course_id: str | None = None
    evidence_ids: list[str] = Field(min_length=1, max_length=12)
    recommended_action: str


class Findings(Contract):
    summary: str
    findings: list[Finding] = Field(max_length=30)
    limitations: list[str]


class Proposal(Contract):
    gap_id: str
    category: Literal["NEW_SUBJECT", "NEW_TOPIC", "PRACTICAL_LAB", "UPDATE_SUBJECT", "COURSE_OUTCOME", "SEQUENCING"]
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    expected_benefit: str = Field(min_length=1)
    estimated_effort: Literal["LOW", "MEDIUM", "HIGH"]
    proposed_content: list[str] = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class Proposals(Contract):
    summary: str
    recommendations: list[Proposal] = Field(max_length=30)


class Review(Contract):
    passed: bool
    feedback: list[str]
    summary: str


class Decision(Contract):
    action: Literal["tool", "finish"]
    tool: str | None = None
    arguments: dict = Field(default_factory=dict)
    output: dict | None = None
