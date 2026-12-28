"""Recruiter AI Sourcing subsystem."""

from recruiter_ai.sourcing.github import GitHubSourcingProvider
from recruiter_ai.sourcing.linkedin import LinkedInSourcingProvider
from recruiter_ai.sourcing.naukri import NaukriSourcingProvider
from recruiter_ai.sourcing.provider import (
    BaseSourcingProvider,
    GeneratedQuery,
    ProviderCapability,
    SourcingContext,
    SourcingPlatform,
)
from recruiter_ai.sourcing.registry import SourcingRegistry, get_sourcing_registry

__all__ = [
    "BaseSourcingProvider",
    "GeneratedQuery",
    "GitHubSourcingProvider",
    "LinkedInSourcingProvider",
    "NaukriSourcingProvider",
    "ProviderCapability",
    "SourcingContext",
    "SourcingPlatform",
    "SourcingRegistry",
    "get_sourcing_registry",
]
