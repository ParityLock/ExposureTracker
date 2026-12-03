"""Base classes and shared context for modular platform collectors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import httpx

from ..config import TracerConfig
from ..models import Mention, RepoTarget
from ..storage import ExposureStore


@dataclass
class CollectorContext:
    """Shared dependencies passed into every collector during a scan."""

    client: httpx.AsyncClient
    config: TracerConfig
    store: ExposureStore | None = None


@dataclass
class CollectorResult:
    """Output returned by a single collector run."""

    mentions: list[Mention] = field(default_factory=list)
    rate_limited: bool = False
    retry_after_seconds: int | None = None
    warning: str = ""


class BaseCollector(ABC):
    """Abstract base class for a platform collector plugin."""

    name: str = "base"
    label: str = "Base Collector"
    description: str = ""
    default_enabled: bool = True
    requires_key: bool = False
    default_interval_seconds: int = 1800

    def is_available(self, config: TracerConfig) -> bool:
        """Override if collector requires an API key to function."""
        return True

    @abstractmethod
    async def collect(self, target: RepoTarget, ctx: CollectorContext) -> CollectorResult:
        """Search the platform for mentions of target and return CollectorResult."""
        raise NotImplementedError
