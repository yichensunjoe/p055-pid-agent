from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .engineering_ir import document_content_hash
from .engineering_priors import _canonical_fingerprint
from .models import Document

CHAIN_SYMBOL_COUNT = 4


class PriorDistillationError(ValueError):
    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


def _read_documents(database: str | Path, document_ids: list[str]) -> list[Document]:
    if not document_ids:
        raise PriorDistillationError(
            "at least one confirmed_document_id is required", code="confirmed_document_required"
        )
    path = Path(database).resolve()
    uri = f"file:{quote(path.as_posix(), safe='/')}?mode=ro"
    documents: list[Document] = []
    with sqlite3.connect(uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        for document_id in sorted(set(document_ids)):
            row = connection.execute(
                "SELECT data_json FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
            if row is None:
                raise PriorDistillationError(
                    f"confirmed source {document_id!r} does not exist",
                    code="prior_distillation_source_invalid",
                )
            documents.append(Document.model_validate_json(row["data_json"]))
    return documents


def _paths(document: Document) -> list[tuple[Any, ...]]:
    symbols = {element.id: element for element in document.elements if element.type == "symbol"}
    adjacency: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for connector in document.elements:
        if connector.type != "connector" or not connector.source or not connector.target:
            continue
        source = symbols.get(connector.source.element_id or "")
        target = symbols.get(connector.target.element_id or "")
        if source is None or target is None:
            continue
        adjacency[source.id].append(
            (
                target.id,
                source.symbol_key,
                connector.source.port_id,
                target.symbol_key,
                connector.target.port_id,
                connector.medium,
                source,
                target,
            )
        )
    for edges in adjacency.values():
        edges.sort(key=lambda edge: (edge[0], edge[1], edge[2], edge[3], edge[4], edge[5]))

    paths: list[tuple[Any, ...]] = []

    def walk(edges: tuple[Any, ...], visited: frozenset[str]) -> None:
        if len(edges) == CHAIN_SYMBOL_COUNT - 1:
            paths.append(edges)
            return
        last = edges[-1][0] if edges else None
        for edge in adjacency.get(last, []):
            if edge[0] in visited:
                continue
            walk((*edges, edge), visited | {edge[0]})

    for symbol_id in sorted(symbols):
        for edge in adjacency.get(symbol_id, []):
            walk((edge,), frozenset({symbol_id, edge[0]}))
    return paths


def _tag_prefix(symbol_key: str) -> str:
    token = re.sub(r"[^0-9A-Za-z]+", "-", symbol_key).strip("-").upper() or "SYMBOL"
    return f"GEN-{token}-01"


def _candidate(signature: tuple[Any, ...], sources: list[dict[str, Any]], tags: dict[str, set[str]]):
    insertions = []
    references: dict[int, str] = {0: "source", len(signature): "target"}
    for index in range(1, len(signature)):
        reference = f"node_{index}"
        references[index] = reference
        symbol_key = signature[index - 1][2]
        insertions.append(
            {
                "id": reference,
                "symbol_key": symbol_key,
                "tag_prefix": _tag_prefix(symbol_key),
                "kind": "equipment",
            }
        )
    segments = []
    bindings = {}
    for index, edge in enumerate(signature):
        source_ref = references[index]
        target_ref = references[index + 1]
        segments.append(
            {
                "source": source_ref,
                "source_port": edge[1],
                "target": target_ref,
                "target_port": edge[3],
                "medium": edge[4],
                "inherit_medium": False,
                "inherit_tag": False,
            }
        )
        bindings[f"edge_{index + 1}_source"] = f"{source_ref}.{edge[1]}"
        bindings[f"edge_{index + 1}_target"] = f"{target_ref}.{edge[3]}"
    identity = json.dumps(signature, ensure_ascii=False, separators=(",", ":"), default=str)
    return {
        "pattern_id": f"draft_{hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16]}",
        "order": 1,
        "domain": "process",
        "provenance": {
            "basis": "deterministic repeated local symbol sequence",
            "scope": "candidate_draft_requires_human_review",
            "review_reference": "operator supplied confirmed document ids",
        },
        "review_status": "candidate_draft",
        "trigger_phrases": [],
        "applies_to": {
            "kind": "connection",
            "source_symbol_keys": [signature[0][0]],
            "target_symbol_keys": [signature[-1][2]],
        },
        "sub_topology": {"insertions": insertions, "segments": segments},
        "port_bindings": bindings,
        "default_layout_hint": {
            "band": "candidate_sequence",
            "symmetry": "unreviewed",
            "corridor": "",
        },
        "occurrences": len(sources),
        "sources": sources,
        "tag_examples": {
            key: sorted(values) for key, values in sorted(tags.items()) if values
        },
    }


def distill_confirmed_documents(
    database: str | Path,
    *,
    document_ids: list[str],
    min_frequency: int = 2,
) -> dict[str, Any]:
    if min_frequency < 1:
        raise ValueError("min_frequency must be positive")
    documents = _read_documents(database, document_ids)
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for document in documents:
        source = {
            "document_id": document.id,
            "revision": document.revision,
            "content_hash": document_content_hash(document),
        }
        seen_in_document: set[tuple[Any, ...]] = set()
        for path in _paths(document):
            signature = tuple(edge[1:6] for edge in path)
            if signature in seen_in_document:
                continue
            seen_in_document.add(signature)
            row = grouped.setdefault(signature, {"sources": {}, "tags": defaultdict(set)})
            row["sources"][document.id] = source
            for edge in path:
                for element in (edge[6], edge[7]):
                    tag = str((element.properties or {}).get("tag") or element.label or "")
                    if tag:
                        row["tags"][element.symbol_key].add(tag)
    candidates = []
    for signature, row in sorted(
        grouped.items(),
        key=lambda item: json.dumps(item[0], ensure_ascii=False, default=str),
    ):
        sources = [row["sources"][key] for key in sorted(row["sources"])]
        if len(sources) < min_frequency:
            continue
        candidates.append(_candidate(signature, sources, row["tags"]))
    candidates.sort(key=lambda pattern: pattern["pattern_id"])
    for order, pattern in enumerate(candidates, start=1):
        pattern["order"] = order
    payload = {
        "schema_version": "engineering-priors/1",
        "library_id": "candidate-pid-patterns",
        "version": "candidate-draft-1",
        "patterns": candidates,
    }
    payload["fingerprint"] = _canonical_fingerprint(payload)
    return payload


__all__ = [
    "CHAIN_SYMBOL_COUNT",
    "PriorDistillationError",
    "distill_confirmed_documents",
]
