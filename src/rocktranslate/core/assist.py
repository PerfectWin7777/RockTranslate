"""
RockTranslate — Reading assistant (quick LLM actions)
Path: src/rocktranslate/core/assist.py

Short, interactive LLM calls used while READING a paper, shared by the
desktop app, the Python API and the CLI:

- translate_text / explain_text: a selection translated or explained, with
  streaming (the first words show up within a second on fast models);
- summarize_text: a section summarized in the reader's language;
- build_glossary: the key terms of a paper with one consistent translation,
  reusable as the translation glossary ("term -> translation" lines);
- ask_document: a question answered from the paper, with verbatim quotes and
  their page so the reader can jump to the exact passage.

Every function takes an LLMClient (model, key, base URL already resolved) and
records tokens and cost in client.usage like the batch translator does.

Author: RockTranslate Contributors
License: MIT License
"""

import base64
import json
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional

from loguru import logger

from .llm_client import LLMClient, litellm

Delta = Callable[[str], None]

# Whole-paper prompts stay far below the context of current models; longer
# documents are cut page by page (the question/summary still sees most of it).
MAX_DOCUMENT_CHARS = 400_000


# ── Text clean-up shared with "clean copy" ────────────────────────────────────

_HYPHEN_BREAK = re.compile(r"(\w)-\s*\n\s*(\w)")


def clean_selection(text: str) -> str:
    """
    Text selected in a PDF, made readable: words cut by a line-end hyphen are
    joined ("trans-\\nlation" -> "translation"), single line breaks become
    spaces, blank lines (paragraph breaks) are kept, spaces are normalized.
    """
    text = (text or "").replace("\r", "")
    text = text.replace("­\n", "").replace("­", "")
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    paragraphs = re.split(r"\n\s*\n", text)
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in paragraphs]
    return "\n\n".join(p for p in paragraphs if p)


# ── LLM plumbing ──────────────────────────────────────────────────────────────

def _base_kwargs(client: LLMClient, messages: List[Dict[str, str]], max_tokens: int,
                 temperature: float) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {"model": client.model, "messages": messages,
                              "temperature": temperature, "max_tokens": max_tokens, "timeout": 120}
    if client.api_key:
        kwargs["api_key"] = client.api_key
    if client.custom_base_url:
        kwargs["api_base"] = client.custom_base_url
    no_thinking = LLMClient._no_thinking_kwargs(client.model)
    if no_thinking and client.model not in LLMClient._thinking_flag_rejected:
        kwargs.update(no_thinking)
    return kwargs


def _completion(kwargs: Dict[str, Any]) -> Any:
    """litellm.completion, retried once without the no-thinking flag if refused."""
    try:
        return litellm.completion(**kwargs)
    except Exception as e:
        if "extra_body" in kwargs and "thinking" in str(e).lower():
            LLMClient._thinking_flag_rejected.add(kwargs["model"])
            kwargs = {k: v for k, v in kwargs.items() if k != "extra_body"}
            return litellm.completion(**kwargs)
        raise


