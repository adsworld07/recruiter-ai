"""Sourcing provider abstractions, capability declarations, and query schema.

Follows Recruiter AI principles:
- Deterministic query generation based on Ideal Candidate characteristics and Hiring Goal.
- Recruiter-assisted: a search string and a link the recruiter opens. Nothing is read from those sites.
- Explicit capability flags (e.g. direct profile sync is explicit if enabled/disabled).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any
from urllib.parse import quote_plus

from pydantic import BaseModel, Field


class SourcingPlatform(StrEnum):
    LINKEDIN = "linkedin"
    NAUKRI = "naukri"
    GITHUB = "github"
    CUSTOM = "custom"


class ProviderCapability(StrEnum):
    QUERY_GENERATION = "query_generation"
    ASSISTED_SEARCH = "assisted_search"
    DIRECT_SYNC = "direct_sync"
    BULK_EXPORT = "bulk_export"


class SourcingContext(BaseModel):
    """Context extracted from Hiring Goal and Ideal Candidate characteristics."""

    role_title: str
    must_have_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    location: str | None = None
    seniority: str | None = None
    target_count: int = 20


class GeneratedQuery(BaseModel):
    """Platform-specific query and assisted search artifacts."""

    platform: str
    platform_name: str
    query_string: str
    boolean_expression: str
    target_url: str
    search_tips: list[str] = Field(default_factory=list)
    filters: dict[str, Any] = Field(default_factory=dict)
    capabilities: list[str] = Field(default_factory=list)


class BaseSourcingProvider(ABC):
    """Abstract base class for all external sourcing platforms."""

    platform: str
    platform_name: str
    capabilities: set[ProviderCapability]

    @abstractmethod
    def generate_query(self, context: SourcingContext) -> GeneratedQuery:
        """Generate a deterministic search query and outbound URL."""
        pass
