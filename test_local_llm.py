import json, os, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import local_llm as L

SEC = [("Ind AS 116 disclosure working: movements", [("Lease liability: opening", 1000000.0), ("Interest expense", 85000.5), ("Lease liability: closing", 900000.0)]),
       ("Ind AS 116 disclosure working: maturity", [("Within one year", 120000.0)])]


def test_guard_accepts_reworded_and_rejects_new_numbers():
    f = L.facts_text(SEC, "31 March 2027", "ABC Ltd")
    assert L.number_guard("As at 31 March 2027 the lease liability was 9,00,000.00 after interest of 85,000.50 (Ind AS 116, paragraph 46(a)).", f)[0]
    ok, bad = L.number_guard("The liability fell by 100,000.", f)
    assert not ok and bad == [100000.0]
    assert not L.number_guard("Interest was about 7%.", f)[0]


def test_ignores_standard_references():
    assert L.numbers_in("Ind AS 116 paragraphs 46(a) and 47") == []
    assert L.numbers_in("amount (1,234.50) and 5.5%") == [1234.5, 5.5]


def test_template_when_no_server():
    r = L.draft(SEC, "31 March 2027", "ABC Ltd", host="http://127.0.0.1:9")
    assert r["source"] == "template" and "1,000,000.00" in r["text"] and "not reachable" in r["note"] or "failed" in r["note"]


def test_model_draft_used_when_numbers_match():
    good = "The lease liability moved from 1,000,000.00 to 900,000.00 with interest of 85,000.50."
    r = L.draft(SEC, generate=lambda p: good)
    assert r["source"] == "model" and r["text"].startswith(good) and "not approved" in r["text"]


def test_hallucinated_number_falls_back_to_template():
    r = L.draft(SEC, generate=lambda p: "The liability reduced by 100,000.00 during the year.")
    assert r["source"] == "template" and r["unsupported"] == [100000.0]


def test_prompt_contains_only_given_figures_and_rules():
    seen = {}
    L.draft(SEC, "31 March 2027", generate=lambda p: seen.setdefault("p", p) or "x")
    assert "1,000,000.00" in seen["p"] and "do not calculate" in seen["p"]


def test_remote_host_refused_by_default():
    with pytest.raises(L.LLMError):
        L.ollama_generate("x", host="http://example.com:11434")
    r = L.draft(SEC, host="http://example.com:11434")
    assert r["source"] == "template" and "only localhost" in r["note"]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers["Content-Length"]); req = json.loads(self.rfile.read(n))
        assert req["stream"] is False and "FIGURES" in req["prompt"]
        body = json.dumps({"response": "Closing liability was 900,000.00."}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"models": [{"name": "llama3.2:latest"}]}).encode())


def test_against_mock_ollama_server():
    s = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    host = f"http://127.0.0.1:{s.server_port}"
    assert L.list_models(host) == ["llama3.2:latest"]
    r = L.draft(SEC, host=host)
    assert r["source"] == "model" and "900,000.00" in r["text"]
    s.shutdown()
