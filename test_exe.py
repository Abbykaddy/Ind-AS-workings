"""Guards for the EXE packaging. The flags below were validated by a real PyInstaller build on Linux
(binary started, passed --selftest and ran every tab with no exception)."""
import os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(__file__))
read = lambda n: open(os.path.join(ROOT, n), newline="").read()


def test_build_script_has_the_flags_that_fixed_real_build_failures():
    b = read("build_exe.bat")
    assert "\r\n" in b and "\n" not in b.replace("\r\n", "")        # Windows line endings
    for flag in ("--collect-all streamlit", "--copy-metadata streamlit", "--exclude-module pkg_resources", "--exclude-module setuptools",
                 '--add-data "streamlit_app.py;."', "dist\\IndAS_Workings.exe --selftest", "run_app.py"):
        assert flag in b, flag


def test_every_local_module_is_named_in_the_launcher_so_it_gets_bundled():
    launcher = read("run_app.py")
    mods = [f[:-3] for f in os.listdir(ROOT) if f.endswith(".py") and f not in ("main.py", "db.py", "run_app.py", "streamlit_app.py", "build_mcpb.py", "check_deployment.py")]
    # modules imported by streamlit_app.py must appear in run_app.py
    app = read("streamlit_app.py")
    needed = [m for m in mods if f" {m}" in app.split("\n\n")[0] or f", {m}" in app.split("\n\n")[0] or f"import {m}" in app]
    for m in needed:
        assert m in launcher, f"{m} is imported by the app but not named in run_app.py"


def test_selftest_runs():
    r = subprocess.run([sys.executable, os.path.join(ROOT, "run_app.py"), "--selftest"], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0 and "SELFTEST OK" in r.stdout, r.stderr
