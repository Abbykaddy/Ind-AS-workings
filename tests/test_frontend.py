"""The built-in web page is served by the API itself (same address, so no CORS set-up)."""
import os, re, subprocess, sys, textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "static", "index.html")


def _run(code, **env):
    e = {**os.environ, **{k: v for k, v in env.items()}, "PYTHONPATH": ROOT}
    for k in ("INDAS_API_KEY", "INDAS_PREPARER_KEY", "INDAS_VIEWER_KEY", "INDAS_REQUIRE_KEY", "INDAS_SEED", "DATABASE_URL"):
        if k not in env: e.pop(k, None)
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, env=e, capture_output=True, text=True)


def test_page_is_served_and_root_redirects(tmp_path):
    r = _run("""
        from fastapi.testclient import TestClient
        import main
        c = TestClient(main.app)
        a = c.get("/app/")
        assert a.status_code == 200 and "Ind AS Workings" in a.text, a.status_code
        r = c.get("/", follow_redirects=False)
        assert r.status_code in (302, 307) and r.headers["location"].endswith("/app/"), r.headers
        assert c.get("/health").json() == {"status": "ok"}
        print("ok")
    """, INDAS_DB=str(tmp_path / "t.db"), INDAS_API_KEY="k")
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr[-800:]


def test_page_does_not_expose_data_without_key(tmp_path):
    r = _run("""
        from fastapi.testclient import TestClient
        import main
        c = TestClient(main.app)
        assert c.get("/leases").status_code == 401
        assert c.get("/app/").status_code == 200   # the page itself holds no data
        print("ok")
    """, INDAS_DB=str(tmp_path / "t.db"), INDAS_API_KEY="k")
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr[-800:]


def test_page_is_self_contained_and_safe():
    s = open(PAGE, encoding="utf-8").read()
    assert not re.search(r"""(src|href)\s*=\s*["']https?://""", s), "page must not load anything from other hosts"
    assert "innerHTML" not in s and "eval(" not in s and "document.write" not in s, "dynamic text must never be parsed as HTML"
    assert "...NAV.map" in s            # regression: an array passed to replaceChildren is shown as text, not links
    assert "market_rate_pct" in s       # field name the deposit endpoint expects
    assert "X-API-Key" in s


def test_dockerfile_ships_the_page():
    assert "COPY static ./static" in open(os.path.join(ROOT, "Dockerfile")).read()


def test_page_has_financial_instruments_screen():
    html = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "index.html"), encoding="utf-8").read()
    for needle in ('"Financial instruments"', "/instruments/borrowing", "/instruments/ccps", "/instruments/loan-given"):
        assert needle in html
