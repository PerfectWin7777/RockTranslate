# Changelog

## 2.10.1 — 2026-12

### Fixes
- **Windows app: translation works again.** The 2.10 installer said that the `litellm` library was missing at the
  first translation. LiteLLM 1.114 loads part of itself by name when it starts, which the app builder could not see,
  so those files were left out of the installer. The installer now bundles all of LiteLLM. The `pip` package was not
  affected.
- When the translation library cannot load, the message now gives the real cause instead of asking to install it.

### Improvements
- **Ribbon in colour.** Each ribbon icon takes the colour of its kind of command (open, translate, export, annotate,
  assistant, view, settings), lighter on the dark theme; big buttons sit on a soft tile of their colour.
- **Lower tab bar.** The bar with Fichier, Accueil, Traduire, Annoter… is 32 px high instead of 40.
- **Right click on a page:** translate this page, this page and the next, this page and the previous one, from this
  page to the end, choose the pages, translate this page again, and read it with the OCR when it is scanned. The
  "Translate this page" entry, missing since 2.10, is back.

### Checks
- Every Windows build now starts the compiled app in a self-test before it can be released: it loads the translation
  library, translates through a local test server, and reads a page with the offline OCR.

## 2.10 — 2026-12

### New
- **Office-style interface.** The menus now sit in the title bar, next to minimise and close, above a ribbon of tabs
  (File, Home, Annotate, Tools…). Every former "coming soon" button is now a real command, and each button's tooltip
  shows its keyboard shortcut. The opening screen is the File tab: recent documents as cards, the engine and the
  shortcuts on the side.
- **A full PDF reader.** Print, page thumbnails, annotations (highlights, notes and shapes: rectangles, circles,
  lines) saved into the PDF, document tabs with Ctrl+Tab, Ctrl+Shift+Tab and Ctrl+W, and a "Save changes?" question
  before leaving a document with unsaved annotations.
- **Scanned pages (OCR).** Scanned pages get an invisible text layer and are translated over the scan, read either by
  your AI key or offline by a model you download once, by size: Light, Balanced or Precise.
- **Area capture.** Drag over a region to capture it, or click a page to capture it whole.

### Improvements
- **Faster conversion.** PDFs are converted in up to 4 page ranges in parallel, then merged, and the step that
  prepares the converted pages for translation is about 3 times faster.
- **Tables.** Cells are translated whole, columns stay in place, short cell text stays ragged, unit symbols stay
  glued to their cell, and sideways tables translate every word and keep two-line cells whole.
- **Chinese and Japanese** translations wrap across the paragraph's lines. Formulas and titles render correctly.
- New README and site demos: a geology paper (English to French) and a rotated German table.

### Security
- **pdf.js 6.5.438** replaces 3.11.174, which was exposed to CVE-2024-4367 (code run from a crafted PDF).

### Fixes
- The title bar shows the RockTranslate logo.
- "System & cache" and "Reset all" are back in the Tools tab.

## 2.0.8.1 — 2026-11

### Improvements
- **Faster start.** The LLM library (about 2 s to load) is now loaded on first use and warmed in the background once
  the window is shown: the splash screen appears about 2 seconds sooner, and the splash minimum is 0.6 s instead of 1.5 s.
- **Larger app icon.** The tile now fills the icon and the "RT" letters cover about twice the area, so the icon reads
  well on the desktop, the taskbar and the title bar (16 to 256 px). Rebuilt by `dev_tools/gen_app_icon.py`.

## 2.0.8 — 2026-11

