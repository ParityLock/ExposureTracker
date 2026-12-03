<p align="center">
  <img src="assets/logo.png" alt="ExposureTracer Logo" width="128" height="128" />
</p>

<h1 align="center">ExposureTracer</h1>

<p align="center">
  <strong>Track how your GitHub repository spreads across the internet in real time -- live interactive spread graph, Patient Zero detection, repost chains, and likely traffic sources before Google indexes your repo.</strong>
</p>

<p align="center">
  <a href="https://github.com/ParityLock/ExposureTracker/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ParityLock/ExposureTracker/ci.yml?branch=main&label=CI&style=flat-square" alt="CI Status" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="MIT License" /></a>
  <a href="https://github.com/ParityLock/ExposureTracker/releases"><img src="https://img.shields.io/github/v/release/ParityLock/ExposureTracker?style=flat-square&color=38bdf8" alt="Latest Release" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20x64%20%7C%20Linux%20%7C%20macOS-0078d4?style=flat-square" alt="Cross-platform" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
</p>

---

**ExposureTracer** is a lightweight, async Python OSINT & viral-spread analyzer for GitHub repositories with a built-in **PyQt5 real-time desktop GUI** and full **CLI** support. When you ship a new open-source tool, Google indexing can lag by days while discussions are already spreading across **Hacker News**, **Reddit**, **Bluesky**, **Dev.to**, **Lobste.rs**, **GitHub Issues/awesome-lists**, **Telegram**, **X**, and **LinkedIn**.

Double-click **`ExposureTracer.exe`** to open the dark desktop interface, enter any GitHub repository, and watch mentions stream onto the animated radar spread graph live as each collector responds. ExposureTracer unshortens redirectors (`t.co`, `lnkd.in`, `bit.ly`), filters false-positive name collisions, clusters near-duplicate cross-posts (pure-Python TF-IDF + shingle Jaccard), infers directed **repost chains** from **Patient Zero**, correlates **GitHub star velocity spikes**, persists incremental diffs in SQLite, and exports a self-contained **offline zero-CDN interactive HTML graph**, Markdown report, and JSON dataset.

## Key Capabilities

| Module | Underlying Mechanism &amp; Capabilities |
| :--- | :--- |
| **Live Real-Time Desktop GUI (`PyQt5`)** | Double-click `ExposureTracer.exe` (or `python main.py`) for a dark OLED interface featuring a 50fps `QGraphicsView` force-directed **Live Spread Graph** with radar sweep, live per-source telemetry pills, clickable **Node Inspector**, filterable **Timeline &amp; Mentions**, **Traffic &amp; Star Spikes** view, built-in **API Keys / Settings** modal, and 1-click HTML/MD/JSON export. |
| **Pre-Scan Search Indexation Check** | Before scanning social platforms, checks in parallel whether **Google, Bing, DuckDuckGo, Brave, Yahoo, and Mojeek** have already indexed the GitHub repository URL itself (ignoring query-echo false positives), displayed live with custom vector animations (spinning gray arc -> green check / red cross). |
| **Real-Time Open Collectors** | Queries **Hacker News** (Algolia API), **Reddit** (public JSON + Pullpush archive fallback), **Bluesky** (public ATProto AppView `searchPosts`), **GitHub** (Issues, PRs, awesome-lists, code search with token), **Dev.to**, **Lobste.rs**, and **RSS/Atom** tech feeds with `ETag` / `Last-Modified` conditional requests. |
| **X, LinkedIn, YouTube &amp; Telegram Coverage** | Runs targeted search-engine dorks (`site:x.com`, `site:linkedin.com`, `site:t.me`, `site:youtube.com`, `site:medium.com`, `site:substack.com`) via zero-key DuckDuckGo HTML out of the box, or upgrades automatically when `BRAVE_API_KEY`, `TAVILY_API_KEY`, `SERPER_API_KEY`, `EXA_API_KEY`, or `YOUTUBE_API_KEY` are configured. Enriches public `t.me` links via `t.me/<channel>/<id>?embed=1` to pull exact timestamps, view counts, and outbound URLs. |
| **URL Normalization &amp; Unshortener** | Canonicalizes URLs (strips UTM/tracking parameters, unifies `twitter.com` -> `x.com`, `old.reddit.com`, `youtu.be`, `t.me/s/`), merges exact duplicates keeping earliest timestamps and peak engagement, and safely resolves redirect chains (`t.co`, `lnkd.in`, `bit.ly`, `tinyurl`, `redd.it`) with SSRF private-IP blocking and SQLite caching. |
| **Context-Aware Noise Filter** | Eliminates false positives for generic repository names by scoring mentions into `high` / `medium` / `low` / `rejected` based on direct GitHub URLs, exact `owner/repo` matches, homepage domain matches, and contextual co-occurrence with owner handle, repo topics, or developer keywords. |
| **Patient Zero &amp; Exposure Scoring** | Sorts verified mentions into a UTC timeline, identifies **Patient Zero** (separating author self-posts from the first external organic source), computes a transparent log-weighted `exposure_score`, and ranks **Likely Traffic Sources** by weighted share. |
| **GitHub Insights &amp; Star Spike Correlation** | Pulls timestamped stargazers (`application/vnd.github.star+json`) to detect daily star-velocity bursts (`z-score`) and attribute which posts published in `[-48h, +36h]` likely drove each wave. When given an owner `GITHUB_TOKEN`, also blends 14-day GitHub Traffic Referrers. |
| **Text-Similarity Duplicate Clustering** | Pure-Python **TF-IDF cosine similarity + 3-gram shingle Jaccard** hybrid groups copy-pasted announcements and cross-posts across platforms into clusters without needing `numpy` or `scikit-learn`. |
| **Repost Chain Inference (DAG)** | Connects mentions into a directed propagation graph (`direct_citation` via outbound/unshortened backlinks, `crosspost` by matching author handles across platforms, `text_echo` from duplicate clusters, and `probable_cascade` from early hubs). |
| **Offline Interactive HTML Spread Graph** | Generates a self-contained, zero-CDN dark dashboard (`*_graph.html`) with a physics force-directed spread graph (zoom, pan, drag, Patient Zero gold ring, node inspector), an exposure + star-velocity timeline chart, traffic share bars, and a filterable mentions table. |
| **SQLite Incremental Cache &amp; Diffs** | Persists every scan in local SQLite (`%LOCALAPPDATA%\ExposureTracer\exposuretracer.db`), computes exact `+new` / `updated` diffs against previous scans (`--diff-only`), and tracks historical snapshots (`history` subcommand). |
| **Rate-Limit-Safe Adaptive Watch Mode** | Available in both GUI (**Watch Mode** button) and CLI (`watch` subcommand): assigns per-collector staggered cooldowns (e.g. 15 min for Algolia HN/Bluesky, 45–60 min for Reddit/GitHub/Dorks) with randomized jitter, conditional `ETag` requests, per-collector exponential backoff on HTTP `429`/`403`, and delta-only **Discord Webhook** / **Telegram Bot** alerts. |
| **Modular Plugin Collectors** | Clean `BaseCollector` adapter interface: toggle sources via GUI checkboxes or CLI `--sources` / `--exclude`, inspect via `sources`, or drop custom Python collector plugins into `--plugin-dir`. |

