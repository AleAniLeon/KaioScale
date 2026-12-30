"""
Telemetry Parser Registry — auto-registers all built-in modular parsers.
"""
from __future__ import annotations

from pathlib import Path

from ..models import TelemetrySession
from .base import BaseTelemetryParser, ParserRegistry, TelemetryParseError
from .csv_parser import AimCsvParser
from .gpx_parser import GpxParser
from .kstel_parser import KaioScaleTelemetryParser, serialize_session_to_kstel
from .xrk_parser import AimXrkParser


def build_default_registry() -> ParserRegistry:
    reg = ParserRegistry()
    reg.register(AimXrkParser())
    reg.register(KaioScaleTelemetryParser())
    reg.register(AimCsvParser())
    reg.register(GpxParser())
    return reg


DEFAULT_PARSER_REGISTRY = build_default_registry()


def parse_telemetry_file(filepath: str | Path) -> TelemetrySession:
    return DEFAULT_PARSER_REGISTRY.parse_file(filepath)


def supported_telemetry_extensions() -> tuple[str, ...]:
    return DEFAULT_PARSER_REGISTRY.supported_extensions()


__all__ = [
    "AimCsvParser",
    "AimXrkParser",
    "BaseTelemetryParser",
    "DEFAULT_PARSER_REGISTRY",
    "GpxParser",
    "KaioScaleTelemetryParser",
    "ParserRegistry",
    "TelemetryParseError",
    "parse_telemetry_file",
    "serialize_session_to_kstel",
    "supported_telemetry_extensions",
]