def chat(client: LLMClient, system: str, user: str, on_delta: Optional[Delta] = None,
         max_tokens: int = 2048, temperature: float = 0.2) -> str:
    """
    One chat completion. With on_delta, the answer is streamed and on_delta
    receives each new piece of text as it arrives. Returns the full text.
    """
    return converse(client, [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    on_delta=on_delta, max_tokens=max_tokens, temperature=temperature)


def converse(client: LLMClient, messages: List[Dict[str, str]], on_delta: Optional[Delta] = None,
             max_tokens: int = 2048, temperature: float = 0.2) -> str:
    """A completion over a whole conversation (system, then user/assistant turns), optionally streamed."""
    kwargs = _base_kwargs(client, messages, max_tokens, temperature)
    started = time.monotonic()
    if on_delta is None:
        response = _completion(kwargs)
        client._record_usage(response, client.model)
        return (response.choices[0].message.content or "").strip()

    kwargs["stream"] = True
    chunks: List[Any] = []
    parts: List[str] = []
    for chunk in _completion(kwargs):
        chunks.append(chunk)
        try:
            piece = chunk.choices[0].delta.content or ""
        except (AttributeError, IndexError):
            piece = ""
        if piece:
            parts.append(piece)
            on_delta(piece)
    # Usage and cost of a streamed answer: rebuilt from its chunks
    try:
        rebuilt = litellm.stream_chunk_builder(chunks, messages=messages)
        if rebuilt is not None:
            client._record_usage(rebuilt, client.model)
    except Exception as e:
        logger.debug(f"Streamed usage unavailable: {e}")
    logger.info(f"Assistant answer in {time.monotonic() - started:.1f}s ({client.model})")
    return "".join(parts).strip()


# ── Dictation (speech -> text) ────────────────────────────────────────────────

TRANSCRIPTION_ROUTES = (
    # (provider name in the settings, env variable, how) - first available wins
    ("Google Gemini", "GEMINI_API_KEY", "gemini/gemini-3.5-flash-lite"),
    ("OpenAI", "OPENAI_API_KEY", "gpt-4o-mini-transcribe"),
    ("Groq", "GROQ_API_KEY", "groq/whisper-large-v3-turbo"),
)


def transcribe_audio(audio: bytes, mime: str, keys: Dict[str, str], prefer: Optional[str] = None,
                     language: Optional[str] = None) -> Dict[str, Any]:
    """
    A short voice message turned into text with one of the user's providers:
    Gemini (audio sent in a normal request), OpenAI or Groq (transcription
    endpoint). `keys` maps provider names to keys; `prefer` puts the active
    provider first. Returns {"text", "model"}; raises LookupError when no
    provider able to transcribe has a key.
    """
    routes = sorted(TRANSCRIPTION_ROUTES, key=lambda r: 0 if r[0] == prefer else 1)
    fmt = (mime or "audio/webm").split("/")[-1].split(";")[0] or "webm"
    for provider, env_name, model in routes:
        key = (keys.get(provider) or os.environ.get(env_name) or "").strip()
        if not key:
            continue
        if model.startswith("gemini/"):
            hint = f" The speaker uses {language}." if language else ""
            response = litellm.completion(
                model=model, api_key=key, timeout=60, max_tokens=800,
                messages=[{"role": "user", "content": [
                    {"type": "text", "text": "Transcribe this voice message exactly, in the language spoken. "
                                             "Answer with the transcription only." + hint},
                    {"type": "input_audio", "input_audio": {"data": base64.b64encode(audio).decode(), "format": fmt}},
                ]}])
            text = response.choices[0].message.content or ""
        else:
            response = litellm.transcription(model=model, api_key=key, timeout=60,
                                             file=(f"voice.{fmt}", audio, mime or "audio/webm"))
            text = getattr(response, "text", "") or ""
        return {"text": text.strip(), "model": model}
    raise LookupError("no_transcription_provider")


def _json_from(raw: str) -> Any:
    """Parses a JSON answer, tolerating code fences and small syntax slips."""
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
    try:
        return json.loads(raw)
    except ValueError:
        from json_repair import repair_json
        return json.loads(repair_json(raw))


# ── Quick actions on a selection ──────────────────────────────────────────────

def translate_text(client: LLMClient, text: str, lang: Optional[str] = None,
                   on_delta: Optional[Delta] = None, structured: bool = False) -> str:
    """
    A passage translated into `lang` (default: the client's target language).
    structured=True: the passage comes as light Markdown rebuilt from the page
    layout (paragraphs, '- ' / '1.' items, '### ' headings, <sup>/<sub>); the
    translation keeps exactly that structure.
    """
    lang = lang or client.target_lang
    system = (
        f"You translate passages of scientific papers into {lang}. The passage was copied from a PDF: "
        "lines may be broken in the middle of sentences and words may be cut by a line-end hyphen; "
        "rebuild the sentences before translating. Keep formulas, symbols, numbers, citations such as [12] "
        "or (Smith et al., 2020) and proper nouns exactly as they are. Use the established terminology of the "
        "field. Answer with the translation only: no quotes, no notes, no preamble."
    )
    if structured:
        system += (
            " The passage is given in light Markdown that mirrors its layout on the page: keep EXACTLY the same "
            "structure - the same paragraphs (blank lines), the same list items with their markers ('- ', '1.', "
            "'a)'), the same '### ' headings, and the <sup>...</sup> / <sub>...</sub> tags around the same "
            "characters. Do not add or remove blocks, do not add Markdown that is not in the passage."
        )
    glossary = (client.custom_glossary or "").strip()
    if glossary:
        system += f"\nMandatory terminology (source -> {lang}):\n{glossary}"
    user = text.strip() if structured else clean_selection(text)
    return chat(client, system, user, on_delta=on_delta, max_tokens=4096, temperature=0.1)


def discuss_selection(client: LLMClient, selection: str, history: List[Dict[str, str]], message: str,
                      lang: Optional[str] = None, title: Optional[str] = None, page_text: Optional[str] = None,
                      on_delta: Optional[Delta] = None) -> str:
    """
    A conversation about a selected passage ("what does this mean?", "explain it
    with an example", "solve this exercise"). The passage, the paper's title and
    the text of its page are the context; `history` holds the previous turns
    ([{role: user|assistant, content}]), `message` the new question.
    """
    lang = lang or client.target_lang
    system = (
        "You are a patient tutor helping a researcher or a student read a scientific document. They selected a "
        "passage and talk with you about it: answer what they ask - explain, rephrase, give examples, work "
        "through an exercise step by step, check a derivation, compare with other notions. Ground your answers "
        "in the passage and the page; when you add general knowledge that is not in the document, say so "
        "briefly. Be clear and concise; for exercises, show the steps. Light Markdown: short paragraphs, '- ' "
        "bullets, **bold**, numbered steps; math inline with Unicode symbols (no LaTeX). "
        f"Answer in the language of the user's last message; if unsure, in {lang}."
    )
    context = []
    if title:
        context.append(f"Document: {title}")
    if page_text:
        context.append("Text of the page (for context, may be partial):\n" + page_text.strip()[:6000])
    context.append("Selected passage:\n" + selection.strip()[:8000])
    messages: List[Dict[str, str]] = [{"role": "system", "content": system},
                                      {"role": "user", "content": "\n\n".join(context)},
                                      {"role": "assistant", "content": "I have read the passage. What would you like to know?"}]
    for turn in (history or [])[-16:]:                       # the last turns are enough, and keep the cost low
        role = "assistant" if turn.get("role") == "assistant" else "user"
        content = str(turn.get("content", "")).strip()
        if content:
            messages.append({"role": role, "content": content[:6000]})
    messages.append({"role": "user", "content": message.strip()})
    return converse(client, messages, on_delta=on_delta, max_tokens=2048, temperature=0.3)


def explain_text(client: LLMClient, text: str, lang: Optional[str] = None,
                 on_delta: Optional[Delta] = None, context: Optional[str] = None) -> str:
    """
    A passage explained in plain words in `lang`: what it says, the jargon it
    uses and, for a formula, what every symbol stands for.
    """
    lang = lang or client.target_lang
    system = (
        f"You help a researcher read a scientific paper. Explain the selected passage in {lang}, "
        "for a reader who is not a specialist of this exact topic: first what it says in one or two plain "
        "sentences, then the technical terms it relies on. If the passage is or contains a formula, explain "
        "what each symbol stands for and what the formula computes. Be precise and brief (at most about 180 "
        "words). Light Markdown: short paragraphs, '- ' bullets, **bold** for the key terms; math written inline "
        "with Unicode symbols; no headings, no LaTeX."
        f" Write the whole answer in {lang}, even though the passage is in another language."
    )
    user = clean_selection(text)
    if context:
        user = f"Paper: {context}\n\nSelected passage:\n{user}"
    # Repeated last: models follow the language of the passage otherwise
    user += f"\n\n(Answer in {lang}.)"
    return chat(client, system, user, on_delta=on_delta, max_tokens=1200, temperature=0.2)


def summarize_text(client: LLMClient, text: str, lang: Optional[str] = None,
                   title: Optional[str] = None, on_delta: Optional[Delta] = None) -> str:
    """A section (or a whole paper) summarized in `lang` as 3 to 6 bullets."""
    lang = lang or client.target_lang
    system = (
        f"Summarize this part of a scientific paper in {lang} as 3 to 6 short '- ' bullets: the question, "
        "the method or argument, the key numbers and the conclusion when present. Keep technical terms "
        "precise, do not invent anything that is not in the text. No heading, no preamble."
        f" Write in {lang}, even though the paper is in another language."
    )
    body = clean_selection(text)[:MAX_DOCUMENT_CHARS]
    user = (f"Section: {title}\n\n{body}" if title else body) + f"\n\n(Answer in {lang}.)"
    return chat(client, system, user, on_delta=on_delta, max_tokens=1200, temperature=0.2)


def build_glossary(client: LLMClient, text: str, lang: Optional[str] = None,
                   max_terms: int = 30) -> List[Dict[str, str]]:
    """
    Key terms of a paper with ONE translation each, so the whole document uses
    the same wording. Returns [{"term", "translation", "note"}].
    """
    lang = lang or client.target_lang
    system = (
        f"Build the terminology glossary of this scientific paper for a translation into {lang}. Pick the "
        f"{max_terms} most important domain-specific terms, acronyms and multi-word expressions (not common "
        f"words). For each, give the standard {lang} equivalent used by specialists; keep acronyms and names "
        "that are not translated in the field as they are. Answer with JSON only: "
        '[{"term": "...", "translation": "...", "note": "short definition in ' + lang + '"}]'
    )
    raw = chat(client, system, clean_selection(text)[:120_000], max_tokens=4096, temperature=0.1)
    items = _json_from(raw)
    if isinstance(items, dict):
        items = items.get("terms") or items.get("glossary") or []
    out = []
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict) and str(it.get("term", "")).strip() and str(it.get("translation", "")).strip():
            out.append({"term": str(it["term"]).strip(), "translation": str(it["translation"]).strip(),
                        "note": str(it.get("note", "")).strip()})
    return out[:max_terms]


