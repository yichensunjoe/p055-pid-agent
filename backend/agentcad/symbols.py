from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from pydantic import ValidationError

from .models import SymbolDefinition, SymbolMigration, SymbolPort

HIDDEN_BUILTIN_SYMBOL_KEYS: dict[str, frozenset[str]] = {
    "symbols.json": frozenset({"system_interface"}),
    "standard_symbols.json": frozenset(
        {
            "off_page_connector",
            "flow_transmitter",
            "level_transmitter",
            "diamond_decision",
            "parallelogram_io",
            "cube_cabinet",
            "cylinder_vessel",
            "callout_bubble",
            "block_arrow_right",
            "octagon_box",
        }
    ),
    "gas_system_symbols.json": frozenset(
        {
            "dwg_gas_control_valve_6q1c15",
            "dwg_gas_control_valve_6q3c15",
            "dwg_gas_diaphragm_actuator",
            "dwg_gas_proportioning_pump",
            "dwg_gas_field_instrument_disc",
            "dwg_gas_pressure_transmitter",
            "dwg_gas_globe_valve",
            "dwg_gas_check_valve",
            "dwg_gas_fan_blower",
            "dwg_gas_pressure_regulator",
            "dwg_gas_manual_t_handle_valve",
            "dwg_gas_vertical_diaphragm_valve",
            "dwg_gas_angle_three_way_valve",
        }
    ),
}


def port_side(width: float, height: float, x: float, y: float) -> str:
    """Which box side a port sits on: the single canonical side rule.

    Nearest edge wins; a port within ``max(1, 8% of the short side)`` of that edge
    belongs to it, anything further in is ``interior``. Port selection, the prompt
    catalog and every renderer read this one implementation -- a second top/side
    rule is exactly how "left" quietly becomes "top" somewhere else.
    """

    distances = {
        "left": abs(x),
        "right": abs(width - x),
        "top": abs(y),
        "bottom": abs(height - y),
    }
    side, distance = min(distances.items(), key=lambda item: (item[1], item[0]))
    tolerance = max(1.0, min(width, height) * 0.08)
    return side if distance <= tolerance else "interior"


class SymbolCatalogLoadError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        path: Path,
        entry_index: int | None = None,
        symbol_key: str | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.path = path
        self.entry_index = entry_index
        self.symbol_key = symbol_key


def _declared_migrations(
    symbol: SymbolDefinition, file_path: Path, entry_index: int
) -> list[SymbolMigration]:
    declarations = symbol.metadata.get("migrations", [])
    if not isinstance(declarations, list):
        raise SymbolCatalogLoadError(
            "SYMBOL_MIGRATION_INVALID",
            f"migrations for {symbol.key!r} must be a list",
            path=file_path,
            entry_index=entry_index,
            symbol_key=symbol.key,
        )
    migrations: list[SymbolMigration] = []
    target_port_ids = {port.id for port in symbol.ports}
    for declaration in declarations:
        source_key = declaration.get("from") if isinstance(declaration, dict) else None
        if (
            not isinstance(source_key, str)
            or not source_key.strip()
            or source_key.strip() != source_key
            or set(declaration) - {"from", "port_mapping"}
        ):
            raise SymbolCatalogLoadError(
                "SYMBOL_MIGRATION_INVALID",
                f"invalid migration declaration for {symbol.key!r}",
                path=file_path,
                entry_index=entry_index,
                symbol_key=source_key if isinstance(source_key, str) else symbol.key,
            )
        port_mapping = declaration.get("port_mapping", {})
        if not isinstance(port_mapping, dict) or any(
            not isinstance(old, str)
            or not old.strip()
            or old.strip() != old
            or not isinstance(new, str)
            or not new.strip()
            or new.strip() != new
            for old, new in port_mapping.items()
        ):
            raise SymbolCatalogLoadError(
                "SYMBOL_MIGRATION_INVALID",
                f"invalid port mapping for {source_key!r}",
                path=file_path,
                entry_index=entry_index,
                symbol_key=source_key,
            )
        unknown_targets = sorted(set(port_mapping.values()) - target_port_ids)
        if unknown_targets:
            raise SymbolCatalogLoadError(
                "SYMBOL_MIGRATION_PORT_INVALID",
                f"migration {source_key!r} targets unknown ports: {unknown_targets}",
                path=file_path,
                entry_index=entry_index,
                symbol_key=source_key,
            )
        migrations.append(
            SymbolMigration.model_validate(
                {
                    "from": source_key,
                    "to_key": symbol.key,
                    "port_mapping": port_mapping,
                }
            )
        )
    return migrations


