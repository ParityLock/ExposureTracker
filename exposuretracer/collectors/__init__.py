"""Modular collector adapters for ExposureTracer."""

from .base import BaseCollector, CollectorContext, CollectorResult
from .registry import CollectorRegistry, build_default_registry

__all__ = [
    "BaseCollector",
    "CollectorContext",
    "CollectorResult",
    "CollectorRegistry",
    "build_default_registry",
]
