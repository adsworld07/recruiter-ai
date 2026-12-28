"""Registry of sourcing providers."""

from __future__ import annotations

from recruiter_ai.sourcing.github import GitHubSourcingProvider
from recruiter_ai.sourcing.linkedin import LinkedInSourcingProvider
from recruiter_ai.sourcing.naukri import NaukriSourcingProvider
from recruiter_ai.sourcing.provider import (
    BaseSourcingProvider,
    GeneratedQuery,
    SourcingContext,
    SourcingPlatform,
)


class SourcingRegistry:
    """Registry maintaining active sourcing providers."""

    def __init__(self) -> None:
        self._providers: dict[str, BaseSourcingProvider] = {}
        # Register default standard providers
        self.register(LinkedInSourcingProvider())
        self.register(NaukriSourcingProvider())
        self.register(GitHubSourcingProvider())

    def register(self, provider: BaseSourcingProvider) -> None:
        self._providers[provider.platform] = provider

    def get(self, platform: str) -> BaseSourcingProvider | None:
        return self._providers.get(platform.lower().strip())

    def list_providers(self) -> list[BaseSourcingProvider]:
        return list(self._providers.values())

    def generate_plan(
        self,
        context: SourcingContext,
        sources: list[str] | None = None,
    ) -> list[GeneratedQuery]:
        """Generate targeted queries for the requested platforms (or all default if none specified)."""
        target_platforms = (
            [s.lower().strip() for s in sources]
            if sources
            else [
                SourcingPlatform.LINKEDIN.value,
                SourcingPlatform.NAUKRI.value,
                SourcingPlatform.GITHUB.value,
            ]
        )

        queries: list[GeneratedQuery] = []
        for plat in target_platforms:
            provider = self.get(plat)
            if provider:
                queries.append(provider.generate_query(context))
        return queries


_REGISTRY_INSTANCE: SourcingRegistry | None = None


def get_sourcing_registry() -> SourcingRegistry:
    """Get the singleton sourcing registry."""
    global _REGISTRY_INSTANCE
    if _REGISTRY_INSTANCE is None:
        _REGISTRY_INSTANCE = SourcingRegistry()
    return _REGISTRY_INSTANCE