## Architecture

```mermaid
flowchart LR
    Input["Desktop GUI (PyQt5)\nor CLI Input"] --> Meta["GitHub Metadata\n&amp; Query Builder"]
    Meta --> Col["Async Modular Collectors\nHN | Reddit+Pullpush | Bluesky\nGitHub | Dev.to | Lobste.rs\nDorks (X/LinkedIn) | Telegram | RSS"]
    Col -->|"Live Stream Events"| GUI["Live QGraphicsView\nRadar Spread Graph"]
    Col --> Norm["URL Canonicalizer\n&amp; Safe Unshortener\n(t.co / lnkd.in / bit.ly)"]
    Norm --> Filt["False-Positive Filter\nhigh | medium | low"]
    Filt --> Anal["Analytics Engine\nExposure Score | Patient Zero\nTF-IDF Clustering | Repost DAG"]
    GH["GitHub Insights\nStar Velocity &amp; Referrers"] --> Anal
    Anal --> DB["SQLite Store\nHistory | Diffs | ETag Cache"]
    Anal --> Out["Exports\nLive GUI | Offline HTML Graph\nMarkdown | JSON | Rich CLI"]
    DB --> Watch["Adaptive Watch Loop\nPer-Source Cooldowns &amp; 429 Backoff\nDiscord / Telegram Alerts"]
```

## Limitations &amp; Rate-Limit Boundaries

ExposureTracer uses documented public APIs, RSS feeds, and search indices -- it does not bypass login walls, CAPTCHAs, or anti-bot challenges:

- **Walled-garden platforms (X / Twitter &amp; LinkedIn):** Neither X nor LinkedIn offers a free public search API. ExposureTracer discovers X and LinkedIn posts via search-engine dorks (free DuckDuckGo HTML by default, or faster/deeper coverage if you add a free-tier `BRAVE_API_KEY`, `TAVILY_API_KEY`, `SERPER_API_KEY`, or `EXA_API_KEY` inside **API Keys / Settings** or `.env`).
- **GitHub Traffic Referrers:** GitHub restricts `/traffic/referrers` to repository owners/maintainers with a `GITHUB_TOKEN` (push access). For third-party repositories, ExposureTracer skips referrers gracefully and still computes star velocity and social exposure estimates.
- **Unauthenticated rate limits:** Without `GITHUB_TOKEN`, GitHub Search API allows 10 req/min and core API allows 60 req/hr. Adding a free personal access token raises limits to 30 req/min and 5,000 req/hr and unlocks GitHub code search.
- **Watch Mode hygiene:** Even if you pass `--interval 60`, Watch Mode enforces safe per-source minimum floors (15 min for rate-sensitive sources like Reddit/GitHub/Dorks) and automatically backs off only the throttled collector on HTTP `429`/`403`.

