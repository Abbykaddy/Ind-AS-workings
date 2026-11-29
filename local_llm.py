"""Offline drafting of disclosure wording with a local model (Ollama). Nothing leaves the computer.

Rules this module enforces
- The model never calculates. It receives figures that engine.py already produced and may only reword them.
- Number guard: every number in the draft must appear in the supplied figures (or be an Ind AS / paragraph reference).
  A draft that fails is discarded and the deterministic template text is used instead.
- If Ollama is not running, the template text is returned. The app works the same without any model.
- By default only localhost is accepted as the model address (privacy by design).
"""
import json, re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "llama3.2"


class LLMError(Exception):
    pass


def _num(s):
    return float(s.replace(",", ""))


NUM = re.compile(r"(?<![\w.])\(?-?\d[\d,]*(?:\.\d+)?\)?%?")
REF = re.compile(r"(?i)\bInd\s*AS\s*\d+[A-Z]?(?:\.\d+)?|\b(?:paragraphs?|paras?)\s*\d+(?:\([a-z]\))?(?:\s*(?:,|and|to|-)\s*\d+(?:\([a-z]\))?)*")


def numbers_in(text):
    """All numbers in `text` as floats, ignoring standard references such as 'Ind AS 116' and 'paragraph 46(a)'."""
    t = REF.sub(" ", text)
    t = re.sub(r"(?m)^\s*(?:\(?\d{1,2}[.)]|[-*\u2022])\s+", " ", t)  # list markers such as "1." or "(2)" are not figures
    out = []
    for m in NUM.finditer(t):
        raw = m.group(0).strip("()%")
        try: out.append(abs(_num(raw)))
        except ValueError: pass
    return out


def facts_text(sections, reporting_date=None, entity=None):
    lines = []
    if entity: lines.append(f"Entity: {entity}")
    if reporting_date: lines.append(f"Reporting date: {reporting_date}")
    for title, rows in sections:
        lines.append(f"{title}")
        for k, v in rows:
            lines.append(f"- {k.strip()}: {v:,.2f}" if isinstance(v, (int, float)) else f"- {k.strip()}: {v}")
    return "\n".join(lines)


def number_guard(draft, facts):
    """Returns (ok, unsupported). A draft number is supported when it equals a fact number (to 2 decimals) or its whole-number rounding."""
    have = set()
    for n in numbers_in(facts):
        have.update({round(n, 2), float(round(n))})
    bad = [n for n in numbers_in(draft) if round(n, 2) not in have]
    return (not bad), bad


def template_text(sections, reporting_date=None, entity=None):
    head = "Draft disclosure (standard template; no language model used)"
    if entity or reporting_date:
        head += " for " + ", ".join(x for x in (entity, f"the reporting date {reporting_date}" if reporting_date else None) if x)
    out = [head + "."]
    for title, rows in sections:
        items = "; ".join(f"{k.strip()} {v:,.2f}" if isinstance(v, (int, float)) else f"{k.strip()} {v}" for k, v in rows)
        out.append(f"{title.split(':')[0]}: {items}.")
    out.append("This draft must be reviewed and approved by a qualified accountant before use.")
    return "\n".join(out)


def _check_host(host, allow_remote):
    h = urlparse(host).hostname or ""
    if not allow_remote and h not in ("localhost", "127.0.0.1", "::1"):
        raise LLMError(f"Refusing to send figures to {h}: only localhost is allowed unless allow_remote=True")


def list_models(host=DEFAULT_HOST, timeout=3):
    try:
        with urlopen(Request(host.rstrip("/") + "/api/tags"), timeout=timeout) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except Exception as e:
        raise LLMError(f"Ollama not reachable at {host}: {e}") from e


def ollama_generate(prompt, model=DEFAULT_MODEL, host=DEFAULT_HOST, timeout=120, allow_remote=False):
    _check_host(host, allow_remote)
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0.2}}).encode()
    try:
        with urlopen(Request(host.rstrip("/") + "/api/generate", body, {"Content-Type": "application/json"}), timeout=timeout) as r:
            return json.load(r)["response"].strip()
    except Exception as e:
        raise LLMError(f"Model call failed: {e}") from e


PROMPT = """You are helping a chartered accountant draft a financial statement note under Indian Accounting Standards.
Write {style} using ONLY the figures listed below.
Rules: do not calculate, round, total or compare figures; do not introduce any number that is not listed; do not invent facts;
quote every figure exactly as listed, with all digits and the same commas and decimals (never write 'million', 'lakh' or abbreviations);
write plain sentences, no bullet points or numbered lists; formal tone; no headings; do not mention these rules.

FIGURES
{facts}
"""


def draft(sections, reporting_date=None, entity=None, style="one or two short paragraphs", model=DEFAULT_MODEL,
          host=DEFAULT_HOST, generate=ollama_generate, allow_remote=False):
    """Returns dict(text, source, model, note, unsupported). source is 'model' or 'template'."""
    facts = facts_text(sections, reporting_date, entity)
    fallback = template_text(sections, reporting_date, entity)
    try:
        text = generate(PROMPT.format(style=style, facts=facts), model=model, host=host, allow_remote=allow_remote) \
            if generate is ollama_generate else generate(PROMPT.format(style=style, facts=facts))
    except LLMError as e:
        return dict(text=fallback, source="template", model=None, note=f"Model unavailable, template used. {e}", unsupported=[])
    ok, bad = number_guard(text, facts)
    if not ok or not text.strip():
        return dict(text=fallback, source="template", model=model,
                    note="The model's draft contained numbers that are not in your figures (" + ", ".join(f"{n:,.2f}" for n in bad[:6]) + "), so it was discarded and the template used.", unsupported=bad)
    return dict(text=text + "\n\nDraft for review: not approved.", source="model", model=model, note="Every number in the draft matches your figures.", unsupported=[])
