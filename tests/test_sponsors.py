from jobpilot.sponsors import SponsorRegister

CSV = '''"Organisation Name","Town/City","County","Type & Rating","Route"
"ACME DATA SOLUTIONS LIMITED","London","","Worker (A rating)","Skilled Worker"
"Blockchain.com Ltd","London","","Worker (A rating)","Skilled Worker"
"Temp Only Ltd","Leeds","","Temporary Worker (A rating)","Creative Worker"
"Sage (UK) Limited","Newcastle","","Worker (A rating)","Skilled Worker"
'''


def test_match_exact_and_fuzzy(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text(CSV)
    reg = SponsorRegister.from_csv(p)
    assert reg.match("Acme Data Solutions Ltd") == "ACME DATA SOLUTIONS LIMITED"
    assert reg.match("ACME Data Solution") == "ACME DATA SOLUTIONS LIMITED"  # fuzzy
    assert reg.match("Blockchain.com") == "Blockchain.com Ltd"
    assert reg.match("Sage") == "Sage (UK) Limited"
    assert reg.match("Totally Unknown Company") is None
    assert reg.match("") is None