### New
- **Open a PDF from anything you copied.** The home field takes a web link with or without `https://`, a bare arXiv
  id (`1706.03762`), a local path with or without quotes (Explorer's "Copy as path") or a `file://` URI. **Ctrl+V
  anywhere** (outside a text field), or the new "Paste & open" button, opens the PDF that was copied: a PDF file copied
  in the Explorer/Finder (Ctrl+C on the file), its path, or a link.
- **Chat about a passage ("Discuter", Ctrl+L).** Next to Translate and Explain, the bubble now holds a conversation
  about the selected passage: "what does this mean?", "explain it with an example", "solve this exercise step by step"…
  Answers stream, are grounded in the passage and its page (and say when they add general knowledge), follow the
  language you write in, and the thread is kept per passage. One-click suggestions start it.
- **Voice.** The bubble reads its answer aloud (speaker button, system voices, offline, in the answer's language).
  In "Discuter", the microphone button dictates the question: the recording is transcribed by your Gemini, OpenAI
  or Groq key and added to the message box, ready to send.
- **Translations in the bubble keep the layout of the passage**: paragraphs, bullet and numbered items with their own
  markers, headings, subscripts and superscripts are rebuilt from the page and kept in the translation.
- **Highlights in the translated pane, and into the PDF.** A highlight made on the original now also shows on the same
  passage of the translation. Tools > "Export highlights into the PDF" writes them as real highlight annotations (notes
  as comments) in a copy of the PDF, readable in Acrobat, Edge, Zotero… Highlights follow the page rotation.
- **Translation memory export (TMX).** Tools > "Export translation memory" saves every translated paragraph with its
  source for CAT tools (Trados, memoQ, OmegaT…); also `rocktranslate paper.pdf -f pdf,tmx` and `Document.to_tmx()`.
- **Icons everywhere**: menus, toolbar, selection toolbar, bubble, right-click menu, side panel tabs and home screen
  use one consistent icon set (Lucide, embedded: works offline).
- **The translation bubble reopens where you put it.** Move it once to uncover the text: the next selections open it
  at the same place (kept on screen). Double-click its header to put it back next to the selection.

### Fixes
- **Fresh `pip install` translates again with the default model.** Recent LiteLLM releases (1.11x) reject the
  `temperature` parameter for the Gemini 3.5 family instead of ignoring it, so every request of a new install failed
  (translation and reading assistant). Unsupported parameters are now dropped (`litellm.drop_params`).

## 2.0.7 — 2026-11

### New
- **Quick actions toolbar** in the free right side of the menu bar: open, export, side-by-side export · translate /
  stop, translate the current page, specific pages, continuous translation · original / both / translation views ·
  **rotate ↺ ↻ by 90°** (both panes; for papers with sideways pages) and zoom · night reading, side panel, search,
  questions, snapshot, all commands. Toggles show their state; on narrow windows the least used groups hide.

### Fixes
- **Switching the target language restores the original text exactly.** The translation of each paragraph was kept
  for font-load relayouts and never forgotten on a reset: a font loading later (e.g. for the accents of the new
  language) wrote the previous translation back, on a geometry measured mid-way (scattered, glued or over-spaced
  blocks). A reset now forgets it, and relayouts only touch paragraphs still shown translated.
- **Narrow side captions are translated as one paragraph.** A ragged-right caption beside a figure was split into one
  segment per line ("caractéris-" / "tiques"), then squeezed to 63 %. A word split by a hyphen at a line end now always
  continues the paragraph; in such flowing text only a sentence end closes it. Hyphen splits inside colored text
  ("behav-" + "ioral") are joined too.
- **Sideways tables are translated.** A table printed sideways (rotated 90°) lost its rows, and its headers came out
  horizontal and three times too large: the rotation matrix of these lines was read as a zero scale, and laying out a
  translated neighbour line reset the transform of every line of the page. Rotated lines are now segmented and
  regrouped into paragraphs in their own frame, translated, and keep their rotation; each cell of a sideways row keeps
  its own column. Untranslated lines are only measured, never transformed. Rows of sideways single words (figure axis
  labels, e.g. attention maps) are left as drawn.
- **"Reset and translate again" really translates again**: the pages were restored from the saved translations of the
  previous run. Switching the target language still keeps the saved translations.

## 2.0.6 — 2026-11

### A PDF reader that understands the paper (new)
- **Selection bubble**: select a passage, read its translation or a plain explanation streamed in a bubble (~1 s to the first
  words); clean copy, copy with citation, highlight; the same actions in a right-click menu.
- **Link previews**: hover a citation, figure, table or equation link to see its target; "go there", DOI, "open & translate"
  for arXiv references.
- **Side panel**: contents (bookmarks, or detected headings) with per-section summaries, bilingual search, questions answered
  with verbatim quotes that open the exact passage, notes exported as Markdown, paper glossary applied to the translations.
- **Comfort**: continuous translation of the pages being read, resume at the last page, night reading (figures intact),
  hold Alt for the original, document tabs, command palette (Ctrl+K), snapshot of an area or a page to the clipboard.
- **Exports**: bilingual side-by-side PDF.
- **Reading comfort**: answers rendered as Markdown (bubble, summaries, questions) and always in the reading language;
  collapsible contents and summaries; document tabs shown from the first PDF, a PDF dropped on a pane opens in a new tab;
  the copied snapshot appears as a thumbnail; download progress when opening a link; estimated time left while the PDF
  export is written (learned from the previous exports).
- **Default reader**: open a PDF passed on the command line, single instance, "Open with RockTranslate" and an optional
  default-app task in the installer.
- **Figures as images in extraction**: every captioned figure (pictures and vector plots) is rendered as PNG, written
  beside the Markdown/JSON and linked (`![Figure 1](paper_images/page003_figure1.png)`); `Image` elements with
  `image_path` in JSON. On by default; `images=False` / `--no-images` turns it off.
- **Python API / CLI**: `translate_text`, `explain`, `summarize`, `glossary`, `ask`, `side_by_side`, `Document.toc()`;
  `rocktranslate ask | summarize | glossary | explain`, `--side-by-side`, `--glossary`, `--auto-glossary`.

### Fixes and improvements
- **Open a PDF from a link** (GUI field on the home screen, CLI, Python API); arXiv `/abs/` pages are resolved to their PDF.
- **Option to leave the references untranslated** (Preferences > Translation, CLI `--skip-references`, API `translate_references=False`).
- **Default model: Gemini 3.5 Flash-Lite** (`gemini/gemini-3.5-flash-lite`).
- **Layout**: lines broken by inline math (subscripts such as v<sub>l0</sub>, "CO<sub>2</sub>"), list items with a hanging indent and
  sentence double spaces are now kept in one paragraph: no more tiny or overlapping fragments. Lone lines may use the free
  room on their right instead of shrinking. "positionwise" style hyphen losses and the LaTeX "7→" arrow are fixed.
- **Progress**: the page counter now reaches the total (it followed the last batch received), and the PDF export shows the
  pages being prepared, then the printing step.
- Startup no longer opens, at times, without the saved API keys and recent files (UI read the settings before the bridge was ready).

## 2.0.5 — 2026-11

### Structured extraction (new)
- `rocktranslate.extract(pdf)`: typed, positioned elements (titles, sections with depth, paragraphs, lists,
  tables with cells, captions, formulas, footnotes, references, headers/footers), JSON (Unstructured-compatible),
  Markdown, RAG chunks, search and highlight in the original PDF. Local, free, no API key.
- `rocktranslate.translate(pdf, lang)`: the same Document with every element's aligned translation;
  bilingual Markdown. CLI: `rocktranslate extract`, `--format pdf,json,md,chunks`, `--bilingual`.

### Translation quality & layout
- **Paragraph-level translation with justified reflow**: lines are regrouped into paragraphs from the page geometry, translated as whole sentences, then redistributed over the original lines with one uniform scale per paragraph, justified when the original was. Footnote markers, sub/superscripts and inline fragments are kept inside their paragraph.
- Justified (LaTeX / publisher) word spacing is no longer mistaken for table columns; tables are preserved.
- Fixed blank pages after every page on A4 publisher PDFs, per-page paper sizes (mixed portrait/landscape), names glued together ("KaimingHe"), mixed fonts inside a translated line, glyph corruption of Icelandic text and fractions.

### Speed & cost
- The layout is prepared in the background as soon as a PDF opens: the first translation starts instantly.
- Exact line geometry with the installed Edge/Chrome (DevTools protocol), no extra download needed.
- Windows: pdf2htmlEX 0.18.8 compiled natively for Windows x64 (replaces the 32-bit 0.14.6 build from 2015):
  1.4–2.5x faster conversions, no 32-bit memory limit, fixes of the 0.18 series.
- Concurrent requests (4 by default), source-text context so batches are independent.
- Hidden reasoning disabled for DeepSeek (≈5× faster, ≈4× cheaper, same quality).
- Real backoff on rate limits, request timeouts, omitted segments re-requested, hallucinated ids dropped.
- Translations cached and restored per document, model and language: nothing is paid twice.

### Reliability & security
- Hardened local file server (session token, allow-list, host check, no wildcard CORS).
- LLM output can no longer inject HTML/JS into the workspace.
- Copy-restricted PDFs open; password-protected PDFs ask for their password.
- Stop → Start can no longer resurrect a cancelled run or freeze the UI.
- `pip install "rocktranslate[gui]"` now ships the interface, PDF.js and fonts (they were missing from the wheel).
- pdf2htmlEX on Linux works without FUSE; engines are downloaded to the user folder; PDF printing falls back to a pinned `chrome-headless-shell` when the system browser fails.

### Interface
- Light / dark / system themes (Ctrl/⌘+Shift+D), redesigned menus, status bar, progress panel and dialogs.
- Unified Settings window (Ctrl/⌘+,) with auto-save, explanations, cache management and usage statistics.
- Live elapsed / remaining time, tokens and estimated cost; end-of-run summary.

### CLI & library
- Shared headless pipeline; `--pages`, `--parallel`, `--password`, `--keep-html`, `--base-url`; `rocktranslate doctor`.
- `RockTranslator.translate_document()` returns a detailed report (tokens, cost, time, failures).
