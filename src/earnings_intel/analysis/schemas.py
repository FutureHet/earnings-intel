"""Pydantic v2 schemas for structured LLM reports and validator findings."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DriverClaim(BaseModel):
    claim: str
    metric_refs: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    unverified: bool = False


class RiskClaim(BaseModel):
    claim: str
    citations: list[str] = Field(default_factory=list)
    unverified: bool = False


class ReportPayload(BaseModel):
    headline: str
    drivers: list[DriverClaim] = Field(default_factory=list)
    risks: list[RiskClaim] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class ValidationFinding(BaseModel):
    code: str  # UNVERIFIED_NUMBER | MISSING_CITATION | INVALID_CITATION | ADVISORY_LANGUAGE
    severity: str  # error | warning
    location: str
    detail: str


class ValidationResult(BaseModel):
    is_valid: bool
    findings: list[ValidationFinding] = Field(default_factory=list)
    checked_numbers: int = 0
    flagged_numbers: int = 0
