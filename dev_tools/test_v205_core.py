"""
RockTranslate v2.0.5 — headless regression suite (no GUI, no LLM cost).

Run:  python -m pytest dev_tools/test_v205_core.py -q

Covers the P0/P1 fixes: local server hardening, LLM output never parsed as
HTML, symbol-glyph fixes scoped to symbol fonts, page ranges, LLM client
retry/backoff/validation, translation run cancellation (Stop -> Start race),
per-page print sizes. The LLM is always stubbed.
"""
import http.client
import json
import os
import re
import sys
import tempfile
import threading
import time
import types

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

# Isolate the user config: tests must never touch the real settings/cache
# (another suite may already have isolated HOME: it records the real one)
_REAL_HOME = os.environ.get("RT_REAL_HOME") or os.path.expanduser("~")
_REAL_LOCALAPPDATA = os.environ.get("RT_REAL_LOCALAPPDATA", os.environ.get("LOCALAPPDATA", ""))
_TMP_HOME = tempfile.mkdtemp(prefix="rt_test_home_")
os.environ["HOME"] = _TMP_HOME
os.environ["LOCALAPPDATA"] = _TMP_HOME
# Unit tests use the estimate-based layout path (no browser round-trip)
os.environ["ROCKTRANSLATE_NO_GEOMETRY"] = "1"

# pdf2htmlEX sample output (from the pdf2htmlEX test suite, GPL v3)
FIXTURE_HTML = os.path.join(ROOT, "dev_tools", "fixtures", "geneve_1564", "geneve_1564.html")


# ─────────────────────────────────────────────────────────────────────────────
# 1. Local server hardening (S1)
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def server():
    from rocktranslate.core import local_server as ls
    port = ls.find_free_port()
    ready = threading.Event()
    assets = tempfile.mkdtemp(prefix="rt_assets_")
    with open(os.path.join(assets, "index.html"), "w") as f:
        f.write("<html>ui</html>")
    threading.Thread(target=ls.start_local_server, args=(port, assets, ready), daemon=True).start()
    assert ready.wait(5)
    return ls, port


def _get(port, path, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path, headers={"Host": host or f"127.0.0.1:{port}"})
    resp = conn.getresponse()
    body = resp.read()
    return resp.status, body, dict(resp.getheaders())


def test_server_requires_token_and_allowlist(server):
    ls, port = server
    secret_dir = tempfile.mkdtemp(prefix="rt_secret_")
    secret = os.path.join(secret_dir, "id_rsa")
    with open(secret, "w") as f:
        f.write("PRIVATE")
    allowed = os.path.join(tempfile.mkdtemp(prefix="rt_doc_"), "paper.pdf")
    with open(allowed, "wb") as f:
        f.write(b"%PDF-1.4 test")
    ls.allow_file(allowed)

    from urllib.parse import quote
    # no token
    assert _get(port, f"/local-file?path={quote(allowed)}")[0] == 403
    # bad token
    assert _get(port, f"/local-file?t=nope&path={quote(allowed)}")[0] == 403
    # good token, file outside allowlist
    assert _get(port, f"/local-file?t={ls.SESSION_TOKEN}&path={quote(secret)}")[0] == 403
    # good token, allowed file
    status, body, headers = _get(port, f"/local-file?t={ls.SESSION_TOKEN}&path={quote(allowed)}")
    assert status == 200 and body.startswith(b"%PDF")
    assert headers.get("Access-Control-Allow-Origin") is None


def test_server_rejects_foreign_host(server):
    _, port = server
    assert _get(port, "/index.html", host="evil.example:80")[0] == 403
    assert _get(port, "/index.html")[0] == 200


def test_allowlist_directory_and_traversal():
    from rocktranslate.core import local_server as ls
    root = tempfile.mkdtemp(prefix="rt_cache_")
    ls.allow_directory(root)
    inside = os.path.join(root, "a", "workspace.html")
    assert ls.is_path_allowed(inside)
    assert not ls.is_path_allowed(os.path.join(root, "..", "elsewhere.txt"))
    assert not ls.is_path_allowed(root + "_sibling/file.html")


# ─────────────────────────────────────────────────────────────────────────────
# 2. Extraction helpers
# ─────────────────────────────────────────────────────────────────────────────

def test_symbol_fix_is_scoped_to_symbol_fonts():
    from bs4 import BeautifulSoup
    from rocktranslate.core.html_transformer import detect_symbol_font_classes
    html = (
        '<div class="t ff1">The saga of Þór and ¼ of a cake is real Icelandic text here</div>'
        '<div class="t ff2">ð1Þ</div><div class="t ff2">x ¼ y þ 1</div>'
    )
    soup = BeautifulSoup(html, "lxml")
    assert detect_symbol_font_classes(soup) == {"ff2"}


def test_page_range_parsing_is_clamped():
    from rocktranslate.core.pipeline import parse_page_range
    assert parse_page_range("1-50", 30) == list(range(30))
    assert parse_page_range("3, 1-2, 99", 10) == [0, 1, 2]
    assert parse_page_range("", 10) is None
    assert parse_page_range("abc", 10) == []


def test_instrumented_fixture_has_single_font_per_segment(tmp_path):
    from rocktranslate.core.html_transformer import instrument_html
    out = tmp_path / "ws.html"
    texts, pages = instrument_html(FIXTURE_HTML, str(out))
    assert texts and pages
    html = out.read_text(encoding="utf-8")
    for classes in re.findall(r'<span class="(trans-span[^"]*)"', html):
        tokens = classes.split()
        assert sum(t.startswith("ff") for t in tokens) <= 1, classes
        assert sum(t.startswith("fs") for t in tokens) <= 1, classes


def test_page_size_css_uses_each_page_size():
    from rocktranslate.core.renderer import build_page_size_css
    html = (
        "@media print{.w0{width:816.000000pt;}.h0{height:1056.000000pt;}"
        ".w1{width:1056.000000pt;}.h1{height:816.000000pt;}}"
        '<div id="pf1" class="pf w0 h0"></div><div id="pf2" class="pf w1 h1"></div>'
    )
    css = build_page_size_css(html)
    assert "@page rt-w0-h0 { size: 612.000pt 792.500pt" in css
    assert "@page rt-w1-h1 { size: 792.000pt 612.500pt" in css


# ─────────────────────────────────────────────────────────────────────────────
# 3. LLM client (stubbed litellm)
# `lc.litellm` is a lazy proxy; patch the real module it loads (`_load()`).
# pytest >= 9.2 restores attributes from the target's own __dict__, which is
# empty on the proxy, so patching the proxy deletes litellm.completion at
# teardown and breaks every later test.
# ─────────────────────────────────────────────────────────────────────────────

def _fake_response(payload):
    msg = types.SimpleNamespace(content=json.dumps(payload))
    usage = types.SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=usage)


@pytest.fixture
def client(monkeypatch):
    from rocktranslate.core import llm_client as lc
    monkeypatch.setattr(lc, "RETRY_DELAYS", [0.01, 0.01, 0.01])
    return lc.LLMClient(model="deepseek/deepseek-flash", api_key="sk-test", max_retries=4)


SEGS = [{"id": "g-1", "text": "Hello"}, {"id": "g-2", "text": "World"}]


def test_rate_limit_is_retried_with_backoff(monkeypatch, client):
    from rocktranslate.core import llm_client as lc
    calls = []

    def fake_completion(**kw):
        calls.append(time.monotonic())
        if len(calls) < 3:
            raise RuntimeError("RateLimitError: 429 Too Many Requests")
        return _fake_response([{"id": "g-1", "translated": "Bonjour"}, {"id": "g-2", "translated": "Monde"}])

    monkeypatch.setattr(lc.litellm._load(), "completion", fake_completion)
    out = client.translate_batch(SEGS)
    assert out == [{"id": "g-1", "translated": "Bonjour"}, {"id": "g-2", "translated": "Monde"}]
    assert len(calls) == 3
    assert client.usage["requests"] == 1


