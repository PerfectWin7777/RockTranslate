
# <img src="docs/assets/rocktranslate_icon.png" width="48" align="center" alt="RockTranslate Icon" /> RockTranslate

<p align="center">
  <img src="docs/assets/rocktranslate_logo.png" width="480" alt="RockTranslate Logo" />
</p>

<p align="center">
  <strong>High-Fidelity AI Layout-Preserved PDF Translator</strong>
</p>

<p align="center">
  🌐 <a href="https://perfectwin7777.github.io/RockTranslate/"><strong>Website</strong></a> · 📖 <a href="https://perfectwin7777.github.io/RockTranslate/documentation.html"><strong>Documentation</strong></a> · 🐍 <a href="https://pypi.org/project/rocktranslate/"><strong>PyPI</strong></a>
</p>

<p align="center">
  <!-- High-visibility dynamic download badge -->
  <a href="https://github.com/PerfectWin7777/RockTranslate/releases/download/v2.0.8.1/RockTranslate_Setup_v2.0.8.1.exe">
    <img src="https://img.shields.io/badge/Download-Windows%20GUI%20Installer%20v2.0.8.1-blue?style=for-the-badge&logo=windows&logoColor=white" alt="Download Windows GUI Installer" />
  </a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="MIT License" />
  <img src="https://img.shields.io/badge/Python-3.9+-green.svg" alt="Python 3.9+" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg" alt="Supported Platforms" />
</p>

---

### 📥 [Click here to download the standalone Windows Desktop GUI Installer v2.0.8.1 (.exe)](https://github.com/PerfectWin7777/RockTranslate/releases/download/v2.0.8.1/RockTranslate_Setup_v2.0.8.1.exe)

> **In one sentence:** RockTranslate translates scientific PDFs with AI while keeping the exact layout (equations, columns, tables and figures stay in place). It is also a reader that explains the paper, and an extractor that turns PDFs into JSON/Markdown for RAG. Free, open source (MIT), runs locally with Ollama or with your own API key.

**Quick start:** `pip install "rocktranslate[gui]"` then `rocktranslate-gui`, or the Windows installer above. *(Windows may show "Windows protected your PC" because the installer is not code-signed yet: click **More info → Run anyway**.)* · [Code signing policy](CODE_SIGNING_POLICY.md)

<details>
<summary><strong>📑 Table of contents</strong></summary>

