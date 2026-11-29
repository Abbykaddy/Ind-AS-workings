import io, sys, os, threading, zipfile
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import extractor

UDIFF = "TradDt,TckrSymb,SctySrs,ClsPric\n2026-11-27,RELIANCE,EQ,1250.5\n2026-11-27,TCS,EQ,3190\n2026-11-27,RELIANCE,BE,1\n"


def zipped(csv):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z: z.writestr("bhav.csv", csv)
    return b.getvalue()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        # only 20261127 (Friday) exists; everything else is 404, mimicking holidays
        if "20261127" in self.path:
            body = zipped(UDIFF); self.send_response(200)
        elif self.path == "/rbi":
            body = b"<td>Policy Repo Rate</td><td>:</td><td>5.50%</td><td>Fixed Reverse Repo Rate</td><td>3.35%</td><td>Standing Deposit Facility Rate</td><td>5.25%</td><td>Marginal Standing Facility Rate</td><td>5.75%</td><td>Bank Rate</td><td>5.75%</td><td>CRR</td><td>3.00%</td>"; self.send_response(200)
        else:
            body = b"nope"; self.send_response(404)
        self.end_headers(); self.wfile.write(body)


@pytest.fixture(scope="module")
def base():
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_steps_back_over_weekend_and_holiday(base):
    r = extractor.download_bhav(date(2026, 11, 29), url_template=base + "/b_{d}.zip")  # Sunday
    assert r["date"] == date(2026, 11, 27) and r["stepped_back_days"] == 2
    assert r["prices"] == {"RELIANCE": 1250.5, "TCS": 3190.0}  # BE series excluded


def test_missing_everywhere_gives_clear_error(base):
    with pytest.raises(extractor.ExtractError) as e:
        extractor.download_bhav(date(2026, 6, 10), url_template=base + "/x_{d}.zip")
    assert "manual upload" in str(e.value)


def test_plain_csv_and_bad_file():
    r = extractor.download_bhav(date(2026, 11, 27), fetcher=lambda u: b"SYMBOL,SERIES,CLOSE\nABC,EQ,10\n")
    assert r["prices"] == {"ABC": 10.0}
    with pytest.raises(extractor.ExtractError):
        extractor.download_bhav(date(2026, 11, 27), fetcher=lambda u: b"<html>blocked</html>", max_back=0)


def test_nse_then_bse_fallback():
    def f(u):
        if "bseindia" in u: return b"SYMBOL,SERIES,CLOSE\nABC,EQ,10\n"
        raise extractor.ExtractError("403")
    r = extractor.download_bhav_any(date(2026, 11, 27), fetcher=f, max_back=0)
    assert r["source"] == "BSE"


def test_rbi_rates(base):
    r = extractor.fetch_rbi_rates(lambda u: __import__("urllib.request").request.urlopen(base + "/rbi").read())
    assert (r["repo"], r["reverse_repo"], r["sdf"], r["msf"], r["bank_rate"], r["crr"]) == (5.5, 3.35, 5.25, 5.75, 5.75, 3.0)
    with pytest.raises(extractor.ExtractError):
        extractor.parse_rbi_rates("<p>nothing here</p>")
