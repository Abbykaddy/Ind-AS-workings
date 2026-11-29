"""Deployment behaviour: key required, CORS, demo seed. Each case runs in a fresh Python process because main.py reads its settings at import."""
import os, subprocess, sys, tempfile, textwrap
ROOT = os.path.dirname(os.path.dirname(__file__))


def run(code, **env):
    e = {**os.environ, "INDAS_DB": os.path.join(tempfile.mkdtemp(), "t.db"), **env}
    for k in ("INDAS_API_KEY", "INDAS_REQUIRE_KEY", "INDAS_CORS_ORIGINS", "INDAS_SEED"):
        if k not in env: e.pop(k, None)
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, env=e, capture_output=True, text=True)


def test_refuses_to_start_without_key_when_required():
    r = run("import main", INDAS_REQUIRE_KEY="1")
    assert r.returncode != 0 and "Refusing to start without a key" in r.stderr


def test_key_is_enforced_and_health_is_open():
    r = run("""
        from fastapi.testclient import TestClient
        import main
        c = TestClient(main.app)
        assert c.get('/health').status_code == 200
        assert c.get('/leases').status_code == 401
        assert c.get('/leases', headers={'X-API-Key': 'wrong'}).status_code == 401
        assert c.get('/leases', headers={'X-API-Key': 's3cret'}).status_code == 200
        print('ok')""", INDAS_REQUIRE_KEY="1", INDAS_API_KEY="s3cret")
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr


def test_cors_only_for_listed_origins():
    r = run("""
        from fastapi.testclient import TestClient
        import main
        c = TestClient(main.app)
        good = c.get('/health', headers={'Origin': 'https://my.lovable.app'})
        bad = c.get('/health', headers={'Origin': 'https://evil.example'})
        assert good.headers.get('access-control-allow-origin') == 'https://my.lovable.app'
        assert 'access-control-allow-origin' not in bad.headers
        print('ok')""", INDAS_CORS_ORIGINS="https://my.lovable.app")
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr


def test_demo_seed_gives_a_working_rollforward_and_valuation_once():
    r = run("""
        from fastapi.testclient import TestClient
        import main, db
        c = TestClient(main.app)
        rf = c.get('/leases/rollforward/2027-03-31').json()['rows']
        assert len(rf) == 3 and all(abs(x['check']) < 1e-6 for x in rf)
        v = c.get('/valuation/2027-03-31').json()
        assert not v['missing_prices'] and v['total_market_value'] > 0
        db.seed_demo()                                   # a second start must not duplicate
        assert len(c.get('/leases').json()) == 3
        print('ok')""", INDAS_SEED="demo")
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr
