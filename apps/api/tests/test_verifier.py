from recruiter_ai.intelligence.verifier import normalize_function

def test_normalize_function_cases():
    assert normalize_function("Backend Software Engineer") == "Software Engineering"
    assert normalize_function("Backend Engineer") == "Software Engineering"
    assert normalize_function("Software Engineer") == "Software Engineering"
    assert normalize_function("Full Stack Engineer") == "Software Engineering"
    assert normalize_function("Technical Product Manager") == "Product Management"
    assert normalize_function("Product Manager") == "Product Management"
    assert normalize_function("Engineering Manager") == "Engineering Management"
    assert normalize_function("Ambiguous Unrecognized Title") is None
    assert normalize_function("") is None
    assert normalize_function(None) is None
