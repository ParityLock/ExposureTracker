"""Modular collector registry with built-in adapters and optional external plugin loading."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Iterable

from .base import BaseCollector
from .bluesky import BlueskyCollector
from .devto import DevToCollector
from .dorks import SearchDorksCollector
from .feeds import FeedsAndYouTubeCollector
from .github_mentions import GitHubMentionsCollector
from .hackernews import HackerNewsCollector
from .lobsters import LobstersCollector
from .reddit import RedditCollector
from .telegram import TelegramCollector


class CollectorRegistry:
    """Manages built-in and user-supplied collector adapters."""

    def __init__(self) -> None:
        self._collectors: dict[str, BaseCollector] = {}

    def register(self, collector: BaseCollector) -> None:
        self._collectors[collector.name.lower()] = collector

    def all(self) -> list[BaseCollector]:
        return list(self._collectors.values())

    def names(self) -> list[str]:
        return list(self._collectors.keys())

    def select(
        self,
        include: Iterable[str] | None = None,
        exclude: Iterable[str] | None = None,
    ) -> list[BaseCollector]:
        inc_set = {s.strip().lower() for s in include if s.strip()} if include else None
        exc_set = {s.strip().lower() for s in exclude if s.strip()} if exclude else set()

        selected: list[BaseCollector] = []
        for name, col in self._collectors.items():
            if inc_set is not None and name not in inc_set:
                continue
            if name in exc_set:
                continue
            selected.append(col)
        return selected

    def load_plugins_from_dir(self, plugin_dir: str | Path) -> list[str]:
        """Dynamically load BaseCollector subclasses from Python files in plugin_dir."""
        loaded: list[str] = []
        folder = Path(plugin_dir)
        if not folder.is_dir():
            return loaded

        for py_file in sorted(folder.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            spec = importlib.util.spec_from_file_location(
                f"exposuretracer_plugin_{py_file.stem}", py_file
            )
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except Exception:
                continue
            for obj in vars(module).values():
                if (
                    isinstance(obj, type)
                    and issubclass(obj, BaseCollector)
                    and obj is not BaseCollector
                ):
                    instance = obj()
                    self.register(instance)
                    loaded.append(instance.name)
        return loaded


def build_default_registry(plugin_dir: str = "") -> CollectorRegistry:
    """Create the default collector registry with all built-in adapters."""
    reg = CollectorRegistry()
    for collector in (
        HackerNewsCollector(),
        RedditCollector(),
        BlueskyCollector(),
        GitHubMentionsCollector(),
        DevToCollector(),
        LobstersCollector(),
        SearchDorksCollector(),
        TelegramCollector(),
        FeedsAndYouTubeCollector(),
    ):
        reg.register(collector)

    if plugin_dir:
        reg.load_plugins_from_dir(plugin_dir)
    return reg
