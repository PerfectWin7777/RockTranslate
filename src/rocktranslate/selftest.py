"""
RockTranslate — Self-test of an installed or compiled application (no window)
Path: src/rocktranslate/selftest.py

Checks what a release must do before it ships, in the very build users get:

    RockTranslate.exe --selftest --out result.json --api-base http://127.0.0.1:PORT/v1 [--ocr [SIZE]]
    rocktranslate-gui --selftest ...          (pip install)

  1. litellm and the modules the app imports only on first use load;
  2. a real translation request goes through LLMClient to an OpenAI-compatible
     server (dev_tools/fake_llm_server.py in CI: no key, no network);
  3. with --ocr, the offline OCR runtime and the smallest model are
     downloaded exactly as the OCR panel does, then a page is read.

The result is written as JSON (the compiled app has no console) and the exit
code is 0 only when every check passed.

Author: RockTranslate Contributors
License: MIT License
"""

import argparse
import importlib
import json
import os
import sys
import time
import traceback
from typing import Any, Callable, Dict, List

# Modules the app imports inside functions, on first use: a frozen build that
# misses one only fails when the user reaches that feature.
LAZY_MODULES = (
    "litellm",
    "tiktoken",
    "tiktoken_ext.openai_public",
    "json_repair",
    "pypdf",
    "bs4",
    "lxml.html",
    "rocktranslate.core.llm_client",
    "rocktranslate.core.assist",
    "rocktranslate.core.ocr_llm",
    "rocktranslate.core.ocr_local",
    "rocktranslate.core.html_transformer",
    "rocktranslate.core.downloader",
)

SEGMENTS = [
    {"id": "g-0", "text": "The model translates scientific papers."},
    {"id": "g-1", "text": "Tables and equations keep their layout."},
]


def _check(results: List[Dict[str, Any]], name: str, fn: Callable[[], Any]) -> bool:
    started = time.monotonic()
    try:
        detail = fn()
        results.append({"check": name, "ok": True, "detail": detail,
                        "seconds": round(time.monotonic() - started, 2)})
        return True
    except BaseException as e:  # noqa: BLE001 - every failure is reported
        results.append({"check": name, "ok": False, "error": f"{type(e).__name__}: {e}",
                        "traceback": traceback.format_exc()[-4000:],
                        "seconds": round(time.monotonic() - started, 2)})
        return False


def _import_litellm() -> str:
    import litellm
    if not callable(getattr(litellm, "completion", None)):
        raise RuntimeError("litellm.completion is missing")
    return os.path.dirname(getattr(litellm, "__file__", "") or "")


def _lazy_proxy() -> str:
    from rocktranslate.core.llm_client import litellm
    if not litellm.available():
        raise RuntimeError(litellm.error())
    return "available"


def _lazy_modules() -> List[str]:
    failed = []
    for name in LAZY_MODULES:
        try:
            importlib.import_module(name)
        except BaseException as e:  # noqa: BLE001
            failed.append(f"{name}: {type(e).__name__}: {e}")
    if failed:
        raise RuntimeError("; ".join(failed))
    return list(LAZY_MODULES)


def _translation(api_base: str) -> List[Dict[str, str]]:
    from rocktranslate.core.llm_client import LLMClient
    client = LLMClient(model="openai/rocktranslate-selftest", api_key="selftest",
                       custom_base_url=api_base, target_lang="French", max_retries=1)
    out = client.translate_batch(SEGMENTS)
    got = {item["id"]: item["translated"] for item in out or []}
    for seg in SEGMENTS:
        if not got.get(seg["id"]):
            raise RuntimeError(f"segment {seg['id']} not translated (answer: {out!r})")
    return out


def _ocr(size: str) -> Dict[str, Any]:
    from rocktranslate.core import ocr_local
    downloaded = False
    if not ocr_local.model_installed(size) or ocr_local.runtime_missing():
        ocr_local.download(size, lambda done, total: None)
        downloaded = True
    if ocr_local.runtime_missing():
        raise RuntimeError("runtime missing after download: " + ", ".join(ocr_local.runtime_missing()))
    # A synthetic page: dark bars on white, enough for detection and recognition to run
    width, height = 640, 200
    pixels = bytearray([255]) * (width * height)
    for top in (40, 110):
        for y in range(top, top + 30):
            for x in range(60, 580):
                if (x // 12) % 3:
                    pixels[y * width + x] = 0
    lines = ocr_local.read_gray(bytes(pixels), width, height, size)
    return {"size": size, "downloaded": downloaded, "lines": len(lines)}


def run(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="RockTranslate --selftest")
    parser.add_argument("--out", required=True, help="JSON report path")
    parser.add_argument("--api-base", help="OpenAI-compatible server for the translation check")
    parser.add_argument("--ocr", nargs="?", const="tiny", metavar="SIZE",
                        help="offline OCR: download the model (tiny by default) and its runtime if needed, then read a page")
    args = parser.parse_args(argv)

    from loguru import logger
    try:
        logger.remove()
        logger.add(os.path.splitext(args.out)[0] + ".log", level="DEBUG", encoding="utf-8")
    except Exception:
        pass

    from rocktranslate import __version__
    results: List[Dict[str, Any]] = []
    _check(results, "import litellm", _import_litellm)
    _check(results, "litellm through the app", _lazy_proxy)
    _check(results, "modules loaded on first use", _lazy_modules)
    if args.api_base:
        _check(results, "translation request", lambda: _translation(args.api_base))
    if args.ocr:
        _check(results, f"offline OCR ({args.ocr} model)", lambda: _ocr(args.ocr))

    ok = all(r["ok"] for r in results)
    report = {"ok": ok, "version": __version__, "frozen": bool(getattr(sys, "frozen", False)),
              "python": sys.version.split()[0], "checks": results}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
