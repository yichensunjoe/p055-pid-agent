from pathlib import Path

import pytest

from agentcad.m7_diagram_spec import DiagramSpec
from agentcad.m7_semantic_specs import CHAIN_VERSION_FIELDS, build_spec_record
from agentcad.models import Document
from agentcad.store import (
    SQLiteDocumentStore,
    StoredDocument,
    StoreRevisionConflictError,
)


def test_delete_compares_revision_atomically_and_preserves_stale_target(tmp_path: Path):
    store = SQLiteDocumentStore(tmp_path / "store.db")
    document = Document(name="Revision guarded")
    store.save(StoredDocument(document=document, undo_stack=[], redo_stack=[]))

    with pytest.raises(StoreRevisionConflictError, match="current revision is 0"):
        store.delete(document.id, expected_revision=1)

    assert store.get(document.id) is not None
    assert store.delete(document.id, expected_revision=0) is True
    assert store.get(document.id) is None
    assert store.delete(document.id, expected_revision=0) is False


def test_non_companion_revision_does_not_fall_back_to_historical_spec(tmp_path: Path):
    store = SQLiteDocumentStore(tmp_path / "store.db")
    document = Document(name="NL source", revision=1)
    source = build_spec_record(
        DiagramSpec(label="S1"),
        document_id=document.id,
        revision=1,
        chain_versions={name: "v1" for name in CHAIN_VERSION_FIELDS},
    )
    store.save(
        StoredDocument(document=document, undo_stack=[], redo_stack=[]),
        semantic_spec=source,
    )
    assert store.latest_semantic_spec(document.id) == source

    renamed = document.model_copy(update={"name": "renamed", "revision": 2})
    store.save(
        StoredDocument(document=renamed, undo_stack=[], redo_stack=[]),
        expected_revision=1,
    )

    assert store.latest_semantic_spec(document.id) is None
    assert store.semantic_spec(document.id, 1) == source
