"""Naukri recruiter-assisted sourcing provider."""

from __future__ import annotations

from urllib.parse import quote_plus

from recruiter_ai.sourcing.provider import (
    BaseSourcingProvider,
    GeneratedQuery,
    ProviderCapability,
    SourcingContext,
    SourcingPlatform,
)


class NaukriSourcingProvider(BaseSourcingProvider):
    """Generates Naukri / Resdex search text and links. Recruiter AI never reads Naukri."""

    platform = SourcingPlatform.NAUKRI.value
    platform_name = "Naukri"
    capabilities = {
        ProviderCapability.QUERY_GENERATION,
        ProviderCapability.ASSISTED_SEARCH,
    }

    def generate_query(self, context: SourcingContext) -> GeneratedQuery:
        title_term = f'"{context.role_title}"'
        
        # Build boolean expression for Naukri Resdex
        terms: list[str] = [title_term]
        if context.must_have_skills:
            skill_terms = [f'"{s.strip()}"' for s in context.must_have_skills[:4] if s.strip()]
            if skill_terms:
                terms.append(f"({' AND '.join(skill_terms)})")

        boolean_expression = " AND ".join(terms)
        query_string = f"{context.role_title} " + " ".join(context.must_have_skills[:3])

        target_url = f"https://www.naukri.com/candidates?keywords={quote_plus(query_string.strip())}"

        search_tips = [
            "Paste the Boolean string directly into the Naukri Resdex keyword search box.",
            "Set 'Active In' to 15 or 30 days for maximum responsiveness in the Indian talent market.",
            "Filter by Notice Period (e.g. 15-30 days) to find immediately available talent.",
        ]

        filters = {
            "keywords": context.must_have_skills[:5],
            "role": context.role_title,
            "location": context.location,
        }

        return GeneratedQuery(
            platform=self.platform,
            platform_name=self.platform_name,
            query_string=query_string.strip(),
            boolean_expression=boolean_expression,
            target_url=target_url,
            search_tips=search_tips,
            filters=filters,
            capabilities=[c.value for c in self.capabilities],
        )