_ParsedFileEntry = tuple[SymbolDefinition, tuple[tuple[SymbolMigration, int], ...]]


@lru_cache(maxsize=64)
def _parse_symbol_file_cached(
    file_name: str,
    content_digest: bytes,
    raw_payload: str,
    error_path_str: str,
) -> tuple[_ParsedFileEntry, ...]:
    """Parse and validate a symbol catalog JSON payload once per exact content digest."""

    del file_name, content_digest
    file_path = Path(error_path_str)
    try:
        payload = json.loads(raw_payload)
    except json.JSONDecodeError as exc:
        raise SymbolCatalogLoadError(
            "SYMBOL_FILE_JSON_INVALID",
            (
                "symbol file is not valid JSON at "
                f"line {exc.lineno}, column {exc.colno}"
            ),
            path=file_path,
        ) from exc
    if isinstance(payload, dict):
        entries = payload.get("symbols", payload)
        library_metadata = payload.get("library", {})
    else:
        entries = payload
        library_metadata = {}
    if not isinstance(entries, list):
        raise SymbolCatalogLoadError(
            "SYMBOL_FILE_ENTRIES_INVALID",
            "symbol file must contain a top-level list or a 'symbols' list",
            path=file_path,
        )
    if not isinstance(library_metadata, dict):
        raise SymbolCatalogLoadError(
            "SYMBOL_LIBRARY_METADATA_INVALID",
            "symbol library metadata must be an object",
            path=file_path,
        )
    file_keys: set[str] = set()
    parsed_entries: list[_ParsedFileEntry] = []
    for entry_index, raw in enumerate(entries):
        try:
            symbol = SymbolDefinition.model_validate(raw)
        except ValidationError as exc:
            first = exc.errors(
                include_url=False,
                include_context=False,
                include_input=False,
            )[0]
            location = ".".join(str(item) for item in first["loc"]) or "entry"
            raise SymbolCatalogLoadError(
                "SYMBOL_FILE_SCHEMA_INVALID",
                (
                    f"symbol entry {entry_index} is invalid at "
                    f"{location}: {first['msg']}"
                ),
                path=file_path,
                entry_index=entry_index,
            ) from exc
        if symbol.key in file_keys:
            raise SymbolCatalogLoadError(
                "SYMBOL_FILE_DUPLICATE_KEY",
                (
                    f"symbol key {symbol.key!r} appears more than once "
                    "in the same file"
                ),
                path=file_path,
                entry_index=entry_index,
                symbol_key=symbol.key,
            )
        file_keys.add(symbol.key)
        if library_metadata:
            symbol = symbol.model_copy(
                update={
                    "metadata": {
                        "library": library_metadata,
                        **symbol.metadata,
                    }
                }
            )
        declared = tuple(
            (migration, entry_index)
            for migration in _declared_migrations(symbol, file_path, entry_index)
        )
        parsed_entries.append((symbol, declared))
    return tuple(parsed_entries)


