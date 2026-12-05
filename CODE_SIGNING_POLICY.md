# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io/),
certificate by [SignPath Foundation](https://signpath.org/).

## What is signed

Only files built by this repository's GitHub Actions workflow
([`release.yml`](.github/workflows/release.yml)) from the source code in this
repository are signed:

- `RockTranslate.exe`, the desktop application (built with PyInstaller);
- `RockTranslate_Setup_vX.Y.Z.exe`, its Windows installer (built with Inno Setup).

Third-party binaries shipped inside the application (the Python runtime and
libraries, pdf2htmlEX and its dependencies) are not signed by this project.
Nothing built outside GitHub Actions, or from code outside this repository,
is ever submitted for signing.

## Team roles

| Role | Member |
|---|---|
| Committers and reviewers | [Tony Winter (PerfectWin7777)](https://github.com/PerfectWin7777) |
| Approvers | [Tony Winter (PerfectWin7777)](https://github.com/PerfectWin7777) |

Every signing request is approved manually by an approver. All team members
use multi-factor authentication on GitHub and on SignPath.

## Privacy policy

This program will not transfer any information to other networked systems
unless specifically requested by the user or the person installing or
operating it. In particular:

- **Translation, explanation and chat** send the selected text, or the
  document's text, to the LLM provider and model **chosen by the user**
  (for example Google Gemini, OpenAI, Anthropic, DeepSeek), with the user's
  own API key. With a local model (Ollama) nothing leaves the computer.
- **Engine downloads:** when missing, the pdf2htmlEX engine is downloaded
  from this repository's GitHub releases, and a headless browser used for
  layout measurement from Google's Chrome for Testing storage. Only the
  file itself is requested.
- **Model list:** the public LiteLLM model and price list is read from
  GitHub to show model names and estimated costs.
- **Links opened by the user** (an arXiv id, a DOI or a PDF URL) are
  downloaded from the address given.

No telemetry, analytics or usage data is collected, and API keys are stored
only on the user's computer.
