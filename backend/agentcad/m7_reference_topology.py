from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .m7_diagram_spec import DiagramConnection, DiagramEntity, DiagramSpec
from .symbols import SymbolRegistry

SOURCE_SHA256 = "5e62ec5c691dacf7a03e52f9ee89497380c0e59a9d16cc4dd69b14d1e4959bd9"


class ReferenceTopologyError(ValueError):
    pass


@lru_cache(maxsize=1)
def _reference() -> dict[str, Any]:
    path = Path(__file__).parent / "data" / "gas_system_topology.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["source"]["sha256"] != SOURCE_SHA256:
        raise ReferenceTopologyError("reference_topology_source_mismatch")
    return data


def _definition(registry: SymbolRegistry, symbol_key: str) -> Any:
    definition = registry.get(symbol_key)
    source = definition.metadata.get("source", {})
    if source.get("sha256") != SOURCE_SHA256:
        raise ReferenceTopologyError(f"reference_symbol_source_mismatch:{symbol_key}")
    return definition


def _require_port(definition: Any, port_id: str) -> None:
    if port_id not in {port.id for port in definition.ports}:
        raise ReferenceTopologyError(f"reference_port_missing:{definition.key}.{port_id}")


def expand_reference_diagram(
    spec: DiagramSpec, *, registry: SymbolRegistry | None = None
) -> tuple[DiagramSpec, list[str]]:
    """Expand only exact source-symbol pairs from the reviewed local reference segment."""

    registry = registry or SymbolRegistry()
    base_entities: list[DiagramEntity] = []
    for entity in spec.entities:
        try:
            definition = _definition(registry, entity.symbol_key)
        except (KeyError, ReferenceTopologyError):
            base_entities.append(entity)
            continue
        aliases = set(definition.metadata.get("match_terms", []))
        if entity.name.strip() in aliases:
            entity = entity.model_copy(update={"name": definition.name})
        base_entities.append(entity)
    entities = {entity.engineering_id: entity for entity in base_entities}
    used_tags = {entity.tag for entity in base_entities}
    added: list[DiagramEntity] = []
    connections: list[DiagramConnection] = []
    evidence: list[str] = []
    matched_hosts: set[str] = set()
    matched = False

    def entity_for(reference: str, source: DiagramEntity, target: DiagramEntity, insertions: dict[str, DiagramEntity]) -> DiagramEntity:
        if reference == "source":
            return source
        if reference == "target":
            return target
        return insertions[reference]

    for connection in spec.connections:
        source = entities[connection.source_engineering_id]
        target = entities[connection.target_engineering_id]
        pattern = next(
            (
                item
                for item in _reference()["patterns"]
                if item["source_symbol_key"] == source.symbol_key
                and item["target_symbol_key"] == target.symbol_key
            ),
            None,
        )
        if pattern is None:
            connections.append(connection)
            continue
        matched = True
        _definition(registry, source.symbol_key)
        _definition(registry, target.symbol_key)
        insertions: dict[str, DiagramEntity] = {}
        for row in pattern["insertions"]:
            definition = _definition(registry, row["symbol_key"])
            generated_tag = row["generated_tag"]
            suffix = 2
            while generated_tag in used_tags:
                generated_tag = f"{row['generated_tag']}-{suffix:02d}"
                suffix += 1
            used_tags.add(generated_tag)
            entity = DiagramEntity(
                engineering_id=f"ref_{connection.engineering_id}_{row['id']}",
                kind="equipment",
                system_id=source.system_id,
                tag=generated_tag,
                name=definition.name,
                equipment_class=definition.category,
                symbol_key=definition.key,
            )
            if entity.engineering_id in entities:
                raise ReferenceTopologyError(f"reference_entity_id_conflict:{entity.engineering_id}")
            insertions[row["id"]] = entity
            added.append(entity)
        for index, row in enumerate(pattern["segments"], start=1):
            source_entity = entity_for(row["source"], source, target, insertions)
            target_entity = entity_for(row["target"], source, target, insertions)
            _require_port(registry.get(source_entity.symbol_key), row["source_port"])
            _require_port(registry.get(target_entity.symbol_key), row["target_port"])
            connections.append(
                DiagramConnection(
                    engineering_id=f"{connection.engineering_id}_{index:02d}",
                    source_engineering_id=source_entity.engineering_id,
                    target_engineering_id=target_entity.engineering_id,
                    source_port_id=row["source_port"],
                    target_port_id=row["target_port"],
                    medium=connection.medium,
                    tag=connection.tag,
                    nominal_diameter=row.get("nominal_diameter", ""),
                )
            )
            evidence.append(
                f"source_sha256={SOURCE_SHA256};{connection.engineering_id}_{index:02d};"
                f"handles={','.join(row['source_handles'])}"
            )
            if row.get("diameter_evidence"):
                diameter = row["diameter_evidence"]
                evidence.append(
                    f"source_sha256={SOURCE_SHA256};{connection.engineering_id}_{index:02d};"
                    f"nominal_diameter={diameter['text']};text_handle={diameter['text_handle']}"
                )
        attachment_host_symbols = {
            row["host_symbol_key"] for row in _reference()["attachments"]
        }
        matched_hosts.update(
            entity.engineering_id
            for entity in (source, target)
            if entity.symbol_key in attachment_host_symbols
        )

    if not matched:
        return spec, []

    existing_ids = {*entities, *(entity.engineering_id for entity in added)}
    for attachment in _reference()["attachments"]:
        hosts = [
            entity
            for entity in [*entities.values(), *added]
            if entity.engineering_id in matched_hosts
            and entity.symbol_key == attachment["host_symbol_key"]
        ]
        for host in sorted(hosts, key=lambda entity: entity.engineering_id):
            engineering_id = f"ref_pt_{host.engineering_id}"
            if engineering_id in existing_ids:
                continue
            definition = _definition(registry, attachment["symbol_key"])
            _require_port(registry.get(host.symbol_key), attachment["source_port"])
            _require_port(definition, attachment["instrument_port"])
            generated_tag = attachment["generated_tag"]
            suffix = 2
            while generated_tag in used_tags:
                generated_tag = f"{attachment['generated_tag']}-{suffix:02d}"
                suffix += 1
            used_tags.add(generated_tag)
            added.append(
                DiagramEntity(
                    engineering_id=engineering_id,
                    kind="instrument",
                    system_id=host.system_id,
                    tag=generated_tag,
                    name=definition.name,
                    instrument_type=attachment["instrument_type"],
                    measurement=attachment["measurement"],
                    symbol_key=definition.key,
                    host_engineering_id=host.engineering_id,
                )
            )
            existing_ids.add(engineering_id)
            evidence.append(
                f"source_sha256={SOURCE_SHA256};{engineering_id};"
                f"handles={','.join(attachment['evidence_handles'])}"
            )

    expanded = spec.model_copy(
        update={"entities": [*base_entities, *added], "connections": connections}
    )
    problems = expanded.problems()
    if problems:
        raise ReferenceTopologyError("; ".join(problems))
    return expanded, evidence


__all__ = ["SOURCE_SHA256", "ReferenceTopologyError", "expand_reference_diagram"]
