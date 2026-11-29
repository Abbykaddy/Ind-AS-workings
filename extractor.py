"""Web extractor: downloads the NSE/BSE bhav copy and reads RBI policy rates.

Honest scope
- The NSE URL pattern follows NSE's current UDiFF archive format. The BSE URL is a best guess and is tried second.
- Exchanges change URLs and sometimes block scripted downloads. Every function therefore returns a clear error
  and the app always keeps a manual upload / manual entry fallback.
- Nothing here is needed for the calculations; the engine only receives plain numbers.
- Network access is injectable (`fetch=`) so the logic is tested offline against a local mock server.
"""
import io, re, zipfile
from datetime import date, timedelta
from urllib.request import Request, urlopen

import engine

NSE_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{d}_F_0000.csv.zip"
BSE_URL = "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{d}_F_0000.CSV"  # unverified guess
RBI_URL = "https://www.rbi.org.in/"
SOURCES = {"NSE": NSE_URL, "BSE": BSE_URL}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) IndAS-Workings/1.0", "Accept": "*/*"}


class ExtractError(Exception):
    pass


def fetch(url, timeout=20):
    """Default network fetch. Returns bytes or raises ExtractError."""
    try:
        with urlopen(Request(url, headers=UA), timeout=timeout) as r:
            return r.read()
    except Exception as e:  # network, HTTP 403/404, DNS, timeout
        raise ExtractError(f"{url} -> {e}") from e


def _csv_text(blob):
    """Accept raw CSV bytes or a zip containing one CSV."""
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if not names:
                raise ExtractError("Zip contains no CSV file")
            blob = z.read(names[0])
    return blob.decode("utf-8-sig")


def download_bhav(on_date, source="NSE", fetcher=fetch, max_back=7, url_template=None):
    """Download the bhav copy for `on_date`, stepping back over weekends/holidays up to `max_back` days.
    Returns dict(date, url, prices, stepped_back_days, text). Raises ExtractError listing every URL tried."""
    tpl = url_template or SOURCES[source]
    tried = []
    for back in range(max_back + 1):
        d = on_date - timedelta(days=back)
        if d.weekday() >= 5:  # Sat/Sun: exchanges are closed
            continue
        url = tpl.format(d=d.strftime("%Y%m%d"))
        try:
            text = _csv_text(fetcher(url))
            prices = engine.parse_bhav(text)
            if not prices:
                raise ExtractError("file parsed but contained no EQ prices")
            return {"date": d, "url": url, "prices": prices, "stepped_back_days": back, "text": text}
        except (ExtractError, ValueError, zipfile.BadZipFile) as e:
            tried.append(f"{d}: {e}")
    raise ExtractError("No bhav copy found. Tried:\n" + "\n".join(tried[:8]) + "\nUse the manual upload instead.")


def download_bhav_any(on_date, fetcher=fetch, **kw):
    """NSE first, then BSE."""
    errs = []
    for src in ("NSE", "BSE"):
        try:
            r = download_bhav(on_date, src, fetcher, **kw)
            r["source"] = src
            return r
        except ExtractError as e:
            errs.append(f"{src}: {e}")
    raise ExtractError("\n\n".join(errs))


RATE_LABELS = {
    "repo": r"Policy\s+Repo\s+Rate",
    "reverse_repo": r"(?:Fixed\s+)?Reverse\s+Repo\s+Rate",
    "sdf": r"Standing\s+Deposit\s+Facility(?:\s+Rate)?",
    "msf": r"Marginal\s+Standing\s+Facility(?:\s+Rate)?",
    "bank_rate": r"Bank\s+Rate",
    "crr": r"CRR",
}


def parse_rbi_rates(text):
    """Pull policy rates out of the RBI home page text or HTML. Returns {key: percent}. Missing keys are omitted.
    Takes the first number (with optional %) that follows each label within 120 characters."""
    plain = re.sub(r"<[^>]+>", " ", text)
    plain = re.sub(r"&nbsp;|&#160;", " ", plain)
    plain = re.sub(r"\s+", " ", plain)
    out = {}
    for key, label in RATE_LABELS.items():
        m = re.search(label + r"[^0-9]{0,120}?(\d{1,2}(?:\.\d{1,2})?)\s*%?", plain, re.I)
        if m:
            v = float(m.group(1))
            if 0 < v < 25:
                out[key] = v
    if "repo" not in out:
        raise ExtractError("Policy repo rate not found on the page; enter it manually.")
    return out


def fetch_rbi_rates(fetcher=fetch, url=RBI_URL):
    rates = parse_rbi_rates(fetcher(url).decode("utf-8", "ignore"))
    rates["source"] = url
    rates["note"] = "Taken from the RBI home page. The page does not date the policy rates; confirm against the latest MPC press release."
    return rates
