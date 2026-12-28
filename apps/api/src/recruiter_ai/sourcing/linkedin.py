"""LinkedIn recruiter-assisted sourcing provider."""

from __future__ import annotations

from urllib.parse import quote_plus

from recruiter_ai.sourcing.provider import (
    BaseSourcingProvider,
    GeneratedQuery,
    ProviderCapability,
    SourcingContext,
    SourcingPlatform,
)


class LinkedInSourcingProvider(BaseSourcingProvider):
    """Generates precise LinkedIn People Search queries and direct search links.

    Text and a link only: the recruiter opens the search in their own browser.
    Recruiter AI never reads LinkedIn.
    """

    platform = SourcingPlatform.LINKEDIN.value
    platform_name = "LinkedIn"
    capabilities = {
        ProviderCapability.QUERY_GENERATION,
        ProviderCapability.ASSISTED_SEARCH,
    }

    def generate_query(self, context: SourcingContext) -> GeneratedQuery:
        title_term = f'"{context.role_title}"'
        
        # Build boolean expression
        terms: list[str] = [title_term]
        
        if context.must_have_skills:
            # Top 3 must-have skills formatted as quoted terms
            skill_terms = [f'"{s.strip()}"' for s in context.must_have_skills[:3] if s.strip()]
            if skill_terms:
                terms.append(f"({' AND '.join(skill_terms)})")

        if context.location:
            terms.append(f'"{context.location.strip()}"')

        boolean_expression = " AND ".join(terms)
        
        # Query string for general input / keywords
        query_string = f"{context.role_title} " + " ".join(context.must_have_skills[:3])
        if context.location:
            query_string += f" {context.location}"
            
        target_url = f"https://www.linkedin.com/search/results/people/?keywords={quote_plus(boolean_expression)}"

        search_tips = [
            "Use the 'People' filter tab on LinkedIn to view candidate profiles directly.",
            "Filter by 'Current Company' or 'Past Company' if targeting specific industry backgrounds.",
            "Enable 'Open to Work' spotlights if using LinkedIn Recruiter or Sales Navigator.",
        ]

        filters = {
            "title": context.role_title,
            "skills": context.must_have_skills[:5],
            "location": context.location,
            "seniority": context.seniority,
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
