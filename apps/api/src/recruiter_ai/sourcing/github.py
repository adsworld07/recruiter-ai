"""GitHub talent sourcing provider."""

from __future__ import annotations

from urllib.parse import quote_plus

from recruiter_ai.sourcing.provider import (
    BaseSourcingProvider,
    GeneratedQuery,
    ProviderCapability,
    SourcingContext,
    SourcingPlatform,
)


class GitHubSourcingProvider(BaseSourcingProvider):
    """Generates GitHub user search queries to find developers by language, location, and contributions."""

    platform = SourcingPlatform.GITHUB.value
    platform_name = "GitHub"
    capabilities = {
        ProviderCapability.QUERY_GENERATION,
        ProviderCapability.ASSISTED_SEARCH,
    }

    def generate_query(self, context: SourcingContext) -> GeneratedQuery:
        parts: list[str] = []
        
        # Add primary language / skill if technical
        languages = ["python", "typescript", "javascript", "go", "golang", "rust", "java", "c++", "ruby", "kotlin", "swift"]
        found_lang = None
        for skill in context.must_have_skills:
            if skill.lower().strip() in languages:
                found_lang = skill.lower().strip()
                if found_lang == "golang":
                    found_lang = "go"
                break

        if found_lang:
            parts.append(f"language:{found_lang}")
        elif context.must_have_skills:
            parts.append(context.must_have_skills[0].strip())

        if context.location:
            parts.append(f'location:"{context.location.strip()}"')

        # Add followers filter to discover established contributors
        parts.append("followers:>5")

        query_string = " ".join(parts)
        boolean_expression = query_string
        target_url = f"https://github.com/search?q={quote_plus(query_string)}&type=users"

        search_tips = [
            "Inspect candidate pinned repositories to see actual code quality and documentation.",
            "Verify commit frequency and contributions to relevant open-source libraries.",
        ]

        filters = {
            "language": found_lang,
            "location": context.location,
            "min_followers": 5,
        }

        return GeneratedQuery(
            platform=self.platform,
            platform_name=self.platform_name,
            query_string=query_string,
            boolean_expression=boolean_expression,
            target_url=target_url,
            search_tips=search_tips,
            filters=filters,
            capabilities=[c.value for c in self.capabilities],
        )