def glossary_to_rules(items: List[Dict[str, str]]) -> str:
    """Glossary entries as translation rules ("term -> translation" lines)."""
    return "\n".join(f"{it['term']} -> {it['translation']}" for it in items
                     if it.get("term") and it.get("translation"))


def rules_to_glossary(rules: str) -> List[Dict[str, str]]:
    """Inverse of glossary_to_rules (a user-edited glossary file)."""
    out = []
    for line in (rules or "").splitlines():
        if "->" in line:
            term, _, translation = line.partition("->")
            if term.strip() and translation.strip():
                out.append({"term": term.strip(), "translation": translation.strip(), "note": ""})
    return out


def ask_document(client: LLMClient, pages: List[str], question: str,
                 lang: Optional[str] = None) -> Dict[str, Any]:
    """
    Answers a question from the paper. Returns {"answer", "quotes": [{"page",
    "quote"}]}: quotes are copied verbatim from the paper (original language)
    with their 1-based page, so the reader can be taken to the exact passage.
    """
    lang = lang or client.target_lang
    numbered, size = [], 0
    for i, page in enumerate(pages):
        chunk = f"[page {i + 1}]\n{page.strip()}"
        if size + len(chunk) > MAX_DOCUMENT_CHARS:
            break
        numbered.append(chunk)
        size += len(chunk)
    system = (
        f"You answer questions about the scientific paper below, in {lang}, using ONLY what the paper says. "
        "If the paper does not answer, say so. Support the answer with 1 to 4 quotes copied WORD FOR WORD from "
        "the paper (same language and spelling as the paper, 5 to 25 consecutive words taken from a single "
        "line or sentence, no ellipsis) with the page number shown before them. Answer with JSON only: "
        '{"answer": "...", "quotes": [{"page": 3, "quote": "..."}]}'
        f" The answer is in {lang} even when the question or the paper is in another language; the quotes stay in "
        "the paper's language."
    )
    user = "PAPER\n" + "\n\n".join(numbered) + f"\n\nQUESTION\n{question.strip()}\n\n(Answer in {lang}.)"
    raw = chat(client, system, user, max_tokens=2048, temperature=0.1)
    try:
        data = _json_from(raw)
    except Exception:
        return {"answer": raw, "quotes": []}
    answer = str(data.get("answer", "")).strip() if isinstance(data, dict) else str(data)
    quotes = []
    for q in (data.get("quotes") or []) if isinstance(data, dict) else []:
        try:
            page = int(q.get("page"))
        except (TypeError, ValueError, AttributeError):
            continue
        text = str(q.get("quote", "")).strip().strip('"“”')
        if text and 1 <= page <= len(pages):
            # Keep only quotes really present on their page (no invented citation)
            if _normalize(text)[:40] in _normalize(pages[page - 1]):
                quotes.append({"page": page, "quote": text})
            else:
                found = next((i for i, p in enumerate(pages) if _normalize(text)[:40] in _normalize(p)), None)
                if found is not None:
                    quotes.append({"page": found + 1, "quote": text})
    return {"answer": answer, "quotes": quotes}


