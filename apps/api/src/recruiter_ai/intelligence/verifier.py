import re


def normalize_whitespace(text: str) -> str:
    """Normalize consecutive whitespace to a single space."""
    return re.sub(r"\s+", " ", text.strip())


def verify_span(verbatim_text: str, source_text: str) -> bool:
    """
    Verify that the verbatim_text exists in the source_text.
    Both texts are whitespace-normalized before comparison.
    Case-sensitive, character-faithful substring check.
    """
    if not verbatim_text or not source_text:
        return False

    normalized_verbatim = normalize_whitespace(verbatim_text)
    normalized_source = normalize_whitespace(source_text)

    return normalized_verbatim in normalized_source


def normalize_function(verbatim_text: str | None) -> str | None:
    """Map a resume title onto the J2 closed function list (most specific rule
    first). Returns None when the title cannot be mapped confidently."""
    from recruiter_ai.intelligence.function_taxonomy import classify_title

    return classify_title(verbatim_text)
