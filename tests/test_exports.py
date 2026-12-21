import pandas as pd

from modules.exports import sanitize_cell, screening_report, to_csv_bytes


def test_formula_injection_neutralized():
    assert sanitize_cell("=HYPERLINK(\"http://evil\")") == "'=HYPERLINK(\"http://evil\")"
    assert sanitize_cell("@SUM(A1)").startswith("'")
    assert sanitize_cell("+91 98765 43210") == "+91 98765 43210"   # real phone numbers untouched
    assert sanitize_cell("Alice") == "Alice"
    assert sanitize_cell(12.5) == 12.5


def test_csv_is_sanitized_and_utf8():
    df = pd.DataFrame({"Name": ["=cmd()", "Zoë"], "Score": [1.0, 2.0]})
    text = to_csv_bytes(df).decode("utf-8-sig")
    assert "'=cmd()" in text and "Zoë" in text


def test_report_handles_legacy_rows():
    df = screening_report([{"id": 1, "name": "Old", "details": "garbage", "criteria_scores": None}])
    assert df.loc[0, "Rubric Version"] == "1.0" and df.loc[0, "Name"] == "Old"