# ── Several documents (compare, synthesis, questions across papers) ─────────

MULTI_TASKS = ("compare", "synthesis", "ask")
# Total text sent for all the documents together (each gets an equal share)
MAX_MULTI_CHARS = 360_000


def _document_block(index: int, name: str, pages: List[str], budget: int) -> str:
    parts, size = [], 0
    for i, page in enumerate(pages):
        chunk = f"[doc {index} - page {i + 1}]\n{page.strip()}"
        if size + len(chunk) > budget:
            remaining = budget - size
            if remaining > 500:
                parts.append(chunk[:remaining] + " [...]")
            parts.append(f"[doc {index}: text cut after page {i + 1} of {len(pages)}]")
            break
        parts.append(chunk)
        size += len(chunk)
    return f"=== DOCUMENT {index}: {name} ===\n" + "\n\n".join(parts)


def multi_documents(client: LLMClient, docs: List[Dict[str, Any]], task: str, question: str = "",
                    lang: Optional[str] = None, on_delta: Optional[Delta] = None) -> str:
    """
    Works across several papers. docs: [{"name", "pages"}]. task:
      compare   -> what each paper does, where they agree and differ (table + text)
      synthesis -> one structured synthesis of all the papers (literature-review style)
      ask       -> answers `question` from all the papers, naming the paper and page
    Every claim names its document as [D1 p. 3]. Streams with on_delta.
    """
    if task not in MULTI_TASKS:
        raise ValueError(f"unknown task {task}")
    docs = [d for d in docs if any((p or "").strip() for p in d.get("pages") or [])]
    if not docs:
        raise ValueError("no readable text in these documents")
    lang = lang or client.target_lang
    share = MAX_MULTI_CHARS // len(docs)
    corpus = "\n\n".join(_document_block(i + 1, d.get("name") or f"Document {i + 1}", d["pages"], share)
                          for i, d in enumerate(docs))
    cite = ("Cite the source of every claim as [D1 p. 3] (document number, page). Use ONLY what the documents say; "
            "when they do not cover a point, say so. Markdown, no preamble.")
    if task == "compare":
        system = (f"You compare scientific or technical documents, in {lang}. Start with a short Markdown table, "
                  "one column per document, rows: goal or question, method or data, main results (with numbers), "
                  "limits. Then 'Agreements', 'Differences' and 'What to keep in mind' as short bullet lists. " + cite)
        user = corpus + f"\n\n(Compare these {len(docs)} documents. Answer in {lang}.)"
    elif task == "synthesis":
        system = (f"You write a synthesis of several documents, in {lang}, the way a literature review does: "
                  "a two or three sentence overview, then sections by theme (not by document) that combine what "
                  "the documents say, where they agree or disagree, and the open questions. " + cite)
        user = corpus + f"\n\n(Write the synthesis of these {len(docs)} documents. Answer in {lang}.)"
    else:
        if not (question or "").strip():
            raise ValueError("empty question")
        system = (f"You answer questions from the documents below, in {lang}. Say which document supports each point "
                  "and where they disagree. " + cite)
        user = corpus + f"\n\nQUESTION\n{question.strip()}\n\n(Answer in {lang}.)"
    return chat(client, system, user, on_delta=on_delta, max_tokens=3000, temperature=0.2)


def _normalize(text: str) -> str:
    """Comparison form: letters and digits only, lowercase (layout-proof)."""
    return re.sub(r"[^0-9a-z]+", "", clean_selection(text).lower())


# ── Document text ─────────────────────────────────────────────────────────────

def page_texts(pdf_path: str, password: Optional[str] = None) -> List[str]:
    """Plain text of every page (pypdf, fast, no layout engine)."""
    from pypdf import PdfReader
    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        reader.decrypt(password or "")
    out = []
    for page in reader.pages:
        try:
            out.append(page.extract_text() or "")
        except Exception:
            out.append("")
    return out
