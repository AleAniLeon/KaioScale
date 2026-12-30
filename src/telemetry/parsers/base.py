"""
Base interfaces and modular registry for telemetry file parsers.
Add support for new data loggers simply by implementing `BaseTelemetryParser` and registering it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..models import TelemetrySession


class TelemetryParseError(ValueError):
    """Raised with a clear Italian explanation when a telemetry file is unsupported or corrupted."""


class BaseTelemetryParser(ABC):
    """Modular parser interface for one telemetry file format."""

    format_id: str = "generic"
    format_label: str = "Generico"
    extensions: tuple[str, ...] = ()

    def can_parse(self, path: Path, head_bytes: bytes) -> bool:
        return path.suffix.lower() in self.extensions

    @abstractmethod
    def parse(self, path: Path) -> TelemetrySession:
        """Parse `path` into a validated `TelemetrySession` or raise `TelemetryParseError`."""


class ParserRegistry:
    """Ordered registry of telemetry parsers with extension & magic-byte dispatch."""

    def __init__(self) -> None:
        self._parsers: list[BaseTelemetryParser] = []

    def register(self, parser: BaseTelemetryParser) -> None:
        self._parsers.append(parser)

    def supported_extensions(self) -> tuple[str, ...]:
        exts: list[str] = []
        for p in self._parsers:
            for e in p.extensions:
                if e not in exts:
                    exts.append(e)
        return tuple(exts)

    def parse_file(self, filepath: str | Path) -> TelemetrySession:
        p = Path(filepath)
        if not p.exists() or not p.is_file():
            raise TelemetryParseError(f"File telemetria non trovato: {p.name}")
        size = p.stat().st_size
        if size <= 0:
            raise TelemetryParseError(f"Il file '{p.name}' è vuoto (0 byte).")
        if size > 250 * 1024 * 1024:
            raise TelemetryParseError(f"Il file '{p.name}' supera il limite massimo supportato (250 MB).")

        suffix = p.suffix.lower()
        if suffix == ".drk":
            raise TelemetryParseError(
                "Il formato legacy AiM '.drk' (Race Studio 2) utilizza una struttura binaria proprietaria "
                "non documentata. Esporta la sessione da Race Studio in formato '.csv' (Race Studio 2/3 CSV) "
                "oppure usa i file nativi '.xrk' / '.xrz' da MyChron 5/6 e Race Studio 3."
            )

        with open(p, "rb") as fh:
            head = fh.read(4096)

        # 1. Exact extension + magic match
        for parser in self._parsers:
            if parser.can_parse(p, head):
                return parser.parse(p)

        exts_str = ", ".join(self.supported_extensions())
        raise TelemetryParseError(
            f"Formato file non supportato o non riconosciuto per '{p.name}'. "
            f"Formati supportati: {exts_str}."
        )
