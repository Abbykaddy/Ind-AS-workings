"""Launcher for the EXE (and for `python run_app.py`). Starts the bundled Streamlit app on a free port.

    IndAS_Workings.exe              start the app and open the browser
    IndAS_Workings.exe --no-browser start without opening the browser (used for testing)
    IndAS_Workings.exe --selftest   check that every module is bundled and the engine calculates, then exit (0 = good)
"""
import os, socket, sys, threading, time, webbrowser


def _bundle():
    """Never called. Naming the modules here makes PyInstaller include them (streamlit_app.py is only bundled as a data file)."""
    import engine, redaction, workbook, journals, validation, extractor, local_llm  # noqa: F401
    import pandas, openpyxl, docx, pymupdf, mcp_server  # noqa: F401


def here(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


def free_port(start=8501, tries=20):
    for p in range(start, start + tries):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise SystemExit("No free port between %d and %d. Close other copies of the app and try again." % (start, start + tries - 1))


def open_browser_when_ready(port, wait=90):
    """Headless mode skips Streamlit's first-run e-mail prompt (which would freeze the console window); we open the browser ourselves."""
    def go():
        end = time.time() + wait
        while time.time() < end:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    webbrowser.open(f"http://localhost:{port}"); return
            time.sleep(0.5)
    threading.Thread(target=go, daemon=True).start()


def selftest():
    sys.path.insert(0, here("."))
    import datetime, io
    import engine, redaction, workbook, journals, validation, extractor, local_llm, pandas, openpyxl, docx, pymupdf  # noqa: F401
    r = engine.lease_engine(dict(name="t", start=datetime.date(2026, 4, 1), term=12, pay=1000.0, esc=0.0, ibr=10.0, timing="r"))
    assert abs(r["rows"][0]["op"] - 11400.49) < 0.01, r["rows"][0]["op"]
    assert os.path.exists(here("streamlit_app.py")), "streamlit_app.py is not bundled"
    print("SELFTEST OK: modules bundled, lease engine calculates, app script present")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest(); sys.exit(0)
    from streamlit.web import cli as stcli
    port = free_port()
    print(f"Starting Ind AS Workings at http://localhost:{port}  (close this window to stop the app)")
    if "--no-browser" not in sys.argv:
        open_browser_when_ready(port)
    sys.argv = ["streamlit", "run", here("streamlit_app.py"), "--global.developmentMode=false", f"--server.port={port}",
                "--server.headless=true", "--browser.gatherUsageStats=false"]
    sys.exit(stcli.main())