## Quick Start

### Option 1: Standalone `.exe` (Recommended on Windows, No Python Required)

1. Download **`ExposureTracer.exe`** from [Releases](https://github.com/ParityLock/ExposureTracker/releases).
2. **Double-click `ExposureTracer.exe`** to open the live dark GUI, enter any GitHub repository (e.g. `ParityLock/VoidBox`), and click **Trace Exposure** to watch the graph build in real time.
3. Prefer automation/CLI? Pass flags directly from PowerShell:
   ```powershell
   .\ExposureTracer.exe scan ParityLock/VoidBox --out-dir .\reports
   ```

### Option 2: Run from Source (Python 3.10+)

```powershell
git clone https://github.com/ParityLock/ExposureTracker.git
cd ExposureTracker
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Launch Live Desktop GUI
python main.py

# Or launch GUI pre-filled with a repo
python main.py --gui ParityLock/VoidBox
```

### CLI Examples

```powershell
# Full headless scan exporting JSON, Markdown, and offline interactive HTML spread graph
python main.py scan https://github.com/ParityLock/VoidBox --out-dir .\reports

# Fast real-time-only scan (skip web dorks) with strict high-confidence filter
python main.py scan ParityLock/VoidBox --sources hackernews,reddit,bluesky,github,devto --strict

# Incremental scan showing only brand-new mentions since last run
python main.py scan ParityLock/VoidBox --diff-only --html .\reports\graph.html

# Rate-limit-safe Watch Mode with live HTML refresh & Discord/Telegram alerts
python main.py watch ParityLock/VoidBox --html .\reports\live_graph.html

# Inspect local SQLite scan history
python main.py history ParityLock/VoidBox

# List all built-in + plugin collectors and their default watch cooldowns
python main.py sources

# Generate starter config.json and .env.example in current folder
python main.py init-config
```

### Optional API Keys &amp; Watch Alerts

ExposureTracer works with **zero API keys** out of the box. Configure optional keys either directly in the GUI (**API Keys / Settings**) or via `.env` / `config.json`:

| Variable | Purpose |
| :--- | :--- |
| `GITHUB_TOKEN` | Raises GitHub API limits (5,000 req/hr), enables code search and owner Traffic Referrers. |
| `BRAVE_API_KEY` | Fast, independent web &amp; social dork index (catches fresh X/LinkedIn/blog mentions early). |
| `TAVILY_API_KEY` / `SERPER_API_KEY` / `EXA_API_KEY` | Optional extra search backends for X, LinkedIn, Medium, Substack, and general web. |
| `YOUTUBE_API_KEY` | Direct YouTube Data API v3 video mention search. |
| `DISCORD_WEBHOOK_URL` | Sends rich embed notifications in Watch Mode when new mentions appear. |
| `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | Sends Telegram alerts in Watch Mode when new mentions appear. |

## Build Standalone `.exe` Locally

```powershell
pip install -r requirements.txt pillow pyinstaller
python build.py
```

`build.py` renders the supersampled `assets/logo.png` &amp; `assets/exposuretracer.ico` and compiles a single-file GUI+CLI executable at `dist/ExposureTracer.exe`.

## Release Integrity &amp; Verifying Releases

- **Windows SmartScreen:** `ExposureTracer.exe` is an unsigned open-source PyInstaller executable, so SmartScreen may display *"Windows protected your PC"* on first run. Click **More info -> Run anyway**, or run directly from readable Python source via Option 2.
- **Reproducible CI Builds &amp; Sigstore Provenance:** Official releases are built automatically on GitHub-hosted Windows runners via [`.github/workflows/release.yml`](.github/workflows/release.yml) with `SHA256SUMS.txt` and GitHub Artifact Attestations (`actions/attest-build-provenance`).
- **Verify SHA-256 locally:**
  ```powershell
  Get-FileHash .\ExposureTracer.exe -Algorithm SHA256
  ```
- **Verify Sigstore attestation (GitHub CLI):**
  ```powershell
  gh attestation verify .\ExposureTracer.exe --repo ParityLock/ExposureTracker
  ```

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

## License

Released under the [MIT License](LICENSE).
