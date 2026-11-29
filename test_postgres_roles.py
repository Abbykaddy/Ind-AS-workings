"""Postgres backend and role-based keys. Postgres tests run only when TEST_DATABASE_URL is set (CI sets it; locally optional)."""
import os, subprocess, sys, tempfile, textwrap
import pytest
ROOT = os.path.dirname(os.path.dirname(__file__))
PG = os.getenv("TEST_DATABASE_URL")


def run(code, **env):
    e = {**os.environ, "INDAS_DB": os.path.join(tempfile.mkdtemp(), "t.db"), **env}
    for k in ("INDAS_API_KEY", "INDAS_PREPARER_KEY", "INDAS_VIEWER_KEY", "INDAS_REQUIRE_KEY", "INDAS_SEED", "DATABASE_URL"):
        if k not in env: e.pop(k, None)
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, env=e, capture_output=True, text=True)


ROLES = """
    from fastapi.testclient import TestClient
    import main
    c = TestClient(main.app)
    H = lambda k: {'X-API-Key': k, 'X-User': 'tester'}
    lease = dict(name='L', start='2026-04-01', term=12, pay=1000, ibr=10)
    assert c.get('/leases').status_code == 401
    assert c.get('/leases', headers=H('v')).status_code == 200
    assert c.post('/leases', json=lease, headers=H('v')).status_code == 403
    r = c.post('/leases', json=lease, headers=H('p')); assert r.status_code == 200, r.text
    lid = r.json()['id']
    assert c.post('/leases/calculate', json=lease, headers=H('v')).status_code == 200
    assert c.delete(f'/leases/{lid}', headers=H('p')).status_code == 403
    assert c.get('/audit', headers=H('p')).status_code == 403
    assert c.delete(f'/leases/{lid}', headers=H('a')).status_code == 200
    log = c.get('/audit', headers=H('a')).json()
    assert [x['action'] for x in log][:2] == ['delete_lease', 'add_lease'], log
    assert log[0]['user'] == 'tester'
    print('ok')"""
KEYS = dict(INDAS_API_KEY="a", INDAS_PREPARER_KEY="p", INDAS_VIEWER_KEY="v")


def test_roles_sqlite():
    r = run(ROLES, **KEYS); assert "ok" in r.stdout, r.stderr


@pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set")
def test_roles_and_crud_on_postgres():
    import psycopg
    with psycopg.connect(PG) as c:
        c.execute("DROP TABLE IF EXISTS leases, deposits, holdings, prices, audit_log CASCADE")
    r = run(ROLES, DATABASE_URL=PG, **KEYS); assert "ok" in r.stdout, r.stderr


@pytest.mark.skipif(not PG, reason="TEST_DATABASE_URL not set")
def test_demo_seed_and_valuation_on_postgres():
    import psycopg
    with psycopg.connect(PG) as c:
        c.execute("DROP TABLE IF EXISTS leases, deposits, holdings, prices, audit_log CASCADE")
    r = run("""
        from fastapi.testclient import TestClient
        import main
        c = TestClient(main.app)
        assert len(c.get('/leases').json()) == 3
        main.db.seed_demo()                       # second call must not duplicate
        assert len(c.get('/leases').json()) == 3
        v = c.get('/valuation/2027-03-31').json(); assert v['total_market_value'] > 0
        # price upsert: same date and symbol twice must update, not fail
        csv = b'SYMBOL,SERIES,CLOSE\\nRELIANCE,EQ,2000\\n'
        for _ in range(2):
            assert c.post('/prices/bhav?price_date=2027-03-31', files={'file': ('b.csv', csv)}).status_code == 200
        v2 = c.get('/valuation/2027-03-31').json()
        assert v2['total_market_value'] != v['total_market_value']
        r = c.get('/leases/rollforward/2027-03-31').json(); assert r
        print('ok')""", DATABASE_URL=PG, INDAS_SEED="demo")
    assert "ok" in r.stdout, r.stderr
