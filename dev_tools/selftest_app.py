"""
RockTranslate — Runs the self-test of a built app or an installed wheel
Path: dev_tools/selftest_app.py

Starts the local OpenAI-compatible server (fake_llm_server.py), runs the
given command with the self-test arguments, prints the report and fails when
any check failed. Used by the CI before a release can ship:

    python dev_tools/selftest_app.py --ocr -- dist_desktop/RockTranslate/RockTranslate.exe --selftest
    python dev_tools/selftest_app.py -- python -m rocktranslate.selftest
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_llm_server import Handler  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    if "--" not in args:
        print(__doc__)
        return 2
    split = args.index("--")
    options, command = args[:split], args[split + 1:]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api_base = f"http://127.0.0.1:{server.server_address[1]}/v1"
    out = os.path.join(tempfile.mkdtemp(prefix="rt-selftest-"), "selftest.json")
    command = command + ["--out", out, "--api-base", api_base] + (["--ocr"] if "--ocr" in options else [])
    print("$", " ".join(command), flush=True)
    code = subprocess.run(command, timeout=1200).returncode
    server.shutdown()
    if not os.path.isfile(out):
        print(f"No report written (exit code {code}).")
        log = os.path.splitext(out)[0] + ".log"
        if os.path.isfile(log):
            print(open(log, encoding="utf-8", errors="replace").read()[-6000:])
        return 1
    report = json.load(open(out, encoding="utf-8"))
    for check in report["checks"]:
        mark = "PASS" if check["ok"] else "FAIL"
        print(f"{mark}  {check['check']} ({check['seconds']} s)")
        if not check["ok"]:
            print("      " + check["error"])
            print(check.get("traceback", ""))
    print(f"RockTranslate {report['version']} (frozen: {report['frozen']}, Python {report['python']}):",
          "all checks passed" if report["ok"] else "SELF-TEST FAILED")
    return 0 if report["ok"] and code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