1. [Introduction & Origin Story](#1-introduction--origin-story)
2. [Key Features](#2-key-features)
3. [Installation](#3-installation)
4. [Visual Demonstration (Before & After)](#4-visual-demonstration-before--after)
5. [The Four Ways to Use RockTranslate](#5-the-four-ways-to-use-rocktranslate) — GUI, CLI, Python API, structured extraction, reading assistant, AI agent skills
6. [Known Limitations & Roadmap](#6-known-limitations--roadmap-todo)
7. [Contributing & Community Support](#7-contributing--community-support)
8. [Acknowledgements & Credits](#8-acknowledgements--credits)

</details>

---

## 1. Introduction & Origin Story

> *"RockTranslate breaks the limits of traditional PDF translation. By combining advanced LLMs with high-fidelity geometric DOM mapping, it reconstructs complex scientific papers from publishers like Elsevier and Springer into completely native, translated PDFs."*

### Our Story: Bridging the Academic Inequality Gap

Scientific and academic research is a global endeavor, yet the vast majority of high-impact literature is published in English. For students and researchers in developing nations, particularly in Africa and Cameroon, accessing, translating, and fully understanding these highly complex documents poses a massive challenge [1]. 

Traditional translation tools are either:
1.  **Prohibitively expensive** or heavily restricted by paid subscription tiers (e.g., DeepL, Google Translate).
2.  **Lacking visual layout preservation** (e.g., standard text extractors, legacy translation proxies), disrupting complex formulas, double-column structures, and tabular alignments [2].

**RockTranslate** was born out of academic necessity, created by students facing these exact barriers. It is designed to be a fully accessible, local-first, high-fidelity alternative that allows any researcher, anywhere, to translate academic PDFs without losing their original layout—empowering global education without financial borders [1].

---

## 2. Key Features

RockTranslate is a desktop application designed for translating scientific, technical, and academic PDF documents while preserving their original structure, formatting, figures, tables, and visual layout.

Built with a local-first architecture, RockTranslate prioritizes performance, reliability, and user control. The application combines advanced document analysis, intelligent translation workflows, and high-fidelity PDF reconstruction to deliver professional-quality results.

*   **Layout-Preserved PDF Translation:** Retains the exact geometry, columns, margins, and alignment of the original document [2].
*   **Paragraph-Level Translation with Justified Reflow (new in 2.0.5):** Lines are regrouped into real paragraphs, translated as whole sentences, then reflowed into the original line boxes with one uniform scale per paragraph — justified when the source was justified, like professional document translators.
*   **Protected PDFs:** Copy-restricted publisher PDFs open normally; password-protected PDFs prompt for their password (kept in memory only).
*   **Scientific and Technical Document Support:** Specially designed to handle mathematical formulas, indices, equations, and proper academic nomenclature.
*   **High-Fidelity PDF Reconstruction:** Preserves figures, images, and tables in their original spatial coordinates.
*   **Fast & Economical:** Concurrent LLM requests (4 by default), hidden-reasoning disabled where supported (≈5× faster, ≈4× cheaper on DeepSeek), and a translation cache: nothing is ever paid twice for the same text.
*   **Transparent Usage:** Live elapsed time, remaining time, tokens and estimated cost during each run, plus cumulative statistics per model.
*   **Original Text on Hover:** Hover a translated paragraph to read the original in a bubble (toggle in Settings; Ctrl + hover always works).
*   **Structured Extraction & Aligned Translation (new in 2.0.5):** `rocktranslate.extract()` turns a PDF into typed, positioned elements (sections, paragraphs, tables cell by cell, captions, formulas…) as JSON, Markdown or RAG chunks — and `rocktranslate.translate()` attaches each element's translation. Search a passage and highlight it in the original PDF. [See real outputs →](#d-structured-extraction--aligned-translation-new-in-205)
*   **Native pdf2htmlEX 0.18.8 on Windows (new in 2.0.5):** The first public native 64-bit Windows build of pdf2htmlEX 0.18.8 — built by our CI from source ([build recipe](tools/pdf2htmlex-windows), [engine release](https://github.com/PerfectWin7777/RockTranslate/releases/tag/engine-pdf2htmlex-0.18.8.rc1-win64)) — 1.4–2.5× faster than the old 32-bit 0.14.6 and free of its 2 GB memory limit.
*   **Synchronized Side-by-Side View:** Original PDF on the left; on the right, the reconstructed layout, prepared in the background as soon as the PDF opens (no AI, no cost), so translation starts instantly. Same zoom and synchronized scrolling; a collapsible progress panel shows pages, segments, time, tokens and cost.
*   **Exact Layout Measurement with Your Browser:** Paragraph geometry is measured with the installed Edge or Chrome (driven through the DevTools protocol), or with a small headless engine fetched in the background — nothing to install by hand.
*   **Light & Dark Themes:** A native-feeling interface (light, dark or follow the system) with a unified Settings window (Ctrl/⌘+,).
*   **Lightweight and Responsive User Experience:** Optimized loading speeds and visual feedback indicators.
*   **Privacy-Conscious Workflow:** Supports offline and local-first execution via local LLMs (Ollama) to guarantee complete data privacy.
*   **Open-Source and Community-Driven:** Built entirely on open-source foundations, giving control back to the scientific community.

### 🆕 Latest additions

*   **New in 2.0.8 — talk with the paper:** next to Translate and Explain, **Discuter** (Ctrl+L) is a conversation about the passage you selected ("explain it with an example", "solve this exercise step by step"), grounded in its page; ask by **voice** and hear answers **read aloud**. Translations in the bubble keep the passage's layout (paragraphs, lists, subscripts). Open a PDF from **anything you copied** (Ctrl+V: a file copied in the Explorer, a path, a link, an arXiv id), **highlights** shown on the translation and exported **into the PDF**, **TMX** translation memory, icons everywhere. [Full list →](CHANGELOG.md)
*   **New in 2.0.7 — sideways tables, rotation and a toolbar:** tables printed sideways (rotated 90°) are now translated in place and keep their rotation, each cell in its column; a **quick actions toolbar** in the menu bar (translate the page, views, night, search, questions, snapshot…) with **rotate ↺ ↻ by 90°** for both panes, to read sideways pages comfortably. Also: narrow side captions are translated as one paragraph, switching the target language restores the original text exactly, and "reset and translate again" really translates again. [Full list →](CHANGELOG.md)
*   **A PDF reader that understands the paper (new in 2.0.6):** select 4 lines and read their translation or a plain explanation in a bubble within ~2 s; hover a citation, figure or equation to preview it; ask the paper a question and land on the exact passage; summaries per section, paper glossary, notes, night reading, tabs, command palette. [See it →](#e-read-with-rocktranslate-new-in-206)

---


## 3. Installation

Choose the installation method that best suits your requirements:

### A. Package Installation (via pip)
RockTranslate is officially published on PyPI. You can install the core lightweight library (CLI & API only) or include full desktop GUI support:

**For CLI & Programmatic API only (Lightweight, No GUI):**
```bash
pip install rocktranslate
```
**For the full Desktop Graphical User Interface (GUI):**
```bash
pip install "rocktranslate[gui]"
```

### B. Development Installation (via Git)
For the most up-to-date features, or to run the application directly from source:
```bash
# Clone the repository
git clone https://github.com/PerfectWin7777/RockTranslate.git
cd RockTranslate

# Install dependencies and the package in editable mode
pip install -e .
```

### C. Direct Remote Install
You can also install the development version directly from GitHub without cloning the repository manually:
```bash
pip install git+https://github.com/PerfectWin7777/RockTranslate.git
```

---

## 4. Visual Demonstration (Before & After)

### Real-Time Application Lifecycle
*The following animation demonstrates opening, rendering, and translating a multi-column paper dynamically:*

<p align="center">
  <img src="docs/assets/readme_animation.gif" width="800" alt="RockTranslate Application Demo" />
</p>

### Translated in place, then zoomed in (new demo)
*A geology paper: the original in English, both views, the translation rebuilt paragraph by paragraph, then a zoom where the English text turns into French at the same place. The full 3-minute video (French, Spanish and German, tables, equations and the reading assistant) is on the [website](https://perfectwin7777.github.io/RockTranslate/#demo-papers) and [here as MP4](docs/assets/web/demo_papers.mp4).*

<p align="center">
  <img src="docs/assets/readme_demo_zoom.gif" width="800" alt="RockTranslate translating a geology paper into French, then zooming on the translated paragraphs" />
</p>

---

### 🔬 1. English to Spanish (Elsevier Double-Column Layout)
*Demonstrating perfect preservation of multi-column text flow, publisher headers, and author blocks.*

![English to Spanish Comparison](docs/assets/readme_comparison_en_to_spa.png)

*The original Elsevier double-column layout is fully retained with zero text-overlapping or margin drift.*

---

### 🧠 2. English to French (Attention Is All You Need — Abstract & Title)
*Demonstrating precise preservation of scientific structures, titles, and mathematical equations.*

![English to French Comparison](docs/assets/readme_comparison_en_to_fr.png)

*Mathematical formulas, paragraph flows, and proper academic register remain completely intact.*

---

### 🌸 3. English to Japanese (Attention Is All You Need — Paragraph Flow)
*Demonstrating robust handling of double-byte CJK characters without vertical line collapses or overlapping.*

![English to Japanese Comparison](docs/assets/readme_comparison_en_to_jn.png)

*Japanese Kanji and Kana characters are rendered cleanly with proportional horizontal scaling.*

---

### 🌸 4. English to German (Elsevier Double-Column Layout— Paragraph Flow and Table)
*Demonstrating robust preservation of tables and math formulas in a double-column layout..*

![English to German Comparison](docs/assets/readme_comparison_en_to_ge.png)

*Clarity of paragraphs, tables and styles, preservation of mathematical formulas.*

---

### 🪨 5. English to French (Geological Magazine — Equations, Matrix and Table)
*Demonstrating a dense two-column geology page: numbered equations, a pairwise comparison matrix, inline math and a shaded table, all kept in place.*

![English to French Geology Comparison](docs/assets/readme_comparison_en_to_fr_geology.png)

*Equations, equation numbers and the matrix stay untouched while the prose and the table are translated. Page 8 of Wabo Defo PL, Nsangou Ngapna M, Balla Ateba MC and Owona S, "Integration of the relative active tectonic index and analytic hierarchy process for assessing active deformation in the Bafoussam–Mamfe region (West Cameroon)", Geological Magazine, Cambridge University Press, [doi:10.1017/S0016756826100880](https://doi.org/10.1017/S0016756826100880), © The Author(s) 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Shown translated into French by RockTranslate.*

---

### 🪨 6. English to German (Geological Journal — Rotated Data Table)
*Demonstrating a table printed sideways on a portrait page: the page orientation is detected, every cell is translated in its own rotated frame, and two-line cells stay whole.*

![English to German Rotated Geology Table Comparison](docs/assets/readme_comparison_en_to_ge_geology_rotated_table.png)

*Headers, site names, lithologies and landslide types are translated into German while the page keeps its sideways layout; coordinates and values stay exactly in their columns. Page 11 of Zangmene FL, Owona S, Nsangou Ngapna M, Balla Ateba MC and Kagou Dongmo A, "Geotechnical and Geological Characterization of Landslides in the Bafoussam–Dschang Region, Western Cameroon", Geological Journal, [doi:10.1002/gj.70559](https://doi.org/10.1002/gj.70559), © 2026 John Wiley & Sons Ltd. Shown translated into German by RockTranslate.*

---

## 5. The Four Ways to Use RockTranslate

RockTranslate provides four entry points to support any workflow: the desktop GUI, the CLI, the Python API, and structured extraction (§5.D):

### A. Graphical User Interface (GUI)
A responsive desktop application featuring:
*   Synchronized dual-pane viewports (Original PDF vs. Live Translated HTML) [2].
*   Real-time zoom sliders and page navigation.
*   Visual shimmer skeleton loaders and real-time status bars [1, 2].
*   A full reading assistant (selection bubble, link previews, contents, questions, notes, glossary): see §5.E.

### 📥 [Click here to download the standalone Windows Desktop GUI Installer v2.0.8.1 (.exe)](https://github.com/PerfectWin7777/RockTranslate/releases/download/v2.0.8.1/RockTranslate_Setup_v2.0.8.1.exe)

### B. Command-Line Interface (CLI)
A lightweight execution engine that can be run globally from the terminal once installed [3].

#### Usage Examples:
1.  **Translate to French with the model saved in the GUI (or the default):**
    ```bash
    rocktranslate paper.pdf -l French
    ```
2.  **Translate only some pages (only those pages are converted):**
    ```bash
    rocktranslate paper.pdf -l Spanish --pages "1-3, 7" -o paper_es.pdf
    ```
3.  **Use DeepSeek, OpenAI, Gemini… (LiteLLM model routes):**
    ```bash
    export DEEPSEEK_API_KEY=sk-...
    rocktranslate paper.pdf -m deepseek/deepseek-flash -l German --parallel 6
    ```
4.  **Fully local translation with Ollama (no API key):**
    ```bash
    rocktranslate paper.pdf -m ollama/llama4 --base-url http://localhost:11434
    ```
5.  **Straight from a link (arXiv `/abs/` pages work), keeping the bibliography in English:**
    ```bash
    rocktranslate https://arxiv.org/abs/2109.03697 -l French -p 1-5 --skip-references
    ```
6.  **Password-protected PDF:**
    ```bash
    rocktranslate locked.pdf --password "secret"
    ```
7.  **Bilingual study copy (original page | translated page) and a paper glossary:**
    ```bash
    rocktranslate glossary paper.pdf -l French -o terms.txt     # key terms, one translation each
    rocktranslate paper.pdf -l French --glossary terms.txt --side-by-side paper_bilingual.pdf
    ```
8.  **Read faster: ask, summarize, explain (answers in your language):**
    ```bash
    rocktranslate ask paper.pdf "Which dataset is used, and how big is it?" -l French
    rocktranslate summarize paper.pdf --section 3.2 -l French
    rocktranslate explain "softmax(QK^T / sqrt(d_k)) V" -l French
    ```
9.  **Check the environment (pdf2htmlEX, PDF engine, API keys):**
    ```bash
    rocktranslate doctor
    ```

Each run ends with a summary (segments, time, tokens, estimated cost). Exit code `0` = success, `2` = partial result (some batches failed, the PDF was still produced), `1` = failure.

**No browser to install manually:** RockTranslate prints PDFs with an installed Chrome / Edge / Chromium / Brave, and otherwise downloads a pinned `chrome-headless-shell` into your user folder (never into `site-packages`). On Windows, the pdf2htmlEX engine (native x64 build of 0.18.8) is downloaded on first use when it is not bundled. On Linux, the official pdf2htmlEX AppImage is extracted automatically — no FUSE required (Docker, WSL, Ubuntu 22.04+). Override with `ROCKTRANSLATE_BROWSER=/path/to/chrome` if needed.

---

### 💡 Dynamic Model Routing & Frontier Models Guidance

#### 1. Model Naming Convention (LiteLLM Integration)
RockTranslate inherits its entire model routing architecture directly from **LiteLLM**. All model identifiers passed through the `-m / --model` CLI flag (or through the API) must strictly follow the standard `provider/model_name` syntax. 

Both the provider prefix and the model name must match the exact naming conventions defined in the [LiteLLM Supported Providers & Models Documentation](https://docs.litellm.ai/docs/providers).

#### 2. Why Frontier Models are Essential for Perfect Visual Layouts
While local or lightweight models function perfectly, we highly recommend using advanced **frontier models**—such as **Gemini 3.8 Flash**, **GPT-5.6 Terra**, **Claude 5 Sonnet**, **DeepSeek V4**, **Llama 4**, or **Kimi K2.6**—for complex scientific papers. 

*   **Instruction-Following & Tag Integrity:** Frontier models possess superior reasoning capabilities. They strictly preserve nested XML style tags (like `<color_HEX>`) and structural JSON mapping arrays, allowing the renderer to position text segments with pixel-perfect accuracy.
*   **Academic Register & Context:** They avoid literal, broken word-by-word translations of fragmented segments. Instead, they understand the global paragraph context, translating complex double-column academic layouts into natural scientific prose.


### C. API Developer Library
Integrate layout-preserved document translation directly into your Python scripts or data pipelines.

#### Programmatic Integration:
```python
from rocktranslate import RockTranslator

rt = RockTranslator(
    model="deepseek/deepseek-flash",   # any LiteLLM route: gemini/..., openai/..., ollama/...
    target_lang="French",              # API key read from DEEPSEEK_API_KEY (or pass api_key=...)
    parallel=4,                        # concurrent requests
    temperature=0.3,                   # faithful translation
)

report = rt.translate_document("paper.pdf", "paper_fr.pdf", pages="1-5")
print(report.success, report.output_path)
print(f"{report.segments_translated} segments in {report.seconds:.0f}s, "
      f"{report.prompt_tokens + report.completion_tokens} tokens, ~${report.cost_usd:.3f}")

# Backward-compatible boolean API
ok = rt.translate("paper.pdf")
```

The library never reads hidden GUI settings for what you pass explicitly (model, key, temperature, retries), and caches translations by document content: re-running the same document is free.

### D. Structured Extraction & Aligned Translation (new in 2.0.5)

RockTranslate also turns a PDF into **typed, positioned elements** — the schema popularized by [Unstructured](https://docs.unstructured.io) — and, unlike layout-only extractors, every element can carry its **aligned translation**. Local and free for extraction (no API key); translation uses your own LLM key, or a local Ollama model.

#### 🔎 See it on real papers (outputs below are unedited)

**1 · Tables rebuilt cell by cell.** Input: a table from an open-access scientific paper (geology).

<p align="center"><img src="docs/assets/readme_extract_table_input.png" alt="Source table in the PDF" width="90%"></p>

**▶ Command**

```bash
rocktranslate extract paper.pdf -p 11 -f md,json
```

```python
import rocktranslate
table = rocktranslate.extract("paper.pdf", pages="11").tables[0].table
```

**⬇ Result** — Markdown (first rows):

```markdown
| 1 | 1.02 | 0.02 | 1.07 | 12.74 | 0.20 | 1.90 | 0.44 | 48.17 | 0.39 | 0.31 |
| 2 | 0.80 | 0.01 | 1.33 | 2.42 | 0.20 | 1.79 | 0.29 | −21.74 | 0.18 | 0.26 |
| 3 | 0.44 | 0.01 | 5.63 | 3.88 | 0.39 | 2.37 | 0.47 | 9.95 | 0.25 | 0.06 |
| 4 | 0.72 | 0.02 | 1.75 | 22.14 | 0.33 | 0.37 | 0.18 | 66.71 | 0.53 | 0.23 |
| 5 | 0.77 | 0.01 | 1.75 | 26.98 | 0.34 | 1.27 | 0.38 | 12.88 | 0.20 | 0.09 |
```

…all 45 rows, every value in its column. The same table in the JSON file, with its page and its box in PDF points:

```json
{
  "type": "Table",
  "element_id": "48bf2b723bd45202892c544214d92c4c",
  "text": "Geomorphic indices | Parameters of the normalised profiles\nRe | Rr | Bs | A\nTTSF | Vf | HI...",
  "metadata": {
    "page_number": 11,
    "coordinates": { "points": [[50.0, 97.12], [50.0, 747.27], [546.89, 747.27], [546.89, 97.12]],
                     "system": "PDFPoints", "origin": "top-left" },
    "text_as_html": "<table><tr><td>1</td><td>1.02</td>…</table>"
  }
}
```

**2 · The document's real structure.** Input: page 3 of *Attention Is All You Need* (arXiv:1706.03762).

<p align="center"><img src="docs/assets/site_headings_input.png" alt="Page 3 of the paper with sections 3.1 and 3.2" width="75%"></p>

**▶ Command**

```bash
rocktranslate extract attention.pdf -p 3 -f md
```

```python
import rocktranslate
print(rocktranslate.extract("attention.pdf", pages="3").to_markdown())
```

**⬇ Result** — the same passage, unedited:

```markdown
### 3.1 Encoder and Decoder Stacks

Encoder: The encoder is composed of a stack of N = 6 identical layers. Each layer has two sub-layers. The ﬁrst is a multi-head self-attention mechanism, and the second is a simple, positionwise fully connected feed-forward network. We employ a residual connection [ 11] around each of the two sub-layers, followed by layer normalization [ 1]. That is, the output of each sub-layer is LayerNorm(x + Sublayer(x)), where Sublayer(x) is the function implemented by the sub-layer itself. To facilitate these residual connections, all sub-layers in the model, as well as the embedding layers, produce outputs of dimension d<sub>model</sub> = 512.

Decoder: The decoder is also composed of a stack of N = 6 identical layers. In addition to the two sub-layers in each encoder layer, the decoder inserts a third sub-layer, which performs multi-head attention over the output of the encoder stack. Similar to the encoder, we employ residual connections around each of the sub-layers, followed by layer normalization. We also modify the self-attention sub-layer in the decoder stack to prevent positions from attending to subsequent positions. This masking, combined with fact that the output embeddings are offset by one position, ensures that the predictions for position i can depend only on the known outputs at positions less than i.

### 3.2 Attention

An attention function can be described as mapping a query and a set of key-value pairs to an output, where the query, keys, values, and output are all vectors. The output is computed as a weighted sum
```

And the outline of the whole paper (`rocktranslate extract attention.pdf -f md`), headings with their real depth:

```markdown
# Attention Is All You Need
## Abstract
## 1 Introduction
## 2 Background
## 3 Model Architecture
### 3.1 Encoder and Decoder Stacks
### 3.2 Attention
#### 3.2.1 Scaled Dot-Product Attention
#### 3.2.2 Multi-Head Attention
### 3.3 Position-wise Feed-Forward Networks
## 4 Why Self-Attention
…
```

Author marks stay attached (`Ashish Vaswani<sup>∗</sup>`), footnotes are typed `Footnote`, the rotated arXiv stamp is read as one `Header` (`arXiv:1706.03762v7 [cs.CL] 2 Aug 2023`), and words drawn inside figures are kept apart as `FigureText`.

**3 · Bilingual, aligned paragraph by paragraph.** Input: the abstract on page 1.

<p align="center"><img src="docs/assets/site_abstract_input.png" alt="Abstract of the paper in English" width="75%"></p>

**▶ Command**

```bash
rocktranslate attention.pdf -l French -p 1 -f md --bilingual
```

```python
import rocktranslate
doc = rocktranslate.translate("attention.pdf", lang="French", pages="1")
print(doc.to_markdown(bilingual=True))
```

Needs an API key (here DeepSeek: 3,315 tokens, $0.0019 for the page).

**⬇ Result** — unedited:

```markdown
## Abstract

> Résumé

The dominant sequence transduction models are based on complex recurrent or convolutional neural networks that include an encoder and a decoder. The best performing models also connect the encoder and decoder through an attention mechanism. We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely. Experiments on two machine translation tasks show these models to be superior in quality while being more parallelizable and requiring signiﬁcantly less time to train. Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU. On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature. We show that the Transformer generalizes well to other tasks by applying it successfully to English constituency parsing both with large and limited training data.

> Les modèles dominants de transduction de séquences reposent sur des réseaux neuronaux récurrents ou convolutifs complexes comprenant un encodeur et un décodeur. Les modèles les plus performants relient également l'encodeur et le décodeur par un mécanisme d'attention. Nous proposons une nouvelle architecture de réseau simple, le Transformer, fondée uniquement sur des mécanismes d'attention, se dispensant entièrement de récurrence et de convolutions. Des expériences sur deux tâches de traduction automatique montrent que ces modèles sont de qualité supérieure tout en étant plus parallélisables et en nécessitant significativement moins de temps d'entraînement. Notre modèle atteint 28,4 BLEU sur la tâche de traduction anglais-vers-allemand du WMT 2014, améliorant de plus de 2 BLEU les meilleurs résultats existants, y compris les ensembles. Sur la tâche de traduction anglais-vers-français du WMT 2014, notre modèle établit un nouveau score BLEU de pointe de 41,8 pour un modèle unique après un entraînement de 3,5 jours sur huit GPU, soit une faible fraction des coûts d'entraînement des meilleurs modèles de la littérature. Nous montrons que le Transformer se généralise bien à d'autres tâches en l'appliquant avec succès à l'analyse syntaxique de constituants en anglais, tant avec de grandes qu'avec de limitées données d'entraînement.
```

Unchanged text (names, e-mails, codes) is not repeated; tables are translated cell by cell (`table_translation`).

**4 · Find a passage, see it in the original PDF.** `doc.search()` looks into the original *and* the translation; `doc.highlight()` frames the hits at their exact position in a copy of the source PDF:

```python
doc = rocktranslate.extract("attention.pdf")
hits = doc.search("multi-head attention")          # 10 elements, pages 1-5
doc.highlight(hits, "attention.pdf", "attention_hits.pdf")
```

<p align="center"><img src="docs/assets/readme_extract_highlight.png" alt="Search hit highlighted in the original PDF" width="60%"></p>

**5 · RAG-ready chunks.** `doc.chunks(1500)` never mixes two sections nor cuts an element, and keeps where every piece comes from:

```json
{
  "text": "Recurrent neural networks, long short-term memory [13] and gated recurrent [7] …",
  "section": "1 Introduction",
  "pages": [2],
  "element_ids": ["b47cb8d9461009d29cd4b9a1b623f9c8", "74fe378b8679534ef389b177167f53f2"],
  "boxes": [[2, [108.0, 85.56, 504.36, 150.28]], [2, [108.0, 145.58, 504.47, 243.03]]]
}
```

**6 · Figures as images.** Every captioned figure (photos, maps, and vector plots or diagrams alike) is rendered from the page and written beside the Markdown/JSON; `--no-images` / `images=False` turns it off:

```bash
rocktranslate extract attention.pdf -p 3 -f md        # attention.md + attention_images/page003_figure1.png
```

```markdown
![Figure 1](attention_images/page003_figure1.png)

*Figure 1: The Transformer - model architecture.*
```

<p align="center"><img src="docs/assets/web/extract_figure.webp" alt="Figure 1 of Attention Is All You Need, extracted as PNG" width="38%"></p>

In JSON, each figure is an `Image` element with its page, its box and `metadata.image_path` (or `image_base64` when no file is written), like Unstructured.

#### 🐍 Python API

```python
import rocktranslate

# Structure only: local, free, no API key
doc = rocktranslate.extract("paper.pdf")              # optional: pages="1-5", password="..."
print(doc)            # <Document 'paper.pdf': 531 elements (135 NarrativeText, 31 Section, 4 Table, ...)>
doc.to_markdown("paper.md")
doc.to_json("paper.json")                             # our element types
doc.to_json("paper.unstructured.json", unstructured=True)   # Unstructured's category names
chunks = doc.chunks(max_characters=1500)
for table in doc.tables:
    print(table.table[:3])                            # rows x cells; table.html for HTML

# Translation: the same elements, each with its translation (+ the translated PDF)
doc = rocktranslate.translate("paper.pdf", lang="German", pages="1-2")
doc.to_markdown("paper.de.md", bilingual=True)
doc.search("Aufmerksamkeit")                          # search in German, get the English source too
print(doc.report.cost_usd, doc.output_pdf)
```

#### ⌨️ CLI

```bash
rocktranslate extract paper.pdf -f json,md,chunks             # structure only
rocktranslate extract https://arxiv.org/abs/1706.03762 -f md  # a link works too
rocktranslate paper.pdf -l German -f pdf,json,md --bilingual  # translated PDF + aligned JSON/Markdown
```

| Element type | What it is |
|---|---|
| `Title` / `Section` | document title; numbered or typographic headings, with `category_depth` (3.2.1 → 2) |
| `NarrativeText`, `ListItem`, `Reference` | paragraphs (regrouped across lines), list items, bibliography entries |
| `Table` | rows × cells (`table`), `text_as_html`, translated cell by cell |
| `FigureCaption`, `TableCaption`, `Formula`, `Footnote` | captions, displayed equations, notes |
| `Image` | a figure rendered as PNG (file beside the Markdown/JSON, `image_path`) |
| `Header`, `Footer`, `FigureText` | page furniture and labels inside figures (kept in JSON, left out of Markdown/chunks) |

#### 📊 Measured against Unstructured

Same PDFs, Unstructured 0.18 with `strategy="fast"` (its pdfminer-based mode that needs no ML model):

| | Unstructured fast | RockTranslate `extract` |
|---|---|---|
| *Attention Is All You Need* (15 p.) | 158 `Title` (every author block), arXiv stamp garbled (`"3 2 0 2"`, `"] L C . s c ["`), 0 tables | 1 title + 31 sections with depth, 4 tables, captions, formulas, stamp read correctly |
| Geology paper, 35 p., many tables | 3,482 elements, **2,898 `UncategorizedText`** (tables shattered into numbers) | 780 elements, **9 tables** rebuilt row by row |
| Translation aligned to the structure | — | ✅ every element, tables cell by cell |
| Search + highlight in the source PDF | — | ✅ |

**Honest limits:** displayed equations are only partly reassembled; table header rows spanning several levels can be split; tables whose rows are drawn as one text run (e.g. some LaTeX tables) are not split into cells yet; scanned PDFs (no text layer) would need OCR; PDF input only. Unstructured's heavier `hi_res` mode (ML layout models) was not part of this comparison.


### E. Read with RockTranslate (new in 2.0.6)

RockTranslate is now a PDF reader built for papers: you read the original, and the help comes to the passage you are reading.

<table>
<tr>
<td width="50%"><img src="docs/assets/web/reader_bubble.webp" alt="Selection translated in a bubble"><br><b>Select, translate.</b> 4 lines selected → their translation streams into a bubble (first words in ~1 s, the whole paragraph in ~2 s with DeepSeek Flash or Gemini Flash-Lite). One click switches to <i>Explain</i>: the passage in plain words, or what every symbol of a formula means.</td>
<td width="50%"><img src="docs/assets/web/reader_preview.webp" alt="Citation preview"><br><b>Hover a citation.</b> [7], "Figure 3", "Table 2" or "Eq. (5)": the target appears where you are, with <i>Go there</i>, a DOI link, and <i>Open &amp; translate</i> for arXiv references.</td>
</tr>
<tr>
<td><img src="docs/assets/web/reader_ask.webp" alt="Question answered with the exact passage"><br><b>Ask the paper.</b> "What is the test error of U-FNO for gas saturation?" → the answer, with verbatim quotes and their page; a click highlights the exact cells or sentence in the PDF. Quotes are checked against the text: no invented citation.</td>
<td><img src="docs/assets/web/reader_toc.webp" alt="Contents and section summary"><br><b>Contents and summaries.</b> The PDF's bookmarks, or headings detected on the pages when it has none (numbered, lettered, unnumbered); ∑ summarizes a section in your language.</td>
</tr>
</table>

| | What you get |
|---|---|
| **Selection** | Floating toolbar and right-click menu: *Translate*, *Explain*, *Copy* (clean: no line breaks nor end-of-line hyphens), *Copy + citation* ("…" (Wen et al., 2022, p. 3) + DOI), *Highlight* |
| **Snapshot** | Drag over an area (original or translation) or copy a whole page as an image to the clipboard |
| **Panel** (Ctrl+B) | Contents · bilingual Search (original *and* translation, accents ignored) · Ask · Notes (highlights + your notes, exported as Markdown) · Glossary |
| **Paper glossary** | Key terms with ONE translation each, editable, applied to every translation of the document |
| **Continuous translation** | The pages you read are translated as you go (Tools menu) |
| **Comfort** | Resume at the last page read, night reading (figures are not inverted), hold Alt to see the original in the translation-only view, document tabs, command palette (Ctrl+K) |
| **Exports** | Translated PDF, bilingual side-by-side PDF (original page \| translated page), notes in Markdown |
| **Default reader** | "Open with RockTranslate" on PDFs, optional default-app setting in the installer; a second double-click opens the file in the running window |

**Shortcuts:** `Ctrl+K` command palette · `Ctrl+T` translate selection · `Ctrl+E` explain · `Ctrl+H` highlight · `Ctrl+B` panel · `Ctrl+F` search · `Ctrl+J` ask · `Ctrl+Shift+S` snapshot · `Ctrl+Shift+N` night · hold `Alt` original.

**The same assistant in Python:**

```python
import rocktranslate

rocktranslate.translate_text("The encoder is com-\nposed of a stack of N = 6 layers.", "French")
rocktranslate.explain("softmax(QK^T / sqrt(d_k)) V", "French")
rocktranslate.ask("https://arxiv.org/abs/2109.03697", "What is the test MPE of U-FNO?", lang="French")
# -> {"answer": "...0.0161...", "quotes": [{"page": 32, "quote": "test µ 0.0299 0.0276 0.0224 0.0161"}]}
rocktranslate.summarize("paper.pdf", "French", section="3.2")
terms = rocktranslate.glossary("paper.pdf", "French")            # [{"term", "translation", "note"}]
doc = rocktranslate.translate("paper.pdf", "French", glossary=terms, side_by_side="paper_bilingual.pdf")
rocktranslate.extract("paper.pdf").toc()                          # contents, even without bookmarks
```

Measured on *U-FNO* (37 pages): a question over the whole paper costs ≈ $0.006, a glossary ≈ $0.006, a 4-line translation ≈ $0.0002.

### F. From an AI agent (skills)

Give your AI agent (any agent that reads `SKILL.md` skills, such as Claude Code) the ability to use RockTranslate on its own. Copy the skill folder into the agent's skills directory, then just ask:

```bash
cp -r skills/extract-scientific-pdf ~/.claude/skills/
```

> *"Extract the tables of https://arxiv.org/abs/1706.03762 as Markdown"* → the agent installs the engine the first time (private virtual environment, nothing changed on your system), runs `rocktranslate extract`, and answers with the tables.

| Skill | What the agent can do | |
|---|---|---|
| [`extract-scientific-pdf`](skills/extract-scientific-pdf/) | JSON elements with page and box, Markdown, RAG chunks, figures as PNG. Local, no API key | **Free**, in this repository |
| `translate-scientific-pdf` | Translated PDF with the exact layout, bilingual copy, glossary, cost estimate | Coming to skill marketplaces |
| `read-scientific-paper` | Answers with verbatim quotes and pages, section summaries, formula explanations | Coming to skill marketplaces |

More in [`skills/`](skills/).

---

## 6. Known Limitations & Roadmap (TODO)

### Current Limitations:
*   **Fonts embedded as subsets:** publisher PDFs only embed the glyphs they use. Translated text needing other glyphs (accents, CJK) falls back to a system font for those characters, which can look slightly different.
*   **Run-in headings:** a line starting with a bold run-in heading ("**Residual Dropout** We apply…") is translated on its own. Lines with inline math (subscripts, "CO₂", formulas at the start of a line) and list items stay in their paragraph since 2.0.6.
*   **Night reading of the translation:** the translated page is dimmed rather than inverted (pdf2htmlEX draws the paper and the figures in one image); the original pane is fully dark with intact figures.
*   **Sideways tables:** the first line of a multi-line cell can come out slightly smaller than the rest of the cell (pdf2htmlEX writes it inside the whole table row). Rotating the view is for reading only: exports keep the PDF's own orientation.
*   **Dictation** needs a Gemini, OpenAI or Groq key (the voice message is transcribed by that provider); Windows asks once for the microphone permission. Reading aloud uses the voices installed on the system.
*   **Longer target languages** shrink the text of a paragraph uniformly to keep it inside its original box (as other layout-preserving translators do).
*   **Scanned PDFs** (images only) are not supported yet (no OCR).
*   **pdf2htmlEX on Windows** is our own native x64 build of pdf2htmlEX 0.18.8 (recipe in `tools/pdf2htmlex-windows/`), bundled by the installer and downloaded on first use otherwise (~16 MB). If a conversion stops making progress, RockTranslate stops the process and reports the reason.

### Roadmap:
*   [x] **Structured extraction** (`rocktranslate.extract`, `to_json`, `to_markdown`, `chunks`, `search`, `highlight`) — see §5.D.
*   [x] **Bilingual export** of every translated element (JSON, bilingual Markdown).
*   [x] **Agent skill: free `extract-scientific-pdf`** for AI agents ([skills/](skills/)).
*   [x] **Chat about a passage, voice, highlights in the translation and into the PDF, TMX export** (2.0.8).
*   [x] **Sideways tables translated in place, page rotation and quick actions toolbar** (2.0.7).
*   [x] **Reading assistant and PDF reader features** (2.0.6) — see §5.E and the [CHANGELOG](CHANGELOG.md).
*   [ ] **Ask across several papers** (a local library of the PDFs you read).
*   [ ] **Tables drawn as single text runs** split into cells; multi-level table headers.
*   [ ] **Scanned PDF support** through a local OCR fallback.
*   [ ] **Sliced parallel conversion** of very large documents in the GUI (the CLI already converts only the requested pages; merger prototyped in `core/html_merger.py`).

---

## 7. Contributing & Community Support

We believe in making scientific literature universally accessible and welcome contributions from researchers, developers, and educators. Here is how you can help advance the project:

*   **UI/UX Polish:** Help us improve the `pywebview` interface — modal dialogs, theming, accessibility, and layout refinements.
*   **Bug Reports & Edge Cases:** Found a PDF with highly complex LaTeX layout issues? Open an issue and upload the file (or a sample page) so we can optimize our BeautifulSoup parser rules.
*   **Translation & Localization:** Contribute internationalization dictionaries (in `src/rocktranslate/assets/ui/js/i18n.js`) to make the user interface available in more languages.
*   **Prompt Optimization:** Help us refine the instructions in `prompts.py` to further improve terminology preservation and tag alignment across different languages.

⭐ **If RockTranslate helped you read or translate a paper, starring the repository is the simplest way to help:** it lets other students and researchers find it.

To contribute, please fork the repository, make your changes in a dedicated branch, and submit a pull request. For major architectural modifications, feel free to open an issue first to discuss your ideas with the core maintainers.

---

## 8. Acknowledgements & Credits

RockTranslate stands on the shoulders of giants. We would like to express our deepest gratitude to the open-source projects that made this tool possible:
*   **pdf2htmlEX:** The geometric engine used to compile PDF structures into HTML [2.2.1] ([GitHub](https://github.com/pdf2htmlEX/pdf2htmlEX)).
*   **Poppler & FontForge:** The underlying vector engines driving pdf2htmlEX [3.2.4] ([Poppler Website](https://poppler.freedesktop.org/) | [FontForge Website](https://fontforge.org/)).
*   **LiteLLM:** The multi-provider AI routing wrapper [2.3.1] ([Official Documentation](https://docs.litellm.ai/)).
*   **BeautifulSoup4 & lxml:** Driving high-speed, programmatic DOM analysis ([BeautifulSoup Documentation](https://www.crummy.com/software/BeautifulSoup/bs4/doc/) | [lxml Website](https://lxml.de/)).