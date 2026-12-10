"""Deterministic, evidence-bearing ledger for natural-language drawing requirements."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from .device_phrases import (
    embedded_device_declaration,
    extract_tags,
    replace_target,
    split_clauses,
)
from .m7_attachment_targets import instrument_land_port_id, resolve_attachment_target
from .m7_diagram_spec import DiagramSpec
from .models import Document
from .requirement_models import RequirementLedgerEntry, RequirementStatus


def _entry(
    *,
    source: str,
    kind: str,
    status: RequirementStatus,
    reason: str,
    object_ids: Sequence[str] = (),
    evidence: dict[str, Any] | None = None,
) -> RequirementLedgerEntry:
    evidence = evidence or {}
    identity = json.dumps(
        {"source": source, "kind": kind, "object_ids": list(object_ids), "evidence": evidence},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return RequirementLedgerEntry(
        requirement_id="req_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20],
        source_requirement=source,
        kind=kind,
        status=status,
        reason_code=reason,
        object_ids=list(object_ids),
        evidence=evidence,
    )


def requirements_payload(entries: Sequence[RequirementLedgerEntry]) -> list[dict[str, Any]]:
    return [entry.model_dump(mode="json") for entry in entries]


def _unique_ids(
    entries: Sequence[RequirementLedgerEntry],
) -> tuple[RequirementLedgerEntry, ...]:
    result: list[RequirementLedgerEntry] = []
    used: set[str] = set()
    for index, entry in enumerate(entries):
        requirement_id = entry.requirement_id
        if requirement_id in used:
            requirement_id = "req_" + hashlib.sha256(
                f"{entry.requirement_id}:{index}".encode()
            ).hexdigest()[:20]
            while requirement_id in used:
                requirement_id = "req_" + hashlib.sha256(
                    f"{requirement_id}:{index}".encode()
                ).hexdigest()[:20]
            entry = entry.model_copy(update={"requirement_id": requirement_id})
        used.add(requirement_id)
        result.append(entry)
    return tuple(result)


def fallback_requirement_ledger(
    source: str,
    *,
    status: RequirementStatus,
    reason_code: str,
) -> tuple[RequirementLedgerEntry, ...]:
    from .m7_text_planner import _expand_device_add_enumeration

    entries: list[RequirementLedgerEntry] = []
    for clause in split_clauses(source):
        if clause.kind == "add":
            for expanded, tag in _expand_device_add_enumeration(clause):
                entries.append(
                    _entry(
                        source=expanded.text,
                        kind="add",
                        status=status,
                        reason=reason_code,
                        evidence={"enumerated": True, "tag": tag} if tag else {},
                    )
                )
            continue
        if clause.kind == "connect":
            declared = embedded_device_declaration(clause, existing_tags=frozenset())
            if declared is not None:
                tag, _phrase = declared
                entries.append(
                    _entry(
                        source=clause.text,
                        kind="add",
                        status=status,
                        reason=reason_code,
                        evidence={"embedded": True, "tag": tag},
                    )
                )
        entries.append(
            _entry(source=clause.text, kind=clause.kind, status=status, reason=reason_code)
        )
    return _unique_ids(entries)


def _attachment_requirement(
    entity,
    *,
    final_entities,
    base_entities,
    symbols,
    gap=None,
):
    final = final_entities.get(entity.engineering_id)
    if final is not None and final.kind != "instrument":
        return None
    if final is None and gap is None:
        return None
    host_tag = entity.host_tag or str((gap or {}).get("host_tag", ""))
    host_id = final.host_engineering_id if final is not None else ""
    if not host_id:
        host = next(
            (
                item
                for item in [*final_entities.values(), *base_entities.values()]
                if item.tag == host_tag
            ),
            None,
        )
        host_id = host.engineering_id if host is not None else ""
    evidence = {
        "instrument_tag": entity.tag,
        "host_tag": host_tag,
        "instrument_engineering_id": entity.engineering_id,
        "host_engineering_id": host_id,
        "attached": False,
    }
    object_ids = [entity.engineering_id] + ([host_id] if host_id else [])
    if gap is not None:
        evidence.update(
            {
                "reason": gap.get("reason", ""),
                "candidates": list(gap.get("candidates", [])),
            }
        )
        return _entry(
            source=entity.source_clause or entity.phrase,
            kind="attachment",
            status="needs_confirmation",
            reason=str(gap.get("code") or "instrument_attachment_ambiguity"),
            object_ids=object_ids,
            evidence=evidence,
        )
    if final is None or not final.host_engineering_id:
        return _entry(
            source=entity.source_clause or entity.phrase,
            kind="attachment",
            status="undelivered",
            reason="attachment_host_not_declared",
            object_ids=object_ids,
            evidence=evidence,
        )
    host = final_entities.get(final.host_engineering_id)
    if host is None:
        return _entry(
            source=entity.source_clause or entity.phrase,
            kind="attachment",
            status="undelivered",
            reason="attachment_host_not_delivered",
            object_ids=object_ids,
            evidence=evidence,
        )
    evidence["attached"] = True
    if symbols is not None:
        try:
            host_ports = tuple(port.id for port in symbols.get(host.symbol_key).ports)
            instrument_ports = tuple(port.id for port in symbols.get(final.symbol_key).ports)
        except KeyError:
            host_ports = ()
            instrument_ports = ()
        resolution = resolve_attachment_target(
            instrument_tag=final.tag,
            instrument_symbol_key=final.symbol_key,
            host_tag=host.tag,
            host_symbol_key=host.symbol_key,
            host_port_ids=host_ports,
            instrument_port_ids=instrument_ports,
        )
        evidence.update(
            {
                "host_symbol_key": host.symbol_key,
                "host_port_id": resolution.resolved_port_id or "",
                "candidates": list(resolution.candidates),
            }
        )
        if not resolution.resolved:
            evidence["attached"] = False
            evidence["reason"] = resolution.reason
            return _entry(
                source=entity.source_clause or entity.phrase,
                kind="attachment",
                status="needs_confirmation",
                reason=resolution.ambiguity_code or "instrument_attachment_ambiguity",
                object_ids=object_ids,
                evidence=evidence,
            )
        evidence["instrument_port_id"] = instrument_land_port_id(
            final.symbol_key, instrument_ports
        )
    return _entry(
        source=entity.source_clause or entity.phrase,
        kind="attachment",
        status="fulfilled",
        reason="attached",
        object_ids=object_ids,
        evidence=evidence,
    )


def _utility_requirements(spec: DiagramSpec, symbols) -> list[RequirementLedgerEntry]:
    symbol_keys: dict[str, str] = {}
    port_order: dict[str, list[str]] = {}
    port_directions: dict[str, dict[str, str]] = {}
    for entity in spec.entities:
        try:
            definition = symbols.get(entity.symbol_key)
        except KeyError:
            continue
        symbol_keys[entity.engineering_id] = definition.key
        directions = {
            port.id: port.direction
            for port in definition.ports
            if port.direction in {"in", "out"} and port.medium.strip().casefold() == "utility"
        }
        if {"in", "out"}.issubset(set(directions.values())):
            port_directions[entity.engineering_id] = directions
            port_order[entity.engineering_id] = [
                port.id for port in definition.ports if port.id in directions
            ]

    actual: dict[str, list[tuple[Any, str, str, str]]] = {}
    for connection in spec.connections:
        for role, entity_id, port_id, other_id in (
            (
                "source",
                connection.source_engineering_id,
                connection.source_port_id,
                connection.target_engineering_id,
            ),
            (
                "target",
                connection.target_engineering_id,
                connection.target_port_id,
                connection.source_engineering_id,
            ),
        ):
            if port_id in port_directions.get(entity_id, {}):
                actual.setdefault(entity_id, []).append((connection, role, port_id, other_id))

    entries: list[RequirementLedgerEntry] = []
    for entity in spec.entities:
        connections = actual.get(entity.engineering_id, [])
        if not connections:
            continue
        required = port_order[entity.engineering_id]
        directions = port_directions[entity.engineering_id]
        connected: list[str] = []
        invalid_connections: set[str] = set()
        boundary_errors: list[dict[str, str]] = []
        boundary_ids: set[str] = set()
        medium_missing: set[str] = set()
        invalid_medium: set[str] = set()
        for connection, role, port_id, other_id in connections:
            direction = directions[port_id]
            expected_role = "target" if direction == "in" else "source"
            expected_boundary = (
                "off_page_connector_in" if direction == "in" else "off_page_connector_out"
            )
            actual_boundary = symbol_keys.get(other_id, "")
            boundary_ok = role == expected_role and actual_boundary == expected_boundary
            if actual_boundary in {"off_page_connector_in", "off_page_connector_out"}:
                boundary_ids.add(other_id)
            if not boundary_ok:
                invalid_connections.add(connection.engineering_id)
                boundary_errors.append(
                    {
                        "connection_id": connection.engineering_id,
                        "port_id": port_id,
                        "expected_role": expected_role,
                        "actual_role": role,
                        "expected_boundary": expected_boundary,
                        "actual_boundary": actual_boundary,
                    }
                )
            elif port_id not in connected:
                connected.append(port_id)
            medium = connection.medium.strip()
            normalized_medium = medium.casefold().replace("-", "_")
            if not normalized_medium:
                medium_missing.add(connection.engineering_id)
            elif normalized_medium in {"process", "instrument"}:
                invalid_medium.add(connection.engineering_id)
        connected.sort(key=required.index)
        missing = [port_id for port_id in required if port_id not in connected]
        connection_ids = sorted({connection.engineering_id for connection, _, _, _ in connections})
        if invalid_connections:
            status: RequirementStatus = "undelivered"
            reason = "utility_boundary_invalid"
        elif invalid_medium:
            status = "undelivered"
            reason = "utility_medium_invalid"
        elif medium_missing:
            status = "undelivered"
            reason = "utility_medium_missing"
        elif missing:
            status = "undelivered"
            reason = "utility_incomplete"
        else:
            status = "fulfilled"
            reason = "utility_connected"
        entries.append(
            _entry(
                source=f"{entity.tag or entity.engineering_id} 公用工程",
                kind="utility",
                status=status,
                reason=reason,
                object_ids=[entity.engineering_id, *connection_ids],
                evidence={
                    "required_port_ids": required,
                    "connected_port_ids": connected,
                    "missing_port_ids": missing,
                    "connection_ids": connection_ids,
                    "invalid_connection_ids": sorted(invalid_connections),
                    "boundary_errors": boundary_errors,
                    "boundary_ids": sorted(boundary_ids),
                    "mediums": sorted(
                        {connection.medium.strip() for connection, _, _, _ in connections if connection.medium.strip()}
                    ),
                    "medium_missing_connection_ids": sorted(medium_missing),
                    "invalid_medium_connection_ids": sorted(invalid_medium),
                },
            )
        )
    return entries


def connection_path(spec: DiagramSpec, source_id: str, target_id: str):
    """An actual directed path through the final topology, or empty when none exists."""

    ordered = sorted(spec.connections, key=lambda connection: connection.engineering_id)
    queue = [(source_id, ())]
    visited = {source_id}
    while queue:
        node_id, path = queue.pop(0)
        for connection in ordered:
            if connection.source_engineering_id != node_id:
                continue
            next_path = (*path, connection)
            if connection.target_engineering_id == target_id:
                return next_path
            if connection.target_engineering_id not in visited:
                visited.add(connection.target_engineering_id)
                queue.append((connection.target_engineering_id, next_path))
    return ()


def with_requirement_ledger(
    planned,
    *,
    source: str,
    base_spec: DiagramSpec | None = None,
    symbols=None,
):
    entries: list[RequirementLedgerEntry] = []
    final_entities = {entity.engineering_id: entity for entity in planned.spec.entities}
    final_connections = {connection.engineering_id: connection for connection in planned.spec.connections}
    base_entities = {
        entity.engineering_id: entity
        for entity in (base_spec.entities if base_spec is not None else [])
    }

    for entity in planned.entities:
        duplicate = any(existing.tag == entity.tag for existing in base_entities.values())
        evidence = {
            "engineering_id": entity.engineering_id,
            "tag": entity.tag,
            "symbol_key": entity.chosen_symbol_key,
            "candidate_symbols": [candidate.key for candidate in entity.candidates],
            "delivered": entity.engineering_id in final_entities and not duplicate,
        }
        if duplicate:
            status: RequirementStatus = "rejected"
            reason = "duplicate_tag"
        elif entity.engineering_id in final_entities:
            status = "fulfilled"
            reason = "delivered"
        elif entity.catalog_gap:
            status = "rejected"
            reason = "catalog_gap"
        elif not entity.resolved and entity.candidates:
            status = "needs_confirmation"
            reason = "symbol_choice_unresolved"
        elif not entity.resolved:
            status = "undelivered"
            reason = "no_symbol_candidate"
        else:
            status = "undelivered"
            reason = "entity_not_delivered"
        entries.append(
            _entry(
                source=entity.source_clause or entity.phrase,
                kind="add",
                status=status,
                reason=reason,
                object_ids=[entity.engineering_id],
                evidence=evidence,
            )
        )

    for connection in planned.connections:
        final = final_connections.get(connection.engineering_id)
        path = (
            connection_path(planned.spec, *connection.chosen)
            if connection.chosen is not None and final is None
            else ()
        )
        delivered = final is not None or bool(path)
        evidence = {
            "engineering_id": connection.engineering_id,
            "source_engineering_id": connection.chosen[0] if connection.chosen else "",
            "target_engineering_id": connection.chosen[1] if connection.chosen else "",
            "candidate_pairs": [list(pair) for pair in connection.candidates],
            "delivered": delivered,
        }
        object_ids = [connection.engineering_id]
        if final is not None:
            evidence.update(
                {
                    "source_engineering_id": final.source_engineering_id,
                    "target_engineering_id": final.target_engineering_id,
                    "source_port_id": final.source_port_id,
                    "target_port_id": final.target_port_id,
                }
            )
        elif path:
            evidence.update(
                {
                    "reference_expanded": True,
                    "expanded_connection_ids": [item.engineering_id for item in path],
                    "source_port_id": path[0].source_port_id,
                    "target_port_id": path[-1].target_port_id,
                }
            )
            object_ids = [item.engineering_id for item in path]
        if delivered:
            status = "fulfilled"
            reason = "delivered"
        elif connection.chosen is None and len(connection.candidates) > 1:
            status = "needs_confirmation"
            reason = "connection_choice_unresolved"
        elif connection.chosen is None and not connection.candidates:
            status = "undelivered"
            reason = "no_connection_candidate"
        else:
            status = "undelivered"
            reason = "connection_not_delivered"
        entries.append(
            _entry(
                source=connection.phrase,
                kind="connect",
                status=status,
                reason=reason,
                object_ids=object_ids,
                evidence=evidence,
            )
        )

    connections_by_pair: dict[tuple[str, str], list[str]] = {}
    for connection in planned.spec.connections:
        connections_by_pair.setdefault(
            (connection.source_engineering_id, connection.target_engineering_id), []
        ).append(connection.engineering_id)
    for loop in planned.spec.required_loops:
        engineering_ids = list(loop.engineering_ids)
        definition_valid = (
            len(engineering_ids) >= 2
            and all(engineering_ids)
            and len(set(engineering_ids)) == len(engineering_ids)
        )
        pairs = [
            (engineering_id, engineering_ids[(index + 1) % len(engineering_ids)])
            for index, engineering_id in enumerate(engineering_ids)
        ]
        required_edges = [
            {"source_engineering_id": source_id, "target_engineering_id": target_id}
            for source_id, target_id in pairs
        ]
        missing_edges = [
            {"source_engineering_id": source_id, "target_engineering_id": target_id}
            for source_id, target_id in pairs
            if (source_id, target_id) not in connections_by_pair
        ]
        connection_ids = [
            connection_id
            for pair in pairs
            for connection_id in connections_by_pair.get(pair, [])
        ]
        closed = definition_valid and not missing_edges
        entries.append(
            _entry(
                source=loop.note or loop.loop_id,
                kind="loop",
                status="fulfilled" if closed else "undelivered",
                reason=(
                    "loop_closed"
                    if closed
                    else "loop_not_closed"
                    if definition_valid
                    else "loop_definition_invalid"
                ),
                object_ids=[loop.loop_id, *connection_ids],
                evidence={
                    "engineering_ids": engineering_ids,
                    "definition_valid": definition_valid,
                    "closed": closed,
                    "required_edges": required_edges,
                    "missing_edges": missing_edges,
                    "connection_ids": connection_ids,
                },
            )
        )

    if symbols is not None:
        entries.extend(_utility_requirements(planned.spec, symbols))

    for clause in split_clauses(source):
        if clause.kind == "add":
            if not extract_tags(clause.text) and clause.text.rstrip(" 。；;，,").endswith("系统"):
                entries.append(
                    _entry(
                        source=clause.text,
                        kind="add",
                        status="undelivered",
                        reason="system_declaration_unsupported",
                    )
                )
            continue
        if clause.kind in {"unknown", "remove_connection"}:
            entries.append(
                _entry(
                    source=clause.text,
                    kind=clause.kind,
                    status="undelivered",
                    reason=(
                        "unsupported_connection_removal"
                        if clause.kind == "remove_connection"
                        else "unsupported_clause"
                    ),
                )
            )
            continue
        if clause.kind == "remove":
            tags = extract_tags(clause.text) or [""]
            for tag in tags:
                base = next((entity for entity in base_entities.values() if entity.tag == tag), None)
                if not tag:
                    entries.append(
                        _entry(source=clause.text, kind="remove", status="undelivered", reason="missing_tag")
                    )
                    continue
                if base is None:
                    entries.append(
                        _entry(
                            source=clause.text,
                            kind="remove",
                            status="undelivered",
                            reason="tag_not_found",
                            evidence={"tag": tag},
                        )
                    )
                    continue
                if base.engineering_id in final_entities:
                    blocked_by_dependents = any(
                        entity.host_engineering_id == base.engineering_id
                        for entity in final_entities.values()
                    )
                    entries.append(
                        _entry(
                            source=clause.text,
                            kind="remove",
                            status="rejected",
                            reason=(
                                "attachment_host_has_dependents"
                                if blocked_by_dependents
                                else "delete_blocked"
                            ),
                            object_ids=[base.engineering_id],
                            evidence={"tag": tag, "removed": False},
                        )
                    )
                    continue
                entries.append(
                    _entry(
                        source=clause.text,
                        kind="remove",
                        status="fulfilled",
                        reason="removed",
                        object_ids=[base.engineering_id],
                        evidence={"tag": tag, "removed": True},
                    )
                )
            continue
        if clause.kind == "replace":
            parsed = replace_target(clause.text)
            if parsed is None:
                entries.append(
                    _entry(source=clause.text, kind="replace", status="undelivered", reason="unsupported_replacement")
                )
                continue
            tag, rest = parsed
            base = next((entity for entity in base_entities.values() if entity.tag == tag), None)
            if base is None:
                entries.append(
                    _entry(
                        source=clause.text,
                        kind="replace",
                        status="undelivered",
                        reason="tag_not_found",
                        evidence={"tag": tag},
                    )
                )
                continue
            if extract_tags(rest):
                entries.append(
                    _entry(
                        source=clause.text,
                        kind="replace",
                        status="rejected",
                        reason="replacement_rename_unsupported",
                        object_ids=[base.engineering_id],
                        evidence={"tag": tag},
                    )
                )
                continue
            final = final_entities.get(base.engineering_id)
            if final is not None and (
                final.symbol_key != base.symbol_key or final.name != base.name
            ):
                entries.append(
                    _entry(
                        source=clause.text,
                        kind="replace",
                        status="fulfilled",
                        reason="replaced",
                        object_ids=[base.engineering_id],
                        evidence={
                            "tag": tag,
                            "before_symbol_key": base.symbol_key,
                            "after_symbol_key": final.symbol_key,
                        },
                    )
                )
                continue
            entries.append(
                _entry(
                    source=clause.text,
                    kind="replace",
                    status="rejected",
                    reason="replacement_not_applied",
                    object_ids=[base.engineering_id],
                    evidence={"tag": tag},
                )
            )

    remaining_gaps = list(planned.attachment_gaps)
    for entity in planned.entities:
        if not entity.host_tag:
            continue
        gap_index = next(
            (
                index
                for index, gap in enumerate(remaining_gaps)
                if gap.get("instrument_tag") == entity.tag
                and gap.get("host_tag") == entity.host_tag
            ),
            None,
        )
        gap = remaining_gaps.pop(gap_index) if gap_index is not None else None
        attachment = _attachment_requirement(
            entity,
            final_entities=final_entities,
            base_entities=base_entities,
            symbols=symbols,
            gap=gap,
        )
        if attachment is not None:
            entries.append(attachment)

    for gap in remaining_gaps:
        instrument_tag = str(gap.get("instrument_tag", ""))
        host_tag = str(gap.get("host_tag", ""))
        instrument_id = next(
            (
                item.engineering_id
                for item in [*final_entities.values(), *base_entities.values()]
                if item.tag == instrument_tag
            ),
            "",
        )
        host_id = next(
            (
                item.engineering_id
                for item in [*final_entities.values(), *base_entities.values()]
                if item.tag == host_tag
            ),
            "",
        )
        entries.append(
            _entry(
                source=str(gap.get("source_requirement", "")) or source,
                kind="attachment",
                status="needs_confirmation",
                reason=str(gap.get("code") or "instrument_attachment_ambiguity"),
                object_ids=[item for item in (instrument_id, host_id) if item],
                evidence={
                    "instrument_tag": instrument_tag,
                    "host_tag": host_tag,
                    "instrument_engineering_id": instrument_id,
                    "host_engineering_id": host_id,
                    "attached": False,
                    "reason": gap.get("reason", ""),
                    "candidates": list(gap.get("candidates", [])),
                },
            )
        )
    for use in getattr(planned, "prior_uses", ()):
        entries.append(
            _entry(
                source=f"工程先验 {use.pattern_id}",
                kind="prior",
                status="fulfilled",
                reason="engineering_prior_expanded",
                object_ids=list(use.expanded_engineering_ids),
                evidence={
                    "source": f"approved_engineering_prior:{use.pattern_id}",
                    "pattern_id": use.pattern_id,
                    "prior_fingerprint": use.fingerprint,
                    "source_connection_id": use.source_connection_id,
                    "boundary_peer_targets": {
                        role: {
                            "document_id": peer.document_id,
                            "connection_id": peer.connection_id,
                            "revision": peer.revision,
                        }
                        for role, peer in use.boundary_peer_targets
                    },
                },
            )
        )
    entries = list(_unique_ids(entries))
    completeness = planned.completeness
    if completeness == "complete" and any(row.status != "fulfilled" for row in entries):
        completeness = "partial"
    return replace(planned, requirements=tuple(entries), completeness=completeness)


def with_port_ambiguities(
    entries: Sequence[RequirementLedgerEntry],
    receipts: Sequence[dict[str, Any]],
) -> tuple[RequirementLedgerEntry, ...]:
    result = list(entries)
    for receipt in receipts:
        candidates = [
            str(candidate.get("port_id"))
            for candidate in receipt.get("candidates", [])
            if isinstance(candidate, dict) and candidate.get("port_id")
        ]
        tag = str(receipt.get("element_tag", ""))
        connection_id = str(receipt.get("connection_id", ""))
        element_id = str(receipt.get("element_id", ""))
        result.append(
            _entry(
                source=str(receipt.get("source_requirement", "")),
                kind="port",
                status="needs_confirmation",
                reason=str(receipt.get("code") or "port_ambiguity"),
                object_ids=[item for item in (connection_id, element_id) if item],
                evidence={
                    "element_tag": tag,
                    "connection_id": connection_id,
                    "element_id": element_id,
                    "role": receipt.get("role", ""),
                    "reason": receipt.get("reason", ""),
                    "candidates": candidates,
                },
            )
        )
    return _unique_ids(result)


def with_port_bindings(planned, finalized):
    bindings = {binding.key: binding for binding in finalized.endpoint_bindings}
    entries: list[RequirementLedgerEntry] = []
    for entry in planned.requirements:
        if entry.kind != "connect":
            entries.append(entry)
            continue
        connection_id = str(
            entry.evidence.get("engineering_id")
            or (entry.object_ids[0] if entry.object_ids else "")
        )
        evidence = dict(entry.evidence)
        for role in ("source", "target"):
            binding = bindings.get((connection_id, role))
            if binding is None:
                continue
            evidence[f"{role}_port_id"] = binding.port_id
            evidence[f"{role}_port_resolution"] = binding.resolution
        entries.append(
            _entry(
                source=entry.source_requirement,
                kind=entry.kind,
                status=entry.status,
                reason=entry.reason_code,
                object_ids=entry.object_ids,
                evidence=evidence,
            )
        )
    return replace(planned, requirements=_unique_ids(entries))


def _system_boundary_requirement(document: Document, symbols) -> RequirementLedgerEntry | None:
    elements = {element.id: element for element in document.elements}
    input_ids = sorted(
        element.id
        for element in document.elements
        if getattr(element, "symbol_key", "") == "off_page_connector_in"
    )
    output_ids = sorted(
        element.id
        for element in document.elements
        if getattr(element, "symbol_key", "") == "off_page_connector_out"
    )
    if symbols is None or not input_ids and not output_ids:
        return None

    def process_endpoint(endpoint) -> bool:
        element = elements.get(endpoint.element_id or "")
        if element is None:
            return False
        if element.type == "junction":
            return endpoint.port_id == "node"
        if element.type != "symbol":
            return False
        try:
            definition = symbols.get(element.symbol_key)
        except KeyError:
            return False
        category = definition.category.casefold()
        if "仪表" in category or "instrument" in category:
            return False
        port = next((item for item in definition.ports if item.id == endpoint.port_id), None)
        return port is not None and port.medium.strip().casefold() not in {"utility", "instrument"}

    adjacency: dict[str, list[tuple[str, str]]] = {}
    incoming: set[str] = set()
    connection_ids: set[str] = set()
    for connector in document.elements:
        if connector.type != "connector" or connector.source is None or connector.target is None:
            continue
        if not process_endpoint(connector.source) or not process_endpoint(connector.target):
            continue
        origin = connector.target if connector.flow_direction == "reverse" else connector.source
        destination = connector.source if connector.flow_direction == "reverse" else connector.target
        origin_id = origin.element_id or ""
        destination_id = destination.element_id or ""
        adjacency.setdefault(origin_id, []).append((destination_id, connector.id))
        incoming.add(destination_id)
        connection_ids.add(connector.id)
    for links in adjacency.values():
        links.sort()

    def utility_only(boundary_id: str) -> bool:
        saw_utility = False
        for connector in document.elements:
            if connector.type != "connector" or connector.source is None or connector.target is None:
                continue
            for endpoint, other in ((connector.source, connector.target), (connector.target, connector.source)):
                if endpoint.element_id != boundary_id:
                    continue
                if process_endpoint(endpoint) and process_endpoint(other):
                    return False
                other_element = elements.get(other.element_id or "")
                if other_element is None or other_element.type != "symbol":
                    continue
                definition = symbols.get(other_element.symbol_key)
                other_port = next(
                    (port for port in definition.ports if port.id == other.port_id), None
                )
                if other_port is not None and other_port.medium.strip().casefold() == "utility":
                    saw_utility = True
        return saw_utility

    input_ids = [input_id for input_id in input_ids if not utility_only(input_id)]
    output_ids = [output_id for output_id in output_ids if not utility_only(output_id)]
    if not input_ids and not output_ids:
        return None

    paths: list[dict[str, Any]] = []
    reached_outputs: set[str] = set()
    for input_id in input_ids:
        visited: set[str] = set()
        path_connections: set[str] = set()
        pending = [input_id]
        while pending:
            current = pending.pop()
            if current in visited:
                continue
            visited.add(current)
            for destination_id, connector_id in adjacency.get(current, []):
                path_connections.add(connector_id)
                if destination_id not in visited:
                    pending.append(destination_id)
        targets = [output_id for output_id in output_ids if output_id in visited]
        reached_outputs.update(targets)
        paths.append(
            {
                "source_boundary_id": input_id,
                "target_boundary_ids": targets,
                "connection_ids": sorted(path_connections),
            }
        )

    missing_outbound = [input_id for input_id in input_ids if not adjacency.get(input_id)]
    missing_inbound = [output_id for output_id in output_ids if output_id not in incoming]
    unreachable_inputs = [
        path["source_boundary_id"] for path in paths if output_ids and not path["target_boundary_ids"]
    ]
    unreachable_outputs = [
        output_id for output_id in output_ids if input_ids and output_id not in reached_outputs
    ]
    if missing_outbound or missing_inbound:
        status: RequirementStatus = "undelivered"
        reason = "system_boundary_invalid"
    elif unreachable_inputs or unreachable_outputs:
        status = "undelivered"
        reason = "system_boundary_incomplete"
    else:
        status = "fulfilled"
        reason = "system_boundary_connected"
    return _entry(
        source="主工艺系统边界",
        kind="system_boundary",
        status=status,
        reason=reason,
        object_ids=[*input_ids, *output_ids, *sorted(connection_ids)],
        evidence={
            "input_boundary_ids": input_ids,
            "output_boundary_ids": output_ids,
            "connection_ids": sorted(connection_ids),
            "missing_outbound_input_ids": missing_outbound,
            "missing_inbound_output_ids": missing_inbound,
            "unreachable_input_ids": unreachable_inputs,
            "unreachable_output_ids": unreachable_outputs,
            "paths": paths,
        },
    )


def semantic_transaction_requirements(
    document: Document, transaction, symbols=None
) -> list[RequirementLedgerEntry]:
    from .agent_semantic_models import InstrumentTapOperation

    entries: list[RequirementLedgerEntry] = []
    for operation in transaction.operations:
        if not isinstance(operation, InstrumentTapOperation):
            continue
        bound_endpoints = [
            (connector, endpoint)
            for connector in document.elements
            if connector.type == "connector"
            for endpoint in (connector.source, connector.target)
            if endpoint is not None
            and endpoint.element_id == operation.junction_id
            and endpoint.port_id == "node"
        ]
        connector_ids = sorted({connector.id for connector, _ in bound_endpoints})
        degree = len(bound_endpoints)
        satisfied = degree == 3
        entries.append(
            _entry(
                source=f"{operation.instrument_label} 取压连接度",
                kind="connection_degree",
                status="fulfilled" if satisfied else "undelivered",
                reason=(
                    "connection_degree_satisfied" if satisfied else "connection_degree_mismatch"
                ),
                object_ids=[operation.junction_id, *connector_ids],
                evidence={
                    "operation": operation.op,
                    "junction_id": operation.junction_id,
                    "port_id": "node",
                    "expected_degree": 3,
                    "actual_degree": degree,
                    "connection_ids": connector_ids,
                },
            )
        )
    boundary = _system_boundary_requirement(document, symbols)
    if boundary is not None:
        entries.append(boundary)
    return entries


__all__ = [
    "RequirementLedgerEntry",
    "RequirementStatus",
    "fallback_requirement_ledger",
    "requirements_payload",
    "semantic_transaction_requirements",
    "with_port_ambiguities",
    "with_port_bindings",
    "with_requirement_ledger",
]
