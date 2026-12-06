"""Configuration, API key management, and .env / config.json loading."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_USER_AGENT = (
    "ExposureTracer/1.0 (+https://github.com/ParityLock/ExposureTracker)"
)

DEFAULT_RSS_FEEDS: list[str] = [
    "https://hnrss.org/newest?points=5",
    "https://lobste.rs/rss",
    "https://dev.to/feed",
    "https://changelog.com/news/feed",
]

DEFAULT_TELEGRAM_CHANNELS: list[str] = [
    "malwr",
    "GithubRedTeam",
    "githubtrending",
    "cybersecurity_news",
]


def default_data_dir() -> Path:
    """Return per-user writable data directory."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ExposureTracer"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "exposuretracer"


def load_dotenv(path: Path) -> dict[str, str]:
    """Minimal zero-dependency .env parser."""
    parsed: dict[str, str] = {}
    if not path.is_file():
        return parsed
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return parsed

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        parsed[key] = value
    return parsed


@dataclass
class TracerConfig:
    """Runtime configuration for ExposureTracer."""

    # Optional API keys (tool runs cleanly on free sources without any keys)
    github_token: str = ""
    brave_api_key: str = ""
    tavily_api_key: str = ""
    serper_api_key: str = ""
    exa_api_key: str = ""
    youtube_api_key: str = ""

    # Notifications for Watch Mode
    discord_webhook_url: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Runtime behavior
    request_timeout: float = 15.0
    max_concurrency: int = 8
    max_results_per_source: int = 40
    unshorten_urls: bool = True
    max_unshorten_hops: int = 5
    min_confidence: str = "medium"  # high | medium | low
    check_indexation: bool = True
    include_github_insights: bool = True
    max_stargazer_pages: int = 10
    user_agent: str = DEFAULT_USER_AGENT
    db_path: str = ""
    rss_feeds: list[str] = field(default_factory=lambda: list(DEFAULT_RSS_FEEDS))
    telegram_channels: list[str] = field(default_factory=lambda: list(DEFAULT_TELEGRAM_CHANNELS))
    plugin_dir: str = ""

    # Watch mode adaptive intervals (seconds)
    watch_base_interval: int = 900  # 15 min base tick
    collector_intervals: dict[str, int] = field(
        default_factory=lambda: {
            "hackernews": 900,      # 15 min (Algolia is fast & generous)
            "bluesky": 900,         # 15 min (public AppView)
            "lobsters": 1800,       # 30 min
            "devto": 1800,          # 30 min
            "feeds": 1800,          # 30 min (conditional ETag/Last-Modified)
            "reddit": 2700,         # 45 min (avoid Reddit anonymous throttle)
            "github": 2700,         # 45 min (unauth search is 10 req/min)
            "telegram": 3600,       # 60 min
            "dorks": 3600,          # 60 min (polite scraping/search budget)
        }
    )

    def resolved_db_path(self) -> Path:
        if self.db_path:
            return Path(self.db_path)
        data_dir = default_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir / "exposuretracer.db"

    def to_template_dict(self) -> dict[str, Any]:
        return {
            "github_token": "",
            "brave_api_key": "",
            "tavily_api_key": "",
            "serper_api_key": "",
            "exa_api_key": "",
            "youtube_api_key": "",
            "discord_webhook_url": "",
            "telegram_bot_token": "",
            "telegram_chat_id": "",
            "request_timeout": self.request_timeout,
            "max_concurrency": self.max_concurrency,
            "max_results_per_source": self.max_results_per_source,
            "unshorten_urls": self.unshorten_urls,
            "min_confidence": self.min_confidence,
            "include_github_insights": self.include_github_insights,
            "max_stargazer_pages": self.max_stargazer_pages,
            "db_path": "",
            "plugin_dir": "",
            "rss_feeds": list(DEFAULT_RSS_FEEDS),
            "telegram_channels": list(DEFAULT_TELEGRAM_CHANNELS),
            "watch_base_interval": self.watch_base_interval,
            "collector_intervals": dict(self.collector_intervals),
        }


_ENV_MAP = {
    "GITHUB_TOKEN": "github_token",
    "GH_TOKEN": "github_token",
    "BRAVE_API_KEY": "brave_api_key",
    "TAVILY_API_KEY": "tavily_api_key",
    "SERPER_API_KEY": "serper_api_key",
    "EXA_API_KEY": "exa_api_key",
    "YOUTUBE_API_KEY": "youtube_api_key",
    "DISCORD_WEBHOOK_URL": "discord_webhook_url",
    "TELEGRAM_BOT_TOKEN": "telegram_bot_token",
    "TELEGRAM_CHAT_ID": "telegram_chat_id",
    "EXPOSURETRACER_DB": "db_path",
    "EXPOSURETRACER_PLUGIN_DIR": "plugin_dir",
}


def load_config(config_path: str | Path | None = None, env_path: str | Path | None = None) -> TracerConfig:
    """Load configuration with precedence: defaults < config.json < .env < process env."""
    cfg = TracerConfig()

    candidate_configs: list[Path] = []
    if config_path:
        candidate_configs.append(Path(config_path))
    else:
        candidate_configs.append(default_data_dir() / "config.json")
        candidate_configs.append(Path.cwd() / "config.json")

    for path in candidate_configs:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict):
                _apply_dict(cfg, data)

    env_file = Path(env_path) if env_path else (Path.cwd() / ".env")
    dotenv_values = load_dotenv(env_file)

    for env_key, attr in _ENV_MAP.items():
        val = os.environ.get(env_key) or dotenv_values.get(env_key)
        if val:
            setattr(cfg, attr, val.strip())

    return cfg


def _apply_dict(cfg: TracerConfig, data: dict[str, Any]) -> None:
    for key, value in data.items():
        if not hasattr(cfg, key):
            continue
        if key == "collector_intervals" and isinstance(value, dict):
            merged = dict(cfg.collector_intervals)
            for k, v in value.items():
                if isinstance(v, (int, float)) and v >= 60:
                    merged[str(k)] = int(v)
            cfg.collector_intervals = merged
        elif key == "rss_feeds" and isinstance(value, list):
            cfg.rss_feeds = [str(x).strip() for x in value if str(x).strip()]
        elif value is not None and value != "":
            setattr(cfg, key, value)


def write_config_template(target_dir: Path | None = None) -> tuple[Path, Path]:
    """Write starter config.json and .env.example files without overwriting existing secrets."""
    base = target_dir or Path.cwd()
    base.mkdir(parents=True, exist_ok=True)
    cfg = TracerConfig()

    cfg_path = base / "config.json"
    if not cfg_path.exists():
        cfg_path.write_text(
            json.dumps(cfg.to_template_dict(), indent=2) + "\n",
            encoding="utf-8",
        )

    env_example_path = base / ".env.example"
    env_example = (
        "# Optional API keys -- ExposureTracer works out of the box without them,\n"
        "# but adding keys expands X/LinkedIn/Web coverage and GitHub rate limits.\n"
        "GITHUB_TOKEN=\n"
        "BRAVE_API_KEY=\n"
        "TAVILY_API_KEY=\n"
        "SERPER_API_KEY=\n"
        "EXA_API_KEY=\n"
        "YOUTUBE_API_KEY=\n"
        "\n"
        "# Optional Watch Mode notifications\n"
        "DISCORD_WEBHOOK_URL=\n"
        "TELEGRAM_BOT_TOKEN=\n"
        "TELEGRAM_CHAT_ID=\n"
    )
    env_example_path.write_text(env_example, encoding="utf-8")
    return cfg_path, env_example_path