class SymbolRegistry:
    def __init__(self, search_paths: list[Path] | None = None):
        package_data = Path(__file__).parent / "data"
        builtin_paths = [
            package_data / "symbols.json",
            package_data / "standard_symbols.json",
            package_data / "flow_symbols.json",
            package_data / "gas_system_symbols.json",
        ]
        configured = os.getenv("PID_AGENT_SYMBOL_PATHS", os.getenv("AGENTCAD_SYMBOL_PATHS", ""))
        env_paths = [Path(item) for item in configured.split(os.pathsep) if item]
        self._search_paths = [*builtin_paths, *env_paths, *(search_paths or [])]
        self._symbols: dict[str, SymbolDefinition] = {}
        self._hidden_keys: set[str] = set()
        self._migrations: dict[str, SymbolMigration] = {}
        self._visible_symbols: tuple[SymbolDefinition, ...] = ()
        self._fingerprint_cache: str | None = None
        self._prompt_catalog_cache: str | None = None
        self._bounds_cache: dict[str, tuple[float, float]] = {}
        self._port_map_cache: dict[str, Mapping[str, SymbolPort]] = {}
        self._port_side_cache: dict[str, Mapping[str, str]] = {}
        self._normalized_port_cache: dict[str, Mapping[str, tuple[float, float]]] = {}
        self.reload()

    def reload(self) -> None:
        symbols: dict[str, SymbolDefinition] = {}
        hidden_keys: set[str] = set()
        migration_candidates: dict[str, list[tuple[SymbolMigration, Path, int]]] = {}
        for path in self._search_paths:
            if not path.exists():
                continue
            files = sorted(path.glob("*.json")) if path.is_dir() else [path]
            for file_path in files:
                try:
                    raw_bytes = file_path.read_bytes()
                    raw_payload = raw_bytes.decode("utf-8")
                except (OSError, UnicodeError) as exc:
                    raise SymbolCatalogLoadError(
                        "SYMBOL_FILE_READ_FAILED",
                        f"could not read symbol file: {exc}",
                        path=file_path,
                    ) from exc
                digest = hashlib.blake2b(raw_bytes, digest_size=20).digest()
                parsed_entries = _parse_symbol_file_cached(
                    file_path.name,
                    digest,
                    raw_payload,
                    str(file_path),
                )
                hidden_for_file = HIDDEN_BUILTIN_SYMBOL_KEYS.get(file_path.name, frozenset())
                for symbol, declared in parsed_entries:
                    symbols[symbol.key] = symbol
                    migration_candidates[symbol.key] = [
                        (migration, file_path, entry_index)
                        for migration, entry_index in declared
                    ]
                    if symbol.key in hidden_for_file:
                        hidden_keys.add(symbol.key)
                    else:
                        hidden_keys.discard(symbol.key)
        migrations: dict[str, SymbolMigration] = {}
        for target_key in symbols:
            for migration, file_path, entry_index in migration_candidates.get(target_key, []):
                if migration.from_key in symbols or migration.from_key in migrations:
                    raise SymbolCatalogLoadError(
                        "SYMBOL_MIGRATION_CONFLICT",
                        f"migration source {migration.from_key!r} is duplicated or still active",
                        path=file_path,
                        entry_index=entry_index,
                        symbol_key=migration.from_key,
                    )
                migrations[migration.from_key] = migration

        bounds_cache: dict[str, tuple[float, float]] = {}
        port_map_cache: dict[str, Mapping[str, SymbolPort]] = {}
        port_side_cache: dict[str, Mapping[str, str]] = {}
        normalized_port_cache: dict[str, Mapping[str, tuple[float, float]]] = {}
        for key, symbol in symbols.items():
            w = float(symbol.width)
            h = float(symbol.height)
            bounds_cache[key] = (w, h)
            port_map_cache[key] = MappingProxyType({port.id: port for port in symbol.ports})
            port_side_cache[key] = MappingProxyType(
                {port.id: port_side(w, h, port.x, port.y) for port in symbol.ports}
            )
            normalized_port_cache[key] = MappingProxyType(
                {port.id: (float(port.x) / w, float(port.y) / h) for port in symbol.ports}
            )

        self._symbols = symbols
        self._hidden_keys = hidden_keys
        self._migrations = migrations
        self._visible_symbols = tuple(
            sorted(
                (symbol for key, symbol in symbols.items() if key not in hidden_keys),
                key=lambda item: (item.category, item.name),
            )
        )
        self._fingerprint_cache = None
        self._prompt_catalog_cache = None
        self._bounds_cache = bounds_cache
        self._port_map_cache = port_map_cache
        self._port_side_cache = port_side_cache
        self._normalized_port_cache = normalized_port_cache

    def fingerprint(self) -> str:
        """A stable hash of the catalog validators actually consult.

        Validation evidence binds the document hash and the profile fingerprint, but the
        drafting and graph checks also read this catalog: the same drawing can produce
        different findings after a symbol is added, edited or hidden. Without this, two
        runs that disagree would look unreproducible (remote baseline R2 §3.4). Hidden
        keys are excluded because nothing can reference them.
        """

        if self._fingerprint_cache is None:
            payload = [
                {"key": key, **symbol.model_dump(mode="json")}
                for key, symbol in sorted(self._symbols.items())
                if key not in self._hidden_keys
            ]
            canonical = json.dumps(
                payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            )
            self._fingerprint_cache = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return self._fingerprint_cache

    def list(self) -> list[SymbolDefinition]:
        return list(self._visible_symbols)

    def exists(self, key: str) -> bool:
        """Whether the catalogue defines this key at all, hidden or not."""

        return key in self._symbols

    def is_hidden(self, key: str) -> bool:
        """Whether the key is defined but withheld from the model's catalogue listing.

        ``list()`` excludes these, so ``as_prompt_catalog`` never shows them and a model can
        only use one by already knowing the key. Distinguishing this from "not defined" is
        the whole point of the audit: a suppressed-but-renderable symbol is a visibility bug
        with a one-line fix, while a key that does not exist is a catalogue gap.
        """

        return key in self._hidden_keys

    def migration_for(self, key: str) -> SymbolMigration | None:
        """Return an explicitly declared migration without making the old key an alias."""

        return self._migrations.get(key)

    def get(self, key: str) -> SymbolDefinition:
        try:
            return self._symbols[key]
        except KeyError as exc:
            raise KeyError(f"unknown symbol: {key}") from exc

    def bounds(self, key: str) -> tuple[float, float]:
        """O(1) read-only ``(width, height)`` intrinsic bounding box for ``key``."""

        try:
            return self._bounds_cache[key]
        except KeyError as exc:
            raise KeyError(f"unknown symbol: {key}") from exc

    def port_map(self, key: str) -> Mapping[str, SymbolPort]:
        """O(1) read-only ``port_id -> SymbolPort`` mapping for ``key``."""

        try:
            return self._port_map_cache[key]
        except KeyError as exc:
            raise KeyError(f"unknown symbol: {key}") from exc

    def port(self, key: str, port_id: str) -> SymbolPort | None:
        """O(1) read-only single port lookup by ``(key, port_id)``."""

        return self.port_map(key).get(port_id)

    def port_sides(self, key: str) -> Mapping[str, str]:
        """O(1) read-only ``port_id -> canonical side`` mapping for ``key``."""

        try:
            return self._port_side_cache[key]
        except KeyError as exc:
            raise KeyError(f"unknown symbol: {key}") from exc

    def normalized_ports(self, key: str) -> Mapping[str, tuple[float, float]]:
        """O(1) read-only ``port_id -> (x / width, y / height)`` anchor ratios for ``key``."""

        try:
            return self._normalized_port_cache[key]
        except KeyError as exc:
            raise KeyError(f"unknown symbol: {key}") from exc

    def as_prompt_catalog(self) -> str:
        if self._prompt_catalog_cache is not None:
            return self._prompt_catalog_cache
        rows = [
            "Catalog and selection contract:",
            "- Match the user's exact equipment and valve function; never use a visually similar generic symbol when an exact catalog symbol exists.",
            "- ball_valve: explicit ball valve or generic quick isolation only; gate_valve: gate/full-bore isolation; globe_valve: globe/manual throttling; control_valve: actuated process control; check_valve: one-way non-return; butterfly_valve: butterfly/large-line isolation; needle_valve: instrument root or fine throttling; safety_relief_valve: overpressure protection.",
            "- Port direction is process semantics. Forward flow is out/bidirectional → in/bidirectional. Port side is spatial geometry and controls how the pipe must leave/approach the symbol.",
            "- Build connectivity with real ports and semantic connectors; never draw decorative pipes or standalone arrow text.",
            "- Use off_page_connector_in/out for cross-drawing boundaries. Pair opposite directions with reciprocal properties.target_document_id; when several peers share a target, declare the same unique properties.connection_id on each matching pair.",
            "- For legacy symbols, use only explicit metadata.migrations to drive replace_symbol with the current key and declared port_mapping; never treat a legacy key as a current symbol or infer a lookalike replacement.",
            "- Preserve unrelated elements, document identity and expected_revision.",
            "",
            "Available symbols:",
        ]
        for symbol in self._visible_symbols:
            sides = self._port_side_cache[symbol.key]
            ports = ", ".join(
                f"{port.id}:{port.name}[flow={port.direction},medium={port.medium},"
                f"side={sides[port.id]},offset=({port.x},{port.y})]"
                for port in symbol.ports
            ) or "none"
            capabilities = ", ".join(
                f"{key}={value}"
                for key, value in symbol.metadata.items()
                if key in {"capability", "opc_direction"}
            )
            suffix = f"; capabilities={capabilities}" if capabilities else ""
            migrations = symbol.metadata.get("migrations")
            if migrations:
                suffix += f"; migrations={json.dumps(migrations, ensure_ascii=False, sort_keys=True)}"
            rows.append(
                f"- {symbol.key}: {symbol.name} / {symbol.category}; "
                f"size={symbol.width}x{symbol.height}; ports={ports}{suffix}; {symbol.description}"
            )
        self._prompt_catalog_cache = "\n".join(rows)
        return self._prompt_catalog_cache
