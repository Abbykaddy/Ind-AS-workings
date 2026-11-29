"""Checks a running Ind AS API (local or deployed). Usage: python check_deployment.py <base-url> [api-key]
Example: python check_deployment.py https://ind-as-api.onrender.com YOUR_KEY
The first call to a sleeping Render free service can take about a minute."""
import json, sys, urllib.error, urllib.request

base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else sys.exit(__doc__)
key = sys.argv[2] if len(sys.argv) > 2 else ""


def get(path, key_value=None, timeout=120):
    req = urllib.request.Request(base + path, headers={"X-API-Key": key_value} if key_value else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, None


fails = []
def check(label, ok, extra=""):
    print(("PASS  " if ok else "FAIL  ") + label + (f"  {extra}" if extra else ""))
    if not ok: fails.append(label)


s, d = get("/health"); check("health endpoint answers", s == 200 and d == {"status": "ok"}, f"(HTTP {s})")
s, _ = get("/leases"); check("data endpoints refuse a missing key", s in (401, 403) or not key, f"(HTTP {s})" + ("" if key else "  [no key given: if this is a public site it should say 401]"))
if key:
    s, _ = get("/leases", "wrong-key"); check("a wrong key is refused", s == 401, f"(HTTP {s})")
    s, d = get("/leases/rollforward/2027-03-31", key)
    ok = s == 200 and d and d["rows"] and all(abs(r["check"]) < 0.01 for r in d["rows"])
    check("lease roll-forward balances (check column is 0)", ok, f"(HTTP {s}, {len(d['rows']) if d else 0} leases)")
    s, d = get("/valuation/2027-03-31", key); check("valuation answers", s == 200 and d is not None and "total_market_value" in d, f"(HTTP {s})")
print("\nAll checks passed." if not fails else f"\n{len(fails)} check(s) failed: " + "; ".join(fails))
sys.exit(1 if fails else 0)
