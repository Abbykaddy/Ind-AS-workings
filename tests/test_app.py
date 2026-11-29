import os, sys
import pymupdf as fitz
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from streamlit.testing.v1 import AppTest
import redaction, mcp_server


def make_pdf():
    d = fitz.open(); p = d.new_page()
    p.insert_text((72, 100), "Lessor: Ramesh Kumar PAN ABCDE1234F", fontsize=12)
    p.insert_text((72, 130), "Account 123456789012 Email ramesh@example.com", fontsize=12)
    p.insert_text((72, 160), "Monthly rent 100000", fontsize=12)
    return d.tobytes()


def test_redaction_removes_text_and_sterilises():
    out, counts = redaction.redact_pdf(make_pdf(), ["Ramesh Kumar"], ["PAN", "Email", "Account number"])
    assert counts[0] >= 4
    doc = fitz.open(stream=out, filetype="pdf")
    assert doc[0].get_text().strip() == ""          # no text layer left at all
    assert doc[0].get_images()                       # page is an image
    for secret in (b"ABCDE1234F", b"Ramesh", b"ramesh@example.com"):
        assert secret not in out


def test_streamlit_app_runs_without_errors():
    at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "streamlit_app.py"), default_timeout=60).run()
    assert not at.exception, at.exception


def test_mcp_tools():
    r = mcp_server.lease_summary("2026-04-01", 36, 100000, 9, "2027-03-31", 5, True)
    assert abs(r["initial_lease_liability_and_rou"] - 3336163.07) < 1
    assert abs(mcp_server.deposit_fair_value(1000000, 5, 9)["fair_value"] - 649931.38) < 1


def _app():
    return AppTest.from_file(os.path.join(os.path.dirname(os.path.dirname(__file__)), "streamlit_app.py"), default_timeout=60).run()


def _click(at, key):
    next(b for b in at.button if b.key == key).click(); return at.run()


def test_drafting_without_a_model_gives_template_text():
    at = _app()
    at = _click(at, "lease_go")
    assert not at.exception
    t = next(x for x in at.text_area if x.key == "lease_txt")
    assert "Draft disclosure (standard template" in t.value and "Lease liability" in t.value


def test_download_failure_shows_manual_fallback_message(monkeypatch):
    import extractor
    def boom(*a, **k): raise extractor.ExtractError("blocked")
    monkeypatch.setattr(extractor, "download_bhav_any", boom)
    at = _app()
    at = _click(at, "fetch_bhav")
    assert not at.exception
    assert any("Upload the file manually" in e.value for e in at.error)
