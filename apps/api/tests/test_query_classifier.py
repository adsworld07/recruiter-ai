import pytest

from recruiter_ai.twin.search_room import criteria
from recruiter_ai.twin.search_room.classifier import QueryIntent, _keyword_classify


def test_keyword_heuristics_hiring_bar():
    assert _keyword_classify("What are we looking for in this role?") == QueryIntent.HIRING_BAR
    assert _keyword_classify("What is the ideal candidate?") == QueryIntent.HIRING_BAR
    assert _keyword_classify("What matters for this job?") == QueryIntent.HIRING_BAR

def test_keyword_heuristics_comparison():
    assert _keyword_classify("Compare Alice and Bob") == QueryIntent.CANDIDATE_COMPARISON
    assert _keyword_classify("How does John stack up against Jane?") == QueryIntent.CANDIDATE_COMPARISON

def test_keyword_heuristics_statistics():
    assert _keyword_classify("How many candidates applied?") == QueryIntent.STATISTICAL_QUERY
    assert _keyword_classify("What is the total number of people?") == QueryIntent.STATISTICAL_QUERY

def test_keyword_heuristics_evidence():
    assert _keyword_classify("Show me evidence for Rahul's python skills") == QueryIntent.EVIDENCE_QUERY
    assert _keyword_classify("What evidence do we have?") == QueryIntent.EVIDENCE_QUERY

def test_keyword_heuristics_pool():
    assert _keyword_classify("What are the biggest gaps in the candidate pool?") == QueryIntent.POOL_ANALYSIS

def test_keyword_heuristics_explanation():
    assert _keyword_classify("Why is Rahul strong?") == QueryIntent.EVALUATION_EXPLANATION
    assert _keyword_classify("Why is Alice unknown?") == QueryIntent.EVALUATION_EXPLANATION

def test_keyword_heuristics_search():
    # Read against the whole pool by `criteria` before the classifier runs;
    # any other "who" goes to the model.
    assert criteria.read("Who has python experience?").subject == "python"
    assert _keyword_classify("Who has python experience?") is None
    assert _keyword_classify("Who are the strongest candidates?") == QueryIntent.CANDIDATE_SEARCH

def test_keyword_heuristics_unmatched():
    # Ambiguous or non-matching queries should return None for fallback to LLM
    assert _keyword_classify("Is Rahul a good fit?") is None
    assert _keyword_classify("Tell me about the engineering team") is None

def test_keyword_heuristics_sourcing_by_site():
    # A finding verb plus a sourcing site is a sourcing request.
    assert _keyword_classify("Find 15 backend engineers on LinkedIn and Naukri") == QueryIntent.EXTERNAL_SOURCING
    assert _keyword_classify("Look for data engineers in Bengaluru on Naukri") == QueryIntent.EXTERNAL_SOURCING
    # A site name alone, about someone already here, is not.
    assert _keyword_classify("Who has a LinkedIn profile?") != QueryIntent.EXTERNAL_SOURCING
    assert _keyword_classify("Find Divya's LinkedIn") != QueryIntent.EXTERNAL_SOURCING


def test_worked_at_something_before_names_the_something() -> None:
    """Simulation 2026-12-20: the Twin answered '"at startup before" isn't one of this role's requirements'."""
    from recruiter_ai.twin.search_room import criteria

    assert criteria.read("Which of them has worked at a startup before?").subject == "startup"
    assert criteria.read("Who has worked for a bank?").subject == "bank"