def test_fatal_auth_error_stops_immediately(monkeypatch, client):
    from rocktranslate.core import llm_client as lc
    calls = []

    def fake_completion(**kw):
        calls.append(1)
        raise RuntimeError("AuthenticationError: invalid api key")

    monkeypatch.setattr(lc.litellm._load(), "completion", fake_completion)
    assert client.translate_batch(SEGS) is None
    assert len(calls) == 1


def test_omitted_and_hallucinated_ids(monkeypatch, client):
    from rocktranslate.core import llm_client as lc
    calls = []

    def fake_completion(**kw):
        calls.append(kw["messages"][1]["content"])
        if len(calls) == 1:   # forgets g-2, invents g-99
            return _fake_response([{"id": "g-1", "translated": "Bonjour"}, {"id": "g-99", "translated": "X"}])
        return _fake_response([{"id": "g-2", "translated": "Monde"}])

    monkeypatch.setattr(lc.litellm._load(), "completion", fake_completion)
    out = client.translate_batch(SEGS)
    assert out == [{"id": "g-1", "translated": "Bonjour"}, {"id": "g-2", "translated": "Monde"}]
    assert len(calls) == 2 and '"g-2"' in calls[1] and '"g-1"' not in calls[1]


def test_deepseek_thinking_disabled_and_fallback(monkeypatch, client):
    from rocktranslate.core import llm_client as lc
    seen = []

    def fake_completion(**kw):
        seen.append(dict(kw))
        if "extra_body" in kw:
            raise RuntimeError("BadRequest: unknown field thinking")
        return _fake_response([{"id": "g-1", "translated": "a"}, {"id": "g-2", "translated": "b"}])

    lc.LLMClient._thinking_flag_rejected.discard("deepseek/deepseek-flash")
    monkeypatch.setattr(lc.litellm._load(), "completion", fake_completion)
    assert client.translate_batch(SEGS)
    assert seen[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "extra_body" not in seen[1]
    lc.LLMClient._thinking_flag_rejected.discard("deepseek/deepseek-flash")


# ─────────────────────────────────────────────────────────────────────────────
# 4. Translation runs: Stop -> Start race (T1/T2) and persistence (T3)
# ─────────────────────────────────────────────────────────────────────────────

class FakeWindow:
    def __init__(self):
        self.events = []
        self.lock = threading.Lock()

    def evaluate_js(self, js):
        m = re.search(r"CustomEvent\('([^']+)'", js)
        with self.lock:
            self.events.append((m.group(1) if m else "?", js))

    def count(self, name):
        with self.lock:
            return sum(1 for n, _ in self.events if n == name)


class SlowClient:
    """Stub LLMClient: each batch takes `delay` seconds, cancellable."""
    def __init__(self, delay, tag):
        self.delay, self.tag = delay, tag
        self.model, self.target_lang = "stub/model", "French"
        self.usage = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}
        self.calls = 0

    def translate_batch(self, segments, context=None, check_cancelled=None):
        self.calls += 1
        end = time.monotonic() + self.delay
        while time.monotonic() < end:
            if check_cancelled and check_cancelled():
                return None
            time.sleep(0.01)
        return [{"id": s["id"], "translated": f"{self.tag}:{s['text']}"} for s in segments]


def _prepared_api(tmp_path, n_pages=3, per_page=4):
    from rocktranslate.core.api.translation_api import TranslationApiMixin
    api = TranslationApiMixin()
    api._window = FakeWindow()
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    api._active_pdf_path = str(pdf)
    api._document_hash = "test-" + tmp_path.name
    api._is_prepared = True
    api._active_html_path = str(tmp_path / "ws.html")
    texts, pages = {}, {}
    i = 0
    for p in range(n_pages):
        for _ in range(per_page):
            texts[f"g-{i}"] = f"Sentence number {i} with real words"
            pages[f"g-{i}"] = p
            i += 1
    api._original_texts, api._tid_to_page = texts, pages
    api._metadata_total_pages = n_pages
    return api


def test_stop_then_start_never_resurrects_old_run(tmp_path, monkeypatch):
    from rocktranslate.core import config_manager
    config_manager.config_db.set("TranslationConfig", "parallel_requests", 1)
    config_manager.config_db.set("TranslationConfig", "max_segments_per_batch", 2)
    api = _prepared_api(tmp_path)

    first, second = SlowClient(0.5, "OLD"), SlowClient(0.05, "NEW")
    clients = iter([first, second])
    monkeypatch.setattr(api, "_resolve_llm_client", lambda: next(clients))

    api.start_range_translation(None)
    time.sleep(0.2)
    api.stop_translation(quiet=True)
    api.start_range_translation(None)   # immediately after Stop
    api._trans_thread.join(10)

    flat = {k: v for page in api._translated_pages.values() for k, v in page.items()}
    assert len(flat) == 12
    assert all(v.startswith("NEW:") for v in flat.values()), flat
    assert first.calls == 1                       # the old run never continued
    assert api._window.count("trigger-translation-finished") == 2
    assert api._thread_lock.acquire(blocking=False)  # lock released
    api._thread_lock.release()


def test_start_while_running_is_refused(tmp_path, monkeypatch):
    api = _prepared_api(tmp_path)
    monkeypatch.setattr(api, "_resolve_llm_client", lambda: SlowClient(0.3, "A"))
    api.start_range_translation(None)
    api.start_range_translation(None)   # refused with a toast, no second thread
    api._trans_thread.join(10)
    assert any("status_trans_is_running" in js for _, js in api._window.events)


def test_translations_are_persisted_and_restored(tmp_path, monkeypatch):
    api = _prepared_api(tmp_path)
    monkeypatch.setattr(api, "_resolve_llm_client", lambda: SlowClient(0.0, "P"))
    api.start_range_translation("2")
    api._trans_thread.join(10)
    assert set(api._translated_pages) == {1}

    api2 = _prepared_api(tmp_path)
    restored = api2._load_persisted_translations("stub/model", "French")
    assert restored == 4
    # A changed source text invalidates its cached translation
    api3 = _prepared_api(tmp_path)
    api3._original_texts["g-4"] = "Different source"
    assert api3._load_persisted_translations("stub/model", "French") == 3


# ─────────────────────────────────────────────────────────────────────────────
# 5. LLM output can never execute script in the workspace (S2) — real browser
# ─────────────────────────────────────────────────────────────────────────────

