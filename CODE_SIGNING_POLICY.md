# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io/),
certificate by [SignPath Foundation](https://signpath.org/).

> **Status:** our application to SignPath Foundation is in progress. Releases
> up to and including 2.10.1 are not signed.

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
  layout measurement from Google's Chrome for Testing storage.
- **Offline OCR**, only when the user chooses to install it: the models are
  downloaded from Hugging Face and their runtime from PyPI. Pages are then
  read on the computer.
- **Update check**, only when the user asks for it: reads the latest release
  number from the GitHub API.
- **Model list:** the one request made automatically at startup. It downloads
  the public LiteLLM model and price list from GitHub, to show model names
  and estimated costs.
- **Links opened by the user** (an arXiv id, a DOI or a PDF URL) are
  downloaded from the address given.

These downloads send no document and no personal data beyond what any web
request carries (IP address, application name and version). The services used
have their own privacy policies:
[GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement),
[Google](https://policies.google.com/privacy),
[Hugging Face](https://huggingface.co/privacy),
[PyPI](https://policies.python.org/pypi.org/Privacy-Notice/),
and the LLM provider chosen by the user.

No telemetry, analytics or usage data is collected, and API keys are stored
only on the user's computer.
