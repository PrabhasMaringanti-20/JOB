from jobpilot.nlp.skills import default_extractor


def test_exact_and_aliases():
    ex = default_extractor()
    found = ex.extract("Strong SQL and Power-BI dashboards; advanced Excel incl. VLOOKUP; Agile/Scrum; UAT.")
    for s in ["SQL", "Power BI", "Microsoft Excel", "VLOOKUP", "Agile", "UAT", "Data Visualisation"]:
        assert s in found


def test_case_sensitive_r_ignores_r_and_d():
    ex = default_extractor()
    assert "R" not in ex.extract("Our R&D team works on research.")
    assert "R" in ex.extract("Experience with Python or R is desirable.")


def test_fuzzy_catches_typos():
    ex = default_extractor()
    assert "Requirements Gathering" in ex.extract("good at requirments gathering with stakeholders")


def test_no_false_positive_on_java_in_javascript():
    ex = default_extractor()
    found = ex.extract("We use JavaScript and TypeScript.")
    assert "JavaScript" in found and "Java" not in found