def test_applytranslation_is_xss_safe(tmp_path):
    """Loads the instrumented workspace in a real headless Chromium."""
    import subprocess
    from rocktranslate.core.html_transformer import instrument_html
    from rocktranslate.core.downloader import find_downloaded_headless_shell
    from rocktranslate.core.renderer import find_system_chromium_browser

    import glob
    real_shells = sorted(
        glob.glob(os.path.join(_REAL_HOME, ".config", "rocktranslate", "runtime", "chromium_headless", "*", "*", "chrome-headless-shell*"))
        + (glob.glob(os.path.join(_REAL_LOCALAPPDATA, "RockTranslate", "runtime", "chromium_headless", "*", "*", "chrome-headless-shell.exe"))
           if _REAL_LOCALAPPDATA else [])
    )
    browser = (os.environ.get("ROCKTRANSLATE_BROWSER") or find_downloaded_headless_shell()
               or (real_shells[0] if real_shells else None) or find_system_chromium_browser())
    if not browser:
        pytest.skip("no Chromium available")

    out = tmp_path / "ws.html"
    texts, _ = instrument_html(FIXTURE_HTML, str(out))
    seg = next(iter(texts))
    payload = '<img src=x onerror="window.__pwned=1"><color_ff0000>rouge</color_ff0000> & fin'
    probe = f"""<script>
    window.addEventListener('load', function () {{
        window.applyTranslation({json.dumps(seg)}, {json.dumps(payload)});
        setTimeout(function () {{
            var span = document.querySelector('[data-trans-id="{seg}"]');
            var colored = span.querySelector('span');
            var r = document.createElement('pre');
            r.id = 'rt-result';
            r.textContent = JSON.stringify({{
                pwned: window.__pwned === 1,
                text: span.textContent,
                color: colored ? getComputedStyle(colored).color : null,
                imgs: span.querySelectorAll('img').length
            }});
            document.body.appendChild(r);
        }}, 300);
    }});
    </script></body>"""
    html = out.read_text(encoding="utf-8")
    idx = html.rfind("</body>")
    test_page = tmp_path / "probe.html"
    test_page.write_text(html[:idx] + probe + html[idx + 7:], encoding="utf-8")

    cmd = [browser, "--headless", "--disable-gpu", "--virtual-time-budget=3000",
           f"--user-data-dir={tmp_path / 'profile'}", "--dump-dom", test_page.as_uri()]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        cmd.insert(1, "--no-sandbox")
    dom = subprocess.run(cmd, capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
    m = re.search(r'<pre id="rt-result">(.*?)</pre>', dom, re.S)
    assert m, "probe did not run"
    import html as html_lib
    result = json.loads(html_lib.unescape(m.group(1)))
    assert result["pwned"] is False
    assert result["imgs"] == 0
    assert "<img" in result["text"] and "rouge" in result["text"]
    assert result["color"] == "rgb(255, 0, 0)"


# ─────────────────────────────────────────────────────────────────────────────
# 6. Protected PDFs: password prompt flow (1.2)
# ─────────────────────────────────────────────────────────────────────────────

def _encrypted_pdf(path, user_password):
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    w.encrypt(user_password=user_password, owner_password="owner", algorithm="AES-128")
    w.write(str(path))


def test_password_protected_pdf_asks_then_opens(tmp_path):
    pytest.importorskip("cryptography")
    from rocktranslate.core.api.translation_api import TranslationApiMixin
    from rocktranslate.core.pdf_metadata import get_pdf_metadata

    pdf = tmp_path / "locked.pdf"
    _encrypted_pdf(pdf, "lecture")
    assert get_pdf_metadata(str(pdf))["needs_password"] is True
    assert get_pdf_metadata(str(pdf), password="lecture")["needs_password"] is False

    nocopy = tmp_path / "nocopy.pdf"
    _encrypted_pdf(nocopy, "")
    meta = get_pdf_metadata(str(nocopy))
    assert meta["encrypted"] is True and meta["needs_password"] is False

    api = TranslationApiMixin()
    api._window = FakeWindow()
    api._run_extraction(str(pdf))
    assert api._window.count("request-pdf-password") == 1
    assert api._window.count("document-ready") == 0

    # wrong password -> asked again with the retry flag
    api._pdf_passwords[os.path.abspath(str(pdf))] = "nope"
    api._run_extraction(str(pdf))
    assert any("retry: true" in js for n, js in api._window.events if n == "request-pdf-password")

    api._pdf_passwords[os.path.abspath(str(pdf))] = "lecture"
    api._run_extraction(str(pdf))
    assert api._window.count("document-ready") == 1


# ─────────────────────────────────────────────────────────────────────────────
# 7. Settings window backend & usage statistics
# ─────────────────────────────────────────────────────────────────────────────

def test_preferences_are_validated_and_clamped():
    from rocktranslate.core.api.preferences_api import PreferencesApiMixin
    api = PreferencesApiMixin()
    assert api.set_preference("parallel_requests", 99)["value"] == 16
    assert api.set_preference("temperature", "0.25")["value"] == 0.25
    assert api.set_preference("disable_reasoning", "false")["value"] is False
    assert api.set_preference("ui_theme", "neon")["status"] == "error"
    assert api.set_preference("unknown_key", 1)["status"] == "error"
    assert api.set_preference("browser_path_override", "/does/not/exist")["status"] == "error"
    prefs = api.get_preferences()
    assert prefs["parallel_requests"] == 16 and "French" in prefs["supported_languages"]
    api.reset_preferences()
    assert api.get_preferences()["parallel_requests"] == 4


def test_run_usage_is_recorded_and_streamed(tmp_path, monkeypatch):
    from rocktranslate.core.api.preferences_api import PreferencesApiMixin
    PreferencesApiMixin().reset_usage_stats()
    api = _prepared_api(tmp_path)

    class BilledClient(SlowClient):
        def translate_batch(self, segments, context=None, check_cancelled=None):
            out = super().translate_batch(segments, context, check_cancelled)
            self.usage["requests"] += 1
            self.usage["prompt_tokens"] += 100
            self.usage["completion_tokens"] += 50
            self.usage["cost_usd"] += 0.001
            return out

    monkeypatch.setattr(api, "_resolve_llm_client", lambda: BilledClient(0.0, "U"))
    api.start_range_translation(None)
    api._trans_thread.join(10)

    assert api._window.count("update-usage") >= 1
    assert api._window.count("translation-summary") == 1
    stats = PreferencesApiMixin().get_usage_stats()
    assert stats["totals"]["runs"] == 1
    assert stats["totals"]["segments"] == 12
    assert stats["totals"]["prompt_tokens"] > 0
    assert stats["last_run"]["model"] == "stub/model"


# ─────────────────────────────────────────────────────────────────────────────
# 8. Paragraph reconstruction (DeepL-style reflow)
# ─────────────────────────────────────────────────────────────────────────────

def _line(gid, x, y, em=13.0, fs="fs2", sy=0.325):
    return {"spans": [(gid, None)], "x": x, "y": y, "fs": fs, "m": "m0", "sy": sy, "em": em}


def test_paragraph_grouping_two_columns_row_order():
    from rocktranslate.core.html_transformer import group_lines_into_paragraphs, join_paragraph_lines
    texts, lines = {}, []
    # Two columns emitted row by row (left, right, left, right...)
    for i in range(6):
        texts[f"L{i}"] = f"left column sentence number {i} with enough words to be prose"
        texts[f"R{i}"] = f"right column sentence number {i} with enough words to be prose"
        lines.append(_line(f"L{i}", 60.0, 800 - i * 15.5))
        lines.append(_line(f"R{i}", 400.0, 800 - i * 15.5))
    paras = group_lines_into_paragraphs(lines, texts)
    ids = [[l["spans"][0][0] for l in p] for p in paras]
    assert ids == [[f"L{i}" for i in range(6)], [f"R{i}" for i in range(6)]]
    assert join_paragraph_lines(["a long hyphen-", "ated word trans-", "lation"]) == "a long hyphenated word translation"


def test_paragraph_grouping_breaks_and_absorbs():
    from rocktranslate.core.html_transformer import group_lines_into_paragraphs
    texts = {
        "a": "First paragraph line one has plenty of words in it here",
        "b": "first paragraph line two keeps going with more words",
        "c": "first paragraph line three continues the very same idea",
        "sup": "1",
        "d": "short end.",
        "e": "Second paragraph starts after the short line above here",
        "f": "second paragraph continues with a second line of text",
        "g": "• a bullet item that must start a new block of text",
        "h": "and the bullet item continues on this following line",
    }
    lines = [_line("a", 60, 800), _line("b", 60, 784.5), _line("c", 60, 769), _line("sup", 300, 772, em=9.1),
             _line("d", 60, 753.5), _line("e", 60, 738), _line("f", 60, 722.5),
             _line("g", 60, 707), _line("h", 60, 691.5)]
    paras = group_lines_into_paragraphs(lines, texts)
    ids = [[l["spans"][0][0] for l in p] for p in paras]
    assert ["a", "b", "c", "d"] in ids          # the footnote marker does not break it
    assert ["e", "f"] in ids                    # new paragraph after the short line
    assert ["g", "h"] in ids                    # bullet starts a new block
    host = next(l for p in paras for l in p if l["spans"][0][0] == "c")
    assert host["pieces"][0]["sup"] is True


def _mline(gid, left, right, top, em=13.0, fs="fs2"):
    return {"spans": [(gid, None)], "x": left, "y": None, "fs": fs, "m": "m0", "sy": 0.325, "em": em,
            "box": (left, right, top, top + em * 0.7)}


def test_measured_grouping_keeps_table_cells_apart():
    from rocktranslate.core.html_transformer import group_lines_into_paragraphs
    texts = {}
    lines = []
    # A table: 4 rows x 3 cells, each cell its own box, gaps of ~3 em between cells
    for r in range(4):
        for c, x in enumerate((60, 260, 460)):
            gid = f"r{r}c{c}"
            texts[gid] = f"cell text row {r} column {c} with several words inside"
            lines.append(_mline(gid, x, x + 150, 100 + r * 16))
    paras = group_lines_into_paragraphs(lines, texts)
    for para in paras:
        assert len({round(l["x"]) for l in para}) == 1, "a paragraph crossed table columns"
        for l in para:
            assert not l.get("pieces"), "a neighbour cell was absorbed into a line"


def test_measured_grouping_absorbs_inline_pieces_only():
    from rocktranslate.core.html_transformer import group_lines_into_paragraphs
    texts = {"a": "The first line of a measured paragraph ends with a citation",
             "cite": "[12]",
             "b": "and the paragraph continues on the next line of the column",
             "c": "until this last line which is long enough to be prose text",
             "far": "Another column far away on the same baseline as line one"}
    lines = [_mline("a", 60, 400, 100), _mline("cite", 402, 425, 100),
             _mline("far", 470, 800, 100),
             _mline("b", 60, 400, 116), _mline("c", 60, 380, 132)]
    paras = group_lines_into_paragraphs(lines, texts)
    first = next(p for p in paras if p[0]["spans"][0][0] == "a")
    assert [l["spans"][0][0] for l in first] == ["a", "b", "c"]
    assert [p["spans"][0][0] for p in first[0]["pieces"]] == ["cite"]


def test_partial_copy_detection_and_color_merge():
    from rocktranslate.core.llm_client import _copies_source
    from rocktranslate.core.html_transformer import merge_color_runs
    src = ("In general AHP is a mathematical method used to evaluate control on drainage systems. "
           "In the present study we used AHP as a means of measurement which deals with quantifiable criteria")
    partial = ("De manière générale l'AHP est une méthode mathématique utilisée pour évaluer le contrôle. "
               "In the present study we used AHP as a means of measurement which deals with quantifiable criteria")
    full_fr = "De manière générale, l'AHP est une méthode mathématique utilisée dans la présente étude."
    assert _copies_source(src, partial) is True
    assert _copies_source(src, full_fr) is False
    assert _copies_source(src, src) is False          # references / names: accepted as is
    assert merge_color_runs("<color_0080ad>Saaty,</color_0080ad> <color_0080ad>1977;</color_0080ad> x") == \
        "<color_0080ad>Saaty, 1977;</color_0080ad> x"


# ── Structured extraction (rocktranslate.extract / Document) ───────────────

def _fixture_document(tmp_path):
    from rocktranslate.core.html_transformer import instrument_html
    from rocktranslate.core.structure import build_document
    out = tmp_path / "ws.html"
    texts, pages = instrument_html(FIXTURE_HTML, str(out))
    return build_document(str(out), texts, pages, "geneve.pdf"), texts


def test_document_elements_have_types_pages_and_boxes(tmp_path):
    from rocktranslate.document import FURNITURE, NARRATIVE
    doc, _ = _fixture_document(tmp_path)
    assert len(doc) > 0
    for e in doc:
        x0, y0, x1, y1 = e.bbox
        assert e.page >= 1 and x1 >= x0 and y1 >= y0
        assert e.element_id and len(e.element_id) == 32
    assert any(e.type == NARRATIVE for e in doc)
    # Element ids are stable: the same document gives the same ids
    again, _ = _fixture_document(tmp_path)
    assert [e.element_id for e in doc] == [e.element_id for e in again]


def test_document_exports_json_markdown_chunks(tmp_path):
    doc, _ = _fixture_document(tmp_path)
    data = json.loads(doc.to_json())
    assert data and {"type", "element_id", "text", "metadata"} <= set(data[0])
    assert data[0]["metadata"]["coordinates"]["system"] == "PDFPoints"
    unstructured = json.loads(doc.to_json(unstructured=True))
    assert {d["type"] for d in unstructured} <= {"Title", "NarrativeText", "ListItem", "Table", "FigureCaption",
                                                   "Footnote", "Header", "Footer", "Formula", "UncategorizedText"}
    md = doc.to_markdown()
    assert md.strip()
    chunks = doc.chunks(max_characters=300)
    assert chunks and all(c.element_ids and c.boxes for c in chunks)


def test_translations_attach_to_elements(tmp_path):
    from rocktranslate.core.structure import attach_translations
    doc, texts = _fixture_document(tmp_path)
    translations = {seg: "TR " + text for seg, text in texts.items()}
    attach_translations(doc, translations, texts, "French")
    translated = [e for e in doc if e.translation]
    assert translated and all(e.translation.startswith("TR") or e.type == "Table" for e in translated)
    assert "TR" in doc.to_markdown(translated=True)
    assert doc.search("TR")       # the translation is searchable too


def test_line_end_hyphen_keeps_real_compounds():
    from rocktranslate.core.html_transformer import join_paragraph_lines
    assert join_paragraph_lines(["trans-", "lation works"]) == "translation works"
    assert join_paragraph_lines(["the English-", "to-German task"]) == "the English-to-German task"


def test_reset_pages_really_translates_again(tmp_path, monkeypatch):
    """'Reset and translate again' must not restore the old translation from disk."""
    api = _prepared_api(tmp_path)
    monkeypatch.setattr(api, "_resolve_llm_client", lambda: SlowClient(0.0, "OLD"))
    monkeypatch.setattr(api, "_current_model_and_language", lambda: ("stub/model", "French"))
    api.start_range_translation("2")
    api._trans_thread.join(10)

    api.reset_translation_range("2")          # language switch style: the disk copy is kept
    assert api._load_persisted_translations("stub/model", "French") == 4
    api.reset_translation_range("2", forget_saved=True)   # explicit "translate again"
    monkeypatch.setattr(api, "_resolve_llm_client", lambda: SlowClient(0.0, "NEW"))
    api.start_range_translation("2")
    api._trans_thread.join(10)
    flat = {k: v for page in api._translated_pages.values() for k, v in page.items()}
    assert flat and all(v.startswith("NEW:") for v in flat.values()), flat


def test_litellm_drops_unsupported_params():
    """A model refusing a parameter (temperature on Gemini 3.5 with recent LiteLLM) must not fail every request."""
    from rocktranslate.core.llm_client import litellm
    assert not litellm.available() or litellm.drop_params is True


# ─────────────────────────────────────────────────────────────────────────────
# Shapes drawn in the viewer -> /Square, /Circle, /Line annotations (2.09)
# ─────────────────────────────────────────────────────────────────────────────

def test_shapes_become_pdf_annotations(tmp_path):
    from pypdf import PdfReader, PdfWriter
    from rocktranslate.core.annotate import write_annotations
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    w = PdfWriter()
    w.add_blank_page(width=600, height=800)
    w.add_blank_page(width=600, height=800)
    w.pages[1].rotate(90)
    w.write(str(src))
    shapes = [
        {"page": 1, "kind": "rect", "a": [0.1, 0.1], "b": [0.5, 0.2], "color": "#e5383b", "width": 2, "fill": "none"},
        {"page": 1, "kind": "ellipse", "a": [0.1, 0.4], "b": [0.3, 0.5], "color": "#0a66e8", "width": 3, "fill": "tint"},
        {"page": 1, "kind": "line", "a": [0.2, 0.6], "b": [0.8, 0.6], "color": "#000", "width": 1},
        {"page": 1, "kind": "arrow", "a": [0.2, 0.7], "b": [0.8, 0.9], "color": "#2b9348", "width": 4},
        {"page": 2, "kind": "rect", "a": [0.0, 0.0], "b": [0.5, 0.5], "color": "#e5383b", "width": 2, "fill": "solid"},
        # refused: unknown kind, missing page, empty, bad point
        {"page": 1, "kind": "star", "a": [0, 0], "b": [1, 1]},
        {"page": 9, "kind": "rect", "a": [0, 0], "b": [1, 1]},
        {"page": 1, "kind": "rect", "a": [0.2, 0.2], "b": [0.2, 0.2]},
        {"page": 1, "kind": "rect", "a": ["x", 1], "b": [1, 1]},
    ]
    assert write_annotations(str(src), str(out), [], shapes) == 5
    pages = PdfReader(str(out)).pages
    annots = [a.get_object() for a in pages[0]["/Annots"]]
    assert [a["/Subtype"] for a in annots] == ["/Square", "/Circle", "/Line", "/Line"]
    square, circle, line, arrow = annots
    # Fractions from the top-left -> user space from the bottom-left; the outline is inside /Rect
    assert [round(float(v), 1) for v in square["/Rect"]] == [59.0, 639.0, 301.0, 721.0]
    assert "/IC" in circle and "/IC" not in square and "/IC" not in line
    assert list(line["/LE"]) == ["/None", "/None"] and list(arrow["/LE"]) == ["/None", "/OpenArrow"]
    assert [round(float(v)) for v in line["/L"]] == [120, 320, 480, 320]
    for a in annots:
        ap = a["/AP"]["/N"].get_object()
        assert ap["/Subtype"] == "/Form" and ap.get_data()
    assert b"/GS0 gs" in circle["/AP"]["/N"].get_object().get_data()
    # Page turned 90° by /Rotate: the top-left quarter seen by the reader is the
    # bottom-left of the unturned page (x 0-300, y 0-400 in user space)
    rot = pages[1]["/Annots"][0].get_object()
    assert [round(float(v)) for v in rot["/Rect"]] == [-1, -1, 301, 401]


def test_save_annotated_pdf_reads_shapes_json():
    from rocktranslate.core.api.tools_api import _parse_shapes
    assert _parse_shapes("") == [] and _parse_shapes("{") == [] and _parse_shapes('{"a": 1}') == []
    assert _parse_shapes('[{"kind": "rect"}, 3, "x"]') == [{"kind": "rect"}]
    assert _parse_shapes("[" + ",".join(["{}"] * 6000) + "]") == [{}] * 5000


def test_open_with_unsaved_annotations_asks_first(monkeypatch):
    """Another document opened over unsaved annotations: the interface asks first."""
    from rocktranslate.core.api.translation_api import TranslationApiMixin
    api = TranslationApiMixin()
    sent, started = [], []
    monkeypatch.setattr(api, "_send_js", sent.append, raising=False)
    monkeypatch.setattr(api, "_run_extraction", started.append, raising=False)
    api.set_unsaved_changes(True)
    api.extract_pdf("/tmp/other.pdf")
    assert started == [] and len(sent) == 1
    assert "confirm-leave" in sent[0] and '"action": "open"' in sent[0] and "/tmp/other.pdf" in sent[0]
    # answered (saved or discarded): the interface opens it with force=True
    api.extract_pdf("/tmp/other.pdf", True)
    import time
    for _ in range(50):
        if started:
            break
        time.sleep(0.01)
    assert started == ["/tmp/other.pdf"]


# ─────────────────────────────────────────────────────────────────────────────
# Parallel pdf2htmlEX conversion: page ranges and their merge
# ─────────────────────────────────────────────────────────────────────────────

def _range_html(css, pages):
    return ('<!DOCTYPE html><html><head>'
            '<style type="text/css">/* Base CSS for pdf2htmlEX */.pf{position:relative;}</style>'
            '<style type="text/css">/* Fancy styles for pdf2htmlEX */#sidebar{left:0;}</style>'
            '<style type="text/css">' + css + '</style></head><body>'
            '<div id="page-container">' + pages + '</div>\n<div class="loading-indicator"></div>'
            '</body></html>')


def test_plan_ranges_balanced_and_contiguous():
    from rocktranslate.core.parallel_conversion import plan_ranges
    assert plan_ranges(1, 25, 4) == [(1, 7), (8, 13), (14, 19), (20, 25)]
    assert plan_ranges(3, 10, 4) == [(3, 6), (7, 10)]
    assert plan_ranges(1, 5, 4) == [(1, 5)]


def test_merge_range_outputs_keeps_meaning_of_classes():
    from rocktranslate.core.parallel_conversion import merge_range_outputs
    first = _range_html(
        '\n.fc0{color:rgb(51,51,51);}\n.fc1{color:rgb(0,166,252);}\n.x0{left:10.000000px;}\n'
        '@font-face{font-family:ff1;src:url(data:A)format("woff");}'
        '.ff1{font-family:ff1;line-height:1.0;}\n',
        '<div id="pf1" class="pf"><div class="t x0 ff1 fc0">One <span class="fc1">blue</span></div></div>')
    second = _range_html(
        # fc0 is blue in this range, fc1 the base grey: the merge must not swap them
        '\n.fc0{color:rgb(0,166,252);}\n.fc1{color:rgb(51,51,51);}\n.fc2{color:rgb(1,2,3);}\n'
        '.x0{left:20.000000px;}\n'
        '@font-face{font-family:ff1;src:url(data:B)format("woff");}'
        '.ff1{font-family:ff1;line-height:1.0;}\n',
        '<div id="pf2" class="pf"><div class="t x0 ff1 fc1">Two <span class="fc0">blue</span>'
        ' <span class="fc2">new</span></div></div>')
    merged = merge_range_outputs([first, second])

    assert merged.count('<div id="page-container">') == 1
    page2 = merged[merged.index('id="pf2"'):]
    # Same colours keep the first range's names (fc0 = base text colour)
    assert '<div class="t x1 ff0 fc0">Two <span class="fc1">blue</span>' in page2
    # A new colour gets a digits-only name, defined once
    assert '<span class="fc2">new</span>' in page2
    assert merged.count('.fc2{color:rgb(1,2,3);}') == 1
    # A different value gets a fresh name, the first range's rules are untouched
    assert '.x0{left:10.000000px;}' in merged and '.x1{left:20.000000px;}' in merged
    assert '@font-face{font-family:ff0;src:url(data:B)' in merged and '.ff0{font-family:ff0;' in merged
    assert merged.count('.fc0{') == 1 and merged.count('.fc1{') == 1
    assert '<div id="pf1" class="pf"><div class="t x0 ff1 fc0">One' in merged


def test_merge_range_outputs_rejects_unknown_layout():
    from rocktranslate.core.parallel_conversion import merge_range_outputs
    with pytest.raises(ValueError):
        merge_range_outputs(["<html><body>no pdf2htmlEX here</body></html>"])


def test_equation_lines_are_not_sent_for_translation():
    from rocktranslate.core.chunker import should_translate
    # "IAT = S/n" and "(λmax − n)" as pdf2htmlEX extracts them from TeX math fonts
    for formula in ("IAT ¼ S=n", "IAT = S=n", "λmax  n", "CR > 0.10"):
        assert not should_translate(formula), formula
    for prose in ("IAT < 1.5 corresponds to very high activity", "where λmax is the maximum eigenvalue",
                  "AHP:", "Number of criteria", "where ‘S’ is the sum of the class values"):
        assert should_translate(prose), prose


def test_opening_bracket_is_not_a_bullet():
    from rocktranslate.core.html_transformer import group_lines_into_paragraphs
    # "... the Extended Neural GPU" / "[" "16" "], ByteNet [18] and ConvS2S [9], ..." :
    # the bracket in its own fragment used to be taken for a bullet, which cut the
    # paragraph and left its first line alone (squeezed once translated).
    texts = {"a": "The goal of reducing sequential computation also forms the foundation of the Extended Neural GPU",
             "br": "[", "n": "16",
             "b": "], ByteNet [18] and ConvS2S [9], all of which use convolutional neural networks",
             "c": "as basic building block, computing hidden representations in parallel for all"}
    lines = [_mline("a", 60, 400, 100), _mline("br", 60, 64, 116), _mline("n", 64, 75, 116),
             _mline("b", 75, 400, 116), _mline("c", 60, 400, 132)]
    paras = group_lines_into_paragraphs(lines, texts)
    first = next(p for p in paras if p[0]["spans"][0][0] == "a")
    assert [l["spans"][0][0] for l in first] == ["a", "br", "c"]


def test_nested_math_spans_keep_their_own_font_and_spacing(tmp_path):
    from rocktranslate.core.html_transformer import instrument_html
    # pdf2htmlEX numbers classes in hex: "ffa" (line font) + "ff2" (math font)
    # kept both and the later CSS rule (ffa) won; "ls5 ... ls0" kept the wide
    # spacing of the parentheses on the equation number "(2)".
    raw = tmp_path / "eq.html"
    raw.write_text(
        '<html><head><style>.ff1{font-family:a}.ff2{font-family:b}.ffa{font-family:c}'
        '.ls0{letter-spacing:0}.ls5{letter-spacing:40px}.fs0{font-size:40px}'
        '.m0{transform:matrix(0.25,0,0,0.25,0,0)}</style></head><body><div id="page-container">'
        '<div class="pf w0 h0" id="pf1" data-page-no="1"><div class="pc pc1 w0 h0">'
        '<div class="t m0 x1 h2 y1 ffa fs0 fc0 sc0 ls0 ws0">a<span class="ff2 ls5">ðÞ'
        '<span class="_ _d"> </span><span class="ff1 ls0">(2)</span></span></div>'
        '<div class="t m0 x1 h2 y2 ff1 fs0 fc0 sc0 ls0 ws0">The words of a sentence after the equation.</div>'
        '</div></div></div></body></html>', encoding="utf-8")
    out = tmp_path / "out.html"
    instrument_html(str(raw), str(out))
    html = out.read_text(encoding="utf-8")
    paren = re.search(r'<span class="([^"]*)">ðÞ</span>', html).group(1).split()
    number = re.search(r'<span class="([^"]*)">\(2\)</span>', html).group(1).split()
    assert "ff2" in paren and "ffa" not in paren
    assert "ls0" in number and "ls5" not in number and "ff2" not in number


def _scan_pdf(path):
    """A one-page PDF holding only a picture (a scan with no text)."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    image = DecodedStreamObject()
    image.set_data(bytes([200, 40, 200, 40]))
    image.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                  NameObject("/Width"): NumberObject(2), NameObject("/Height"): NumberObject(2),
                  NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                  NameObject("/BitsPerComponent"): NumberObject(8)})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject(
        {NameObject("/Im0"): writer._add_object(image)})})
    content = DecodedStreamObject()
    content.set_data(b"q 595 0 0 842 0 0 cm /Im0 Do Q")
    page.replace_contents(content)
    with open(path, "wb") as f:
        writer.write(f)


def test_ocr_glyphless_font_is_a_valid_truetype():
    import struct
    from rocktranslate.core.ocr import glyphless_font, MAX_GLYPHS
    for count in (2, 300, 0x9FA6, 10 ** 6):
        font = glyphless_font(count)
        assert struct.unpack(">L", font[:4])[0] == 0x00010000
        tables = {font[12 + 16 * i:16 + 16 * i]: struct.unpack(">LL", font[20 + 16 * i:28 + 16 * i])
                  for i in range(struct.unpack(">H", font[4:6])[0])}
        offset, _ = tables[b"maxp"]
        assert struct.unpack(">H", font[offset + 4:offset + 6])[0] == min(count, MAX_GLYPHS)
        padded = font + b"\0" * (-len(font) % 4)
        assert sum(struct.unpack(f">{len(padded) // 4}L", padded)) & 0xFFFFFFFF == 0xB1B0AFBA


def test_ocr_text_layer_makes_a_scan_searchable(tmp_path):
    from pypdf import PdfReader
    from rocktranslate.core.ocr import add_text_layer, lines_from_json, pages_without_text
    scan, out = str(tmp_path / "scan.pdf"), str(tmp_path / "scan_ocr.pdf")
    _scan_pdf(scan)
    assert pages_without_text(scan) == [0]
    lines = lines_from_json([
        {"text": "Abstract of the scanned article", "box": [0.1, 0.08, 0.5, 0.02]},
        {"text": "第二行 Ελληνικά, résumé �", "box": [0.1, 0.12, 0.6, 0.02]},
        {"text": "", "box": [0.1, 0.2, 0.3, 0.02]},            # empty: dropped
        {"text": "no box"},                                   # malformed: dropped
        {"text": "clamped", "box": [0.9, 0.95, 0.5, 0.5]},
    ])
    assert len(lines) == 3 and lines[1]["text"].endswith("?") and lines[2]["box"][2] <= 0.1 + 1e-9
    assert add_text_layer(scan, out, {0: lines, 7: lines}) == 3
    text = PdfReader(out).pages[0].extract_text()
    assert "Abstract of the scanned article" in text and "Ελληνικά" in text and "第二行" in text
    assert pages_without_text(out) == []
    assert pages_without_text(scan) == [0]                    # the source is never touched


def test_ocr_lines_are_masked_once_translated(tmp_path):
    from rocktranslate.core.html_transformer import instrument_html
    raw = tmp_path / "scan.html"
    raw.write_text(
        '<html><head><style>.ff1{font-family:a}.fs0{font-size:40px}.fc0{color:transparent;}'
        '.fc1{color:rgb(0,0,0);}.m0{transform:matrix(0.25,0,0,0.25,0,0)}</style></head><body>'
        '<div id="page-container"><div class="pf w0 h0" id="pf1" data-page-no="1"><div class="pc pc1 w0 h0">'
        '<div class="t m0 x1 h2 y1 ff1 fs0 fc0 sc0 ls0 ws0">A line read from the scanned picture.</div>'
        '<div class="t m0 x1 h2 y2 ff1 fs0 fc1 sc0 ls0 ws0">A line of real text on the same page.</div>'
        '</div></div></div></body></html>', encoding="utf-8")
    out = tmp_path / "out.html"
    instrument_html(str(raw), str(out))
    html = out.read_text(encoding="utf-8")
    assert len(re.findall(r'data-ocr="1"', html)) == 1
    assert re.search(r'<div[^>]*data-ocr="1"[^>]*>A line read', html) or \
        re.search(r'<div[^>]*data-ocr="1"[^>]*>.*?scanned picture', html, re.S)
    assert "function rtMaskScan" in html and ".rt-scan-mask" in html


def test_ocr_vision_route_prefers_the_active_provider(monkeypatch):
    from rocktranslate.core.ocr_llm import vision_route
    for var in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    keys = {"OpenAI": "sk-o", "Mistral AI": "sk-m"}
    assert vision_route(keys, "Mistral AI") == ("Mistral AI", "mistral/pixtral-large-latest", "sk-m")
    assert vision_route(keys, "DeepSeek")[0] == "OpenAI"       # no vision there: first route with a key
    assert vision_route({}, "OpenAI") is None
    monkeypatch.setenv("GEMINI_API_KEY", "env-g")
    assert vision_route({}, None)[2] == "env-g"


def test_ocr_reads_a_page_with_a_vision_model(monkeypatch):
    """The model's 0-1000 boxes become page fractions; usage is recorded; a non-JSON answer gives no line."""
    from rocktranslate.core import assist, ocr_llm
    from rocktranslate.core.llm_client import LLMClient
    sent = []
    answer = {"lines": [
        {"text": "Abstract", "box_2d": [80, 100, 100, 300]},
        {"text": "swapped corners", "box_2d": [140, 900, 120, 100]},
        {"text": "no box"},
    ]}

    def fake(kwargs):
        sent.append(kwargs)
        msg = types.SimpleNamespace(content=json.dumps(answer))
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)],
                                     usage=types.SimpleNamespace(prompt_tokens=1200, completion_tokens=80))
    monkeypatch.setattr(assist, "_completion", fake)
    client = LLMClient(model="gemini/gemini-3.5-flash", api_key="k", max_retries=1)
    lines = ocr_llm.read_page(b"\x89PNG fake", client)
    assert [l["text"] for l in lines] == ["Abstract", "swapped corners"]
    assert lines[0]["box"] == pytest.approx([0.1, 0.08, 0.2, 0.02])
    assert lines[1]["box"] == pytest.approx([0.1, 0.12, 0.8, 0.02])
    parts = sent[0]["messages"][0]["content"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert client.usage["requests"] == 1 and client.usage["prompt_tokens"] == 1200
    answer = "Sorry, I cannot read this page."
    assert ocr_llm.read_page(b"x", client) == []


def test_ocr_api_checks_the_image_and_the_key(monkeypatch):
    from rocktranslate.core.api import ocr_api
    from rocktranslate.core.api.ocr_api import OcrApiMixin
    api = OcrApiMixin()
    monkeypatch.setattr(api, "_ocr_keys", lambda: {})
    for var in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert api.ocr_read_page(0, "not base64 !!")["error"] == "bad_image"
    assert api.ocr_read_page(0, "")["error"] == "bad_image"
    assert api.ocr_read_page(0, "data:image/png;base64,iVBORw0KGgo=")["error"] == "no_vision_key"
    assert api.ocr_engines()["ai"] is None
    monkeypatch.setattr(api, "_ocr_keys", lambda: {"Anthropic": "secret"})
    engines = api.ocr_engines()
    assert engines["ai"]["provider"] == "Anthropic" and "secret" not in json.dumps(engines)


def test_ocr_save_writes_a_readable_copy(tmp_path, monkeypatch):
    from pypdf import PdfReader
    from rocktranslate.core.api.ocr_api import OcrApiMixin
    from rocktranslate.core.ocr import pages_without_text
    scan = str(tmp_path / "scan.pdf")
    _scan_pdf(scan)
    out = str(tmp_path / "scan_ocr.pdf")
    api = OcrApiMixin()
    opened, toasts = [], []
    api._active_pdf_path = scan
    api._active_password = lambda: None
    api._save_dialog = lambda name, types_: out
    api.extract_pdf = opened.append
    api._send_toast_i18n = lambda *a, **k: toasts.append(a)
    assert api.ocr_save({})["error"] == "no_text"
    res = api.ocr_save(json.dumps({"0": [{"text": "Scanned title line of the article", "box": [0.1, 0.1, 0.5, 0.03]}]}))
    assert res["status"] == "success" and res["lines"] == 1 and opened == [out]
    assert "Scanned title line of the article" in PdfReader(out).pages[0].extract_text()
    assert pages_without_text(out) == [] and pages_without_text(scan) == [0]
    api._save_dialog = lambda name, types_: scan          # never over the original
    assert api.ocr_save({"0": [{"text": "x", "box": [0.1, 0.1, 0.5, 0.03]}]})["status"] == "error"
    assert toasts and toasts[-1][0] == "rd_hl_export_same_file"


# ─────────────────────────────────────────────────────────────────────────────
# Offline OCR (PP-OCRv6 via onnxruntime, downloaded on demand)
# ─────────────────────────────────────────────────────────────────────────────

def test_ocr_local_wheel_matching(monkeypatch):
    from rocktranslate.core import ocr_local
    monkeypatch.setattr(ocr_local.sys, "platform", "win32")
    monkeypatch.setattr(ocr_local.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(ocr_local.sys, "version_info", (3, 12, 4, "final", 0))
    rank = ocr_local.wheel_rank
    assert rank("onnxruntime-1.32.0-cp312-cp312-win_amd64.whl") == 3
    assert rank("onnxruntime-1.32.0-cp311-cp311-win_amd64.whl") is None
    assert rank("onnxruntime-1.32.0-cp312-cp312-manylinux_2_28_x86_64.whl") is None
    assert rank("numpy-2.5.5-cp312-cp312-win_arm64.whl") is None
    assert rank("foo-1.0-cp39-abi3-win_amd64.whl") == 2
    assert rank("foo-1.0-py3-none-any.whl") is None            # pure wheels are not runtimes here
    monkeypatch.setattr(ocr_local.sys, "platform", "linux")
    monkeypatch.setattr(ocr_local.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(ocr_local.platform, "libc_ver", lambda: ("glibc", "2.31"))
    assert rank("x-1-cp312-cp312-manylinux_2_28_x86_64.whl") == 3
    assert rank("x-1-cp312-cp312-manylinux_2_34_x86_64.whl") is None   # needs a newer glibc
    assert rank("x-1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl") == 3


def test_ocr_local_character_list_reads_quoted_items():
    from rocktranslate.core.ocr_local import character_list
    yml = ("Global:\n  model_name: rec\nPostProcess:\n  name: CTCLabelDecode\n  character_dict:\n"
           "  - '!'\n  - '\"'\n  - ''''\n  - \\\n  - ':'\n  - a\n  - é\n  - '   '\n  - \"\\u00e0\"\n  - 😀\n"
           "PreProcess:\n  - Other: 1\n")
    assert character_list(yml) == ["!", '"', "'", "\\", ":", "a", "é", "   ", "à", "😀"]
    assert character_list("Global:\n  x: 1\n") == []


def test_ocr_local_regions_and_reading_order():
    np = pytest.importorskip("numpy")
    from rocktranslate.core.ocr_local import reading_order, text_regions
    prob = np.zeros((60, 100))
    prob[10:16, 5:40] = 0.9      # line 1
    prob[10:16, 45:48] = 0.6     # touches nothing: its own region
    prob[30:36, 5:20] = 0.8
    prob[33:40, 18:30] = 0.8     # joined to the region above (L shape)
    regions = sorted(text_regions(prob))
    assert [(t, b, l, r) for t, b, l, r, _ in regions] == [(10, 16, 5, 40), (10, 16, 45, 48), (30, 40, 5, 30)]
    assert regions[0][4] > 0.8
    # two columns, a full-width title, then a table row read left to right
    boxes = [(55, 100, 95, 110), (5, 100, 45, 110), (5, 10, 95, 20), (5, 120, 45, 130),
             (55, 120, 70, 130), (75, 121, 95, 131)]
    assert reading_order(boxes, 100) == [(5, 10, 95, 20), (5, 100, 45, 110), (5, 120, 45, 130),
                                         (55, 100, 95, 110), (55, 120, 70, 130), (75, 121, 95, 131)]


def test_ocr_local_download_is_checked_and_atomic(tmp_path, monkeypatch):
    import hashlib
    import zipfile
    from rocktranslate.core import ocr_local
    monkeypatch.setattr(ocr_local, "ocr_dir", lambda: str(tmp_path / "ocr"))
    src = tmp_path / "src"; src.mkdir()
    files = {}
    for name, data in (("det.onnx", b"D" * 1000), ("rec.onnx", b"R" * 3000), ("rec.yml", b"x: 1\n"), ("det.yml", b"y: 1\n")):
        (src / name).write_bytes(data)
        files[name] = data
    wheel = src / "fakert-1.0-cp312-cp312-win_amd64.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("fakert/__init__.py", "VALUE = 7\n")
    entry = lambda name, kind="model": {"kind": kind, "name": name, "file": name, "url": (src / name).as_uri(),
                                        "bytes": (src / name).stat().st_size,
                                        "sha256": hashlib.sha256((src / name).read_bytes()).hexdigest()}
    plan = {"files": [entry(n) for n in files] + [entry(wheel.name, "wheel")]}
    plan["bytes"] = sum(f["bytes"] for f in plan["files"])
    seen = []
    res = ocr_local.download("small", lambda d, t: seen.append((d, t)), plan=plan)
    assert res["bytes"] == plan["bytes"] and seen[-1] == (plan["bytes"], plan["bytes"])
    assert ocr_local.model_installed("small")
    assert (tmp_path / "ocr" / "site" / "fakert" / "__init__.py").exists()
    assert not any(p.name.startswith(".download") for p in (tmp_path / "ocr").iterdir())
    # a corrupted file: nothing of the medium model is kept
    bad = dict(plan, files=[dict(entry("rec.onnx"), sha256="0" * 64)])
    with pytest.raises(IOError):
        ocr_local.download("medium", lambda d, t: None, plan=bad)
    assert not ocr_local.model_installed("medium") and not (tmp_path / "ocr" / "medium").exists()
    # a wheel that writes outside its folder is refused
    evil = src / "evil-1.0-cp312-cp312-win_amd64.whl"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../../escaped.py", "x = 1\n")
    with pytest.raises(IOError):
        ocr_local.download("tiny", lambda d, t: None, plan={"files": [entry(evil.name, "wheel")], "bytes": 0})
    assert not (tmp_path / "escaped.py").exists() and not (tmp_path / "ocr" / "escaped.py").exists()
    assert ocr_local.delete_model("small") and not ocr_local.model_installed("small")
    assert not (tmp_path / "ocr" / "site").exists()          # no model left: the runtime goes too


def test_ocr_local_api_checks_its_input(monkeypatch):
    from rocktranslate.core import ocr_local
    from rocktranslate.core.api.ocr_api import OcrApiMixin
    api = OcrApiMixin()
    assert api.ocr_read_page_local(0, "AAAA", 2, 2, "huge")["error"] == "unknown_model"
    assert api.ocr_read_page_local(0, "!!", 2, 2, "small")["error"] == "bad_image"
    monkeypatch.setattr(ocr_local, "model_installed", lambda size: False)
    assert api.ocr_read_page_local(0, base64_of(b"\x00" * 4), 2, 2, "small")["error"] == "model_missing"
    assert api.ocr_read_page_local(0, base64_of(b"\x00" * 3), 2, 2, "small")["error"] in ("bad_image", "model_missing")
    assert api.ocr_download_plan("huge")["error"] == "unknown_model"
    assert api.ocr_delete_model("huge")["error"] == "unknown_model"


def base64_of(data):
    import base64
    return base64.b64encode(data).decode("ascii")


def test_line_end_hyphen_keeps_capitalized_compounds():
    from rocktranslate.core.html_transformer import join_paragraph_lines, _SPLIT_COMPOUND_RE
    # "Foreke-" + "Dschang" is a place name, not a word cut at the line end
    assert join_paragraph_lines(["the Foreke-", "Dschang area"]) == "the Foreke-Dschang area"
    # a soft gap after a hyphen inside a line ("grain- size") is closed,
    # a real suspended hyphen ("pre- and post-") is kept
    assert _SPLIT_COMPOUND_RE.sub(r"\1-\2", "grain- size, SRTM- 1, pre- and post-event") \
        == "grain-size, SRTM-1, pre- and post-event"


def _woff(tables):
    import struct
    head = 44 + 20 * len(tables)
    body, entries, off = b"", b"", head
    for tag, data in tables.items():
        entries += struct.pack(">4sLLLL", tag, off, len(data), len(data), 0)
        body += data
        off += len(data)
    return struct.pack(">4sLLHH", b"wOFF", 0x00010000, off, len(tables), 0) + b"\0" * 28 + entries + body


def test_embedded_bold_font_gets_bold_fallback_letters():
    import base64, struct
    from bs4 import BeautifulSoup
    from rocktranslate.core.html_transformer import (
        apply_embedded_font_styles, parse_spacer_widths, _woff_font_style)
    name_str = "ABCDEF+Arial-BoldMT".encode("utf-16-be")
    name = struct.pack(">HHH", 0, 1, 18) + struct.pack(">6H", 3, 1, 0x409, 4, len(name_str), 0) + name_str
    os2 = struct.pack(">HhH", 4, 0, 700) + b"\0" * 90
    woff = _woff({b"OS/2": os2, b"name": name})
    assert _woff_font_style(woff)[:2] == (700, False)
    css = ("@font-face{font-family:ff1;src:url('data:application/font-woff;base64,%s')format(\"woff\");}"
           ".ff1{font-family:ff1;line-height:1.0;font-style:normal;font-weight:normal;visibility:visible;}"
           "._0{width:1.5px;}") % base64.b64encode(woff).decode()
    soup = BeautifulSoup("<html><head><style>%s</style></head><body></body></html>" % css, "lxml")
    apply_embedded_font_styles(soup)
    out = soup.style.get_text()
    # declared bold on both the face and its class, with a sans-serif fallback
    assert "font-weight:700;" in out and "font-family:ff1,sans-serif;" in out
    assert "font-weight:bold;" in out
    # the stylesheet is still read by the parsers that run after it
    assert parse_spacer_widths(soup).get("0") == 1.5


def _cell_line(spans, box, gap=None, first_gap=None, em=10.0):
    return {"spans": [(g, {}) for g in spans], "box": box, "gap": gap,
            "first_gap": first_gap, "em": em, "fs": "fs0"}


def test_two_line_cells_on_a_row_line_become_one_segment():
    from rocktranslate.core.html_transformer import pair_split_cells
    texts = {"g-1": "E3", "g-2": "Granite", "g-3": "Translational", "g-4": "landslides",
             "g-5": "150 cm", "g-6": "Type of", "g-7": "profile", "g-8": "Type of landslide",
             "g-9": "Sampling", "g-10": "12.5", "g-11": "3.2"}
    lines = [
        # header: "Type of" alone, "profile" opens a row line of two cells
        _cell_line(["g-6"], (100, 140, 0, 10)),
        _cell_line(["g-9"], (300, 345, 0, 10)),
        _cell_line(["g-7", "g-8"], (101, 260, 15, 25), gap=(140, 160, 15, 25), first_gap=(140, 160, 15, 25)),
        # body: the last cell of a row line goes on alone below it (centered)
        _cell_line(["g-1", "g-2", "g-3"], (0, 230, 40, 50), gap=(150, 160, 40, 50), first_gap=(20, 40, 40, 50)),
        _cell_line(["g-4"], (168, 222, 55, 65)),
        _cell_line(["g-5"], (300, 330, 40, 50)),
        # numbers are never joined
        _cell_line(["g-1", "g-10"], (0, 230, 80, 90), gap=(150, 160, 80, 90), first_gap=(150, 160, 80, 90)),
        _cell_line(["g-11"], (160, 180, 95, 105)),
    ]
    pairs = pair_split_cells(lines, texts)
    assert [(a[0], b[0]) for a, b in pairs] == [("g-6", "g-7"), ("g-3", "g-4")]
    # the centered half alone on its line is marked to be centered again
    assert pairs[1][1][1].get("data-cell-center") == "1"


def test_sideways_lines_get_their_free_room():
    from bs4 import BeautifulSoup
    from rocktranslate.core.html_transformer import set_sideways_room
    soup = BeautifulSoup('<div class="t">Landslide and</div><div class="t">140 cm</div>'
                         '<div class="t">mudflow</div>', "lxml")
    a, b, c = soup.find_all("div")
    set_sideways_room([{"div": a, "box": (0, 100, 0, 10), "em": 10.0},
                       {"div": b, "box": (130, 170, 0, 10), "em": 10.0},
                       {"div": c, "box": (20, 70, 15, 25), "em": 10.0}])
    assert float(a["data-frame-room"]) == 25.0        # up to the next column, minus half an em
    assert float(c["data-frame-room"]) == 100.0       # nothing after it: up to the block's edge
