from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from .audit_hash import GENESIS_HASH, compute_record_hash
from .audit_models import AuditRecord, AuditRecordDraft
from .cable_models import parse_cable_payload
from .database_recovery import (
    database_instance_id as read_database_instance_id,
)
from .database_recovery import (
    database_schema_version,
    initialize_database,
)
from .harness_models import AgentSession, ToolApproval, ToolCallRecord
from .m6_candidate_models import (
    ConfirmedSemanticFinding,
    ReviewDecision,
    SemanticCandidate,
    SourceArtifactRef,
    candidate_comparison_payload,
)
from .m6_ingestion_contract import CANDIDATE_TRANSITIONS
from .m7_semantic_specs import SemanticSpecRecord, record_from_row, spec_payload
from .m7_synthesis_models import PROPOSAL_EVIDENCE_TABLE, SynthesisProposalEvidence
from .models import Document, DocumentSummary, HistoryEntry
from .project_io import ProjectSettings
from .review_models import ReviewState
from .symbols import SymbolRegistry


def _new_audit_record_id() -> str:
    from uuid import uuid4

    return f"audit_{uuid4().hex}"


class StoreRevisionConflictError(RuntimeError):
    pass


class StoreDocumentConflictError(RuntimeError):
    pass


@dataclass
class StoredDocument:
    document: Document
    undo_stack: list[dict[str, Any]]
    redo_stack: list[dict[str, Any]]


class ReviewStateConflictError(RuntimeError):
    """The governance sequence moved underneath a review mutation (HTTP 409)."""


class StoreDocumentIdentityError(RuntimeError):
    """A document id is already registered to a different domain (M11 fail-closed)."""


class M6FilingError(ValueError):
    """A batch candidate filing that failed closed, with a stable machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _registry_available(connection: sqlite3.Connection) -> bool:
    """Pre-v14 databases (only reachable in pinned-version tests) have no
    registry table; production databases always migrate to CURRENT on open."""
    return connection.execute(
        "SELECT COUNT(*) AS n FROM sqlite_master WHERE type='table' AND name='documents_registry'"
    ).fetchone()["n"] == 1


def _ensure_pid_registry_row(connection: sqlite3.Connection, document_id: str, created_at: str) -> None:
    """M11-D1: maintain the domain-neutral identity row for a P&ID document.

    Creates it on first sight; refuses (fail-closed) if the id belongs to a
    different domain — a cable identity can never silently carry P&ID payload.
    """
    if not _registry_available(connection):
        return
    row = connection.execute(
        "SELECT domain FROM documents_registry WHERE document_id = ?", (document_id,)
    ).fetchone()
    if row is None:
        connection.execute(
            "INSERT INTO documents_registry (document_id, domain, created_at) VALUES (?, 'pid', ?)",
            (document_id, created_at),
        )
    elif row["domain"] != "pid":
        raise StoreDocumentIdentityError(
            f"document id {document_id!r} is already registered to domain {row['domain']!r}"
        )


@dataclass(frozen=True)
class ReleaseEvidencePackage:
    """One immutable evidence package row (M9-WS2 release_evidence_packages)."""

    release_id: str
    document_id: str
    manifest_sha256: str
    package_sha256: str
    package_blob: bytes
    created_at: str


class SQLiteDocumentStore:
    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._initialize()

    @property
    def database_instance_id(self) -> str:
        return read_database_instance_id(self.database_path)

    @property
    def schema_version(self) -> int:
        return database_schema_version(self.database_path)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _initialize(self) -> None:
        with self._lock:
            initialize_database(self.database_path)

    @staticmethod
    def _encode(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)

    def save(
        self,
        stored: StoredDocument,
        *,
        expected_revision: int | None = None,
        history: HistoryEntry | None = None,
        history_details: dict[str, Any] | None = None,
        audit: AuditRecordDraft | None = None,
        tool_call: ToolCallRecord | None = None,
        approval: ToolApproval | None = None,
        session: AgentSession | None = None,
        semantic_spec: SemanticSpecRecord | None = None,
    ) -> None:
        """Write the document revision and all of its provenance atomically.

        Document row, revision history (including the raw diff and engineering
        semantic diff), audit record, tool call completion and approval consumption
        are committed in one SQLite transaction. A crash or failure therefore can
        never leave a revision without its evidence, or a half-updated tool call.

        ``semantic_spec`` is the same transaction's companion, never a second write:
        a drawing revision and its semantic source are committed together or not at
        all, so the two can never disagree about having happened.
        """
        document = stored.document
        values = (
            document.name,
            document.revision,
            self._encode(document.model_dump(mode="json")),
            self._encode(stored.undo_stack),
            self._encode(stored.redo_stack),
            document.updated_at.isoformat(),
        )
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                if expected_revision is not None:
                    cursor = connection.execute(
                        """
                        UPDATE documents SET
                            name = ?, revision = ?, data_json = ?, undo_json = ?, redo_json = ?,
                            updated_at = ?
                        WHERE id = ? AND revision = ?
                        """,
                        (*values, document.id, expected_revision),
                    )
                    if cursor.rowcount != 1:
                        raise StoreRevisionConflictError(
                            f"document {document.id} no longer has revision {expected_revision}"
                        )
                else:
                    connection.execute(
                        """
                        INSERT INTO documents (
                            id, name, revision, data_json, undo_json, redo_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        
                        ON CONFLICT(id) DO UPDATE SET
                            name=excluded.name,
                            revision=excluded.revision,
                            data_json=excluded.data_json,
                            undo_json=excluded.undo_json,
                            redo_json=excluded.redo_json,
                            updated_at=excluded.updated_at
                        """,
                        (
                            document.id,
                            *values[:5],
                            document.created_at.isoformat(),
                            values[5],
                        ),
                    )
                # M11-D1: the domain-neutral identity row is created in the same
                # transaction as the document itself; updates leave it untouched.
                _ensure_pid_registry_row(
                    connection, document.id, document.created_at.isoformat()
                )
                if history is not None:
                    connection.execute(
                        """
                        INSERT INTO document_history (
                            document_id, revision, timestamp, source, action, label,
                            operation_count, details_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            history.document_id,
                            history.revision,
                            history.timestamp.isoformat(),
                            history.source,
                            history.action,
                            history.label,
                            history.operation_count,
                            self._encode(history_details or {}),
                        ),
                    )
                if audit is not None:
                    self._append_audit_record(connection, audit)
                if tool_call is not None:
                    self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                if session is not None:
                    self._write_agent_session(connection, session)
                if semantic_spec is not None:
                    # The row is stamped with the revision this transaction actually
                    # committed: a caller that had to *predict* the next revision would
                    # be building the record on a guess, and this write refuses that
                    # shape by construction.
                    if semantic_spec.document_id != document.id:
                        raise StoreRevisionConflictError(
                            f"semantic spec names document {semantic_spec.document_id!r} "
                            f"but this transaction commits {document.id!r}"
                        )
                    connection.execute(
                        """
                        INSERT INTO m7_semantic_specs (
                            document_id, revision, spec_schema_version, spec_json,
                            spec_digest, chain_versions_json
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            semantic_spec.document_id,
                            document.revision,
                            semantic_spec.spec_schema_version,
                            spec_payload(semantic_spec.spec),
                            semantic_spec.spec_digest,
                            self._encode(semantic_spec.chain_versions),
                        ),
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def semantic_spec(self, document_id: str, revision: int) -> SemanticSpecRecord | None:
        """The stored source for one revision, or ``None`` when the revision predates it."""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT document_id, revision, spec_schema_version, spec_json,
                       spec_digest, chain_versions_json
                FROM m7_semantic_specs
                WHERE document_id = ? AND revision = ?
                """,
                (document_id, revision),
            ).fetchone()
        return record_from_row(row)

    def latest_semantic_spec(self, document_id: str) -> SemanticSpecRecord | None:
        """The current document revision's companion, without falling back to history."""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT s.document_id, s.revision, s.spec_schema_version, s.spec_json,
                       s.spec_digest, s.chain_versions_json
                FROM m7_semantic_specs AS s
                JOIN documents AS d
                  ON d.id = s.document_id AND d.revision = s.revision
                WHERE s.document_id = ?
                """,
                (document_id,),
            ).fetchone()
        return record_from_row(row)

    def document_ids(self) -> set[str]:
        with self._lock, self._connect() as connection:
            rows = connection.execute("SELECT id FROM documents").fetchall()
        return {str(row["id"]) for row in rows}

    def get_project_settings(self) -> ProjectSettings:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT data_json FROM project_settings WHERE singleton_id = 1"
            ).fetchone()
        if row is None:
            return ProjectSettings()
        return ProjectSettings.model_validate_json(row["data_json"])

    def save_project_settings(
        self,
        settings: ProjectSettings,
        *,
        audit: AuditRecordDraft | None = None,
    ) -> ProjectSettings:
        normalized = ProjectSettings.model_validate(settings.model_dump(mode="python"))
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    INSERT INTO project_settings (singleton_id, data_json, updated_at)
                    VALUES (1, ?, ?)
                    ON CONFLICT(singleton_id) DO UPDATE SET
                        data_json=excluded.data_json, updated_at=excluded.updated_at
                    """,
                    (
                        self._encode(normalized.model_dump(mode="json")),
                        datetime.now(UTC).isoformat(),
                    ),
                )
                if audit is not None:
                    self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return normalized

    def import_documents_atomic(
        self,
        documents: list[Document],
        *,
        project_settings: ProjectSettings | None = None,
        audits: list[AuditRecordDraft] | None = None,
    ) -> None:
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                for document in documents:
                    connection.execute(
                        """
                        INSERT INTO documents (
                            id, name, revision, data_json, undo_json, redo_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, '[]', '[]', ?, ?)
                        """,
                        (
                            document.id,
                            document.name,
                            document.revision,
                            self._encode(document.model_dump(mode="json")),
                            document.created_at.isoformat(),
                            document.updated_at.isoformat(),
                        ),
                    )
                    _ensure_pid_registry_row(
                        connection, document.id, document.created_at.isoformat()
                    )
                    connection.execute(
                        """
                        INSERT INTO document_history (
                            document_id, revision, timestamp, source, action, label,
                            operation_count, details_json
                        ) VALUES (?, ?, ?, 'system', 'create', 'Import document', 0, '{}')
                        """,
                        (document.id, document.revision, datetime.now(UTC).isoformat()),
                    )
                if project_settings is not None:
                    connection.execute(
                        """
                        INSERT INTO project_settings (singleton_id, data_json, updated_at)
                        VALUES (1, ?, ?)
                        ON CONFLICT(singleton_id) DO UPDATE SET
                            data_json=excluded.data_json, updated_at=excluded.updated_at
                        """,
                        (
                            self._encode(project_settings.model_dump(mode="json")),
                            datetime.now(UTC).isoformat(),
                        ),
                    )
                for audit in audits or []:
                    self._append_audit_record(connection, audit)
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise StoreDocumentConflictError(str(exc)) from exc
            except Exception:
                connection.rollback()
                raise

    def update_history_details(
        self,
        document_id: str,
        revision: int,
        details: dict[str, Any],
    ) -> bool:
        try:
            with self._lock, self._connect() as connection:
                cursor = connection.execute(
                    """
                    UPDATE document_history
                    SET details_json = ?
                    WHERE id = (
                        SELECT id FROM document_history
                        WHERE document_id = ? AND revision = ?
                        ORDER BY id DESC LIMIT 1
                    )
                    """,
                    (self._encode(details), document_id, revision),
                )
                return cursor.rowcount == 1
        except sqlite3.Error:
            return False

    # ---------------------------------------------------------------- audit chain

    def _append_audit_record(
        self,
        connection: sqlite3.Connection,
        draft: AuditRecordDraft,
    ) -> AuditRecord:
        row = connection.execute(
            "SELECT ordinal, record_hash FROM audit_records ORDER BY ordinal DESC LIMIT 1"
        ).fetchone()
        prev_hash = str(row["record_hash"]) if row is not None else GENESIS_HASH
        ordinal = int(row["ordinal"]) + 1 if row is not None else 1
        record = AuditRecord(
            record_id=_new_audit_record_id(),
            ordinal=ordinal,
            recorded_at=datetime.now(UTC),
            prev_hash=prev_hash,
            **draft.model_dump(),
        )
        record = record.model_copy(update={"record_hash": compute_record_hash(record, prev_hash)})
        connection.execute(
            """
            INSERT INTO audit_records (
                record_id, ordinal, recorded_at, event_type, actor, surface, tool_name, status,
                document_id, project_id, base_revision, result_revision, session_id, approval_id,
                tool_call_id, provider, model, label, intent_hash, diff_hash, diff_preview_hash,
                diff_binding, validation_status, validation_hash, evidence_json, error_code,
                prev_hash, record_hash, chain_schema, chain_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.record_id,
                record.ordinal,
                record.recorded_at.isoformat(),
                record.event_type,
                record.actor,
                record.surface,
                record.tool_name,
                record.status,
                record.document_id,
                record.project_id,
                record.base_revision,
                record.result_revision,
                record.session_id,
                record.approval_id,
                record.tool_call_id,
                record.provider,
                record.model,
                record.label,
                record.intent_hash,
                record.diff_hash,
                record.diff_preview_hash,
                record.diff_binding,
                record.validation_status,
                record.validation_hash,
                self._encode(record.evidence),
                record.error_code,
                record.prev_hash,
                record.record_hash,
                record.chain_schema,
                record.chain_version,
            ),
        )
        return record

    def record_audit_event(
        self,
        draft: AuditRecordDraft,
        *,
        tool_call: ToolCallRecord | None = None,
        approval: ToolApproval | None = None,
        session: AgentSession | None = None,
    ) -> AuditRecord:
        """Append a standalone audit fact together with any close-out state.

        Used for events that do not write a document revision (create/delete/import/
        denial/index rebuild) and for rejected or failed attempts. Audit row and
        harness state still commit in one transaction.
        """
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                record = self._append_audit_record(connection, draft)
                if tool_call is not None:
                    self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                if session is not None:
                    self._write_agent_session(connection, session)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return record

    @staticmethod
    def _audit_record_from_row(row: sqlite3.Row) -> AuditRecord:
        payload = dict(row)
        raw_evidence = payload.pop("evidence_json", "{}")
        try:
            evidence = json.loads(raw_evidence) if raw_evidence else {}
        except json.JSONDecodeError:
            evidence = {"decode_error": True}
        payload["evidence"] = evidence if isinstance(evidence, dict) else {}
        return AuditRecord.model_validate(payload)

    _AUDIT_COLUMNS = (
        "record_id, ordinal, recorded_at, event_type, actor, surface, tool_name, status, "
        "document_id, project_id, base_revision, result_revision, session_id, approval_id, "
        "tool_call_id, provider, model, label, intent_hash, diff_hash, diff_preview_hash, "
        "diff_binding, validation_status, validation_hash, evidence_json, error_code, "
        "prev_hash, record_hash, chain_schema, chain_version"
    )

    def all_audit_records(self) -> list[AuditRecord]:
        """Return the whole chain in chain order (used by verification/export)."""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT {self._AUDIT_COLUMNS} FROM audit_records ORDER BY ordinal ASC"
            ).fetchall()
        return [self._audit_record_from_row(row) for row in rows]

    def list_audit_records(
        self,
        *,
        document_id: str | None = None,
        event_type: str | None = None,
        actor: str | None = None,
        status: str | None = None,
        tool_name: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 200,
    ) -> list[AuditRecord]:
        safe_limit = max(1, min(limit, 5000))
        clauses: list[str] = []
        parameters: list[Any] = []
        if document_id is not None:
            clauses.append("document_id = ?")
            parameters.append(document_id)
        if event_type is not None:
            clauses.append("event_type = ?")
            parameters.append(event_type)
        if actor is not None:
            clauses.append("actor = ?")
            parameters.append(actor)
        if status is not None:
            clauses.append("status = ?")
            parameters.append(status)
        if tool_name is not None:
            clauses.append("tool_name = ?")
            parameters.append(tool_name)
        if since is not None:
            clauses.append("recorded_at >= ?")
            parameters.append(since)
        if until is not None:
            clauses.append("recorded_at <= ?")
            parameters.append(until)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT {self._AUDIT_COLUMNS} FROM audit_records {where} "
                "ORDER BY ordinal DESC LIMIT ?",
                (*parameters, safe_limit),
            ).fetchall()
        return [self._audit_record_from_row(row) for row in rows]

    def get_audit_record(self, record_id: str) -> AuditRecord | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                f"SELECT {self._AUDIT_COLUMNS} FROM audit_records WHERE record_id = ?",
                (record_id,),
            ).fetchone()
        return self._audit_record_from_row(row) if row is not None else None

    def get_audit_record_for_revision(
        self,
        document_id: str,
        revision: int,
    ) -> AuditRecord | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                f"SELECT {self._AUDIT_COLUMNS} FROM audit_records "
                "WHERE document_id = ? AND result_revision = ? AND status = 'applied' "
                "ORDER BY ordinal DESC LIMIT 1",
                (document_id, revision),
            ).fetchone()
        return self._audit_record_from_row(row) if row is not None else None

    # --------------------------------------------------------------- state writes

    def get(self, document_id: str) -> StoredDocument | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT data_json, undo_json, redo_json FROM documents WHERE id = ?",
                (document_id,),
            ).fetchone()
        if row is None:
            return None
        return StoredDocument(
            document=Document.model_validate_json(row["data_json"]),
            undo_stack=json.loads(row["undo_json"]),
            redo_stack=json.loads(row["redo_json"]),
        )

    # ------------------------------------------------------- review governance

    def get_review_state(self, document_id: str) -> ReviewState | None:
        """The governance surface of one document, or None for a document with no
        review records yet (every pre-v12 drawing reads as zero review records)."""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT data_json FROM engineering_review_state WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        if row is None:
            return None
        return ReviewState.model_validate_json(row["data_json"])

    def save_review_state(
        self,
        state: ReviewState,
        *,
        expected_governance_seq: int,
        audit: AuditRecordDraft | None = None,
        extra_audits: tuple[AuditRecordDraft, ...] = (),
    ) -> None:
        """CAS write of the whole governance surface, atomic with its audit records.

        The optimistic sequence is the concurrency contract of the governance plane:
        two mutations carrying the same ``expected_governance_seq`` race on one
        UPDATE rowcount, exactly one wins, the other gets a conflict — the review
        plane can never lose a comment to a last-write-wins race. ``extra_audits``
        (e.g. one ``approval.invalidated`` per invalidated approval) commit in the
        same transaction as the state write: the invalidation fact and the mutation
        that caused it are inseparable.
        """

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    """
                    UPDATE engineering_review_state
                    SET governance_seq = ?, data_json = ?, updated_at = ?
                    WHERE document_id = ? AND governance_seq = ?
                    """,
                    (
                        state.governance_seq,
                        self._encode(state.model_dump(mode="json")),
                        datetime.now(UTC).isoformat(),
                        state.document_id,
                        expected_governance_seq,
                    ),
                )
                if cursor.rowcount != 1:
                    raise ReviewStateConflictError(
                        f"review state of {state.document_id!r} moved past governance "
                        f"seq {expected_governance_seq}; retry against the fresh state"
                    )
                if audit is not None:
                    self._append_audit_record(connection, audit)
                for extra in extra_audits:
                    self._append_audit_record(connection, extra)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def create_review_state(
        self,
        state: ReviewState,
        *,
        audit: AuditRecordDraft | None = None,
        extra_audits: tuple[AuditRecordDraft, ...] = (),
    ) -> None:
        """First write for a document's governance surface (seq 0 -> 1)."""

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    INSERT INTO engineering_review_state
                        (document_id, governance_seq, data_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        state.document_id,
                        state.governance_seq,
                        self._encode(state.model_dump(mode="json")),
                        datetime.now(UTC).isoformat(),
                        datetime.now(UTC).isoformat(),
                    ),
                )
                if audit is not None:
                    self._append_audit_record(connection, audit)
                for extra in extra_audits:
                    self._append_audit_record(connection, extra)
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise ReviewStateConflictError(
                    f"review state of {state.document_id!r} already exists"
                ) from exc
            except Exception:
                connection.rollback()
                raise

    # ---------------------------------------------------------- cable (M11-D2)

    def create_cable_document(
        self,
        *,
        document_id: str,
        data_json: str,
        audit: AuditRecordDraft,
    ) -> None:
        """Cable bootstrap (M11-D2 R11-D2-4): provisioning, not an engineering
        mutation. Registry identity + revision-0 envelope + document.created
        audit commit in one transaction; any failure rolls back everything."""

        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT domain FROM documents_registry WHERE document_id = ?",
                    (document_id,),
                ).fetchone()
                if row is not None:
                    raise StoreDocumentIdentityError(
                        f"document id {document_id!r} is already registered to domain {row[0]!r}"
                    )
                connection.execute(
                    "INSERT INTO documents_registry (document_id, domain, created_at) "
                    "VALUES (?, 'cable', ?)",
                    (document_id, now),
                )
                connection.execute(
                    "INSERT INTO cable_documents (document_id, revision, data_json, created_at, updated_at) "
                    "VALUES (?, 0, ?, ?, ?)",
                    (document_id, data_json, now, now),
                )
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def list_cable_documents(self) -> list[tuple[str, int, str]]:
        """Read-only enumeration for the Cable UI: (document_id, revision, data_json).

        Payload parsing deliberately happens at the service/API layer so a
        corrupt stored payload fails closed as data-integrity instead of being
        silently swallowed here."""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT document_id, revision, data_json FROM cable_documents ORDER BY document_id"
            ).fetchall()
        return [(str(row[0]), int(row[1]), str(row[2])) for row in rows]

    # --- M12-D2: project identity / membership primitives. D2 activates NO link
    # behaviour — engineering_links is schema foundation only until D3. ---

    def list_projects(self) -> list[tuple[str, str]]:
        """(project_id, name) of all projects, ordered by project_id."""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT project_id, name FROM projects ORDER BY project_id"
            ).fetchall()
        return [(str(row[0]), str(row[1])) for row in rows]

    def get_project(self, project_id: str) -> tuple[str, str] | None:
        """(project_id, name) of one project, or None."""
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT project_id, name FROM projects WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            return None
        return (str(row[0]), str(row[1]))

    def list_project_documents(self, project_id: str) -> list[tuple[str, str, str]]:
        """Membership of one project as (document_id, domain, added_at), ordered.

        Domain is ALWAYS derived from documents_registry (R77-Q1): membership
        never stores a domain copy, so {document_id=pid, domain=cable} fake
        identity is unrepresentable."""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT m.document_id, r.domain, m.added_at "
                "FROM project_documents m "
                "JOIN documents_registry r ON r.document_id = m.document_id "
                "WHERE m.project_id = ? ORDER BY m.document_id",
                (project_id,),
            ).fetchall()
        return [(str(row[0]), str(row[1]), str(row[2])) for row in rows]

    def add_document_to_project(
        self, project_id: str, document_id: str, *, added_by: str = ""
    ) -> None:
        """Add a registered document to a project. Single-active-project
        ownership is enforced by the UNIQUE(document_id) column: a document
        already belonging to any project fails closed here."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute(
                    "INSERT INTO project_documents (project_id, document_id, added_at, added_by) "
                    "VALUES (?, ?, ?, ?)",
                    (project_id, document_id, now, added_by),
                )
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise StoreDocumentConflictError(str(exc)) from exc
            except Exception:
                connection.rollback()
                raise

    def remove_document_from_project(self, project_id: str, document_id: str) -> bool:
        """Remove a membership row; True when a row was actually removed."""
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM project_documents WHERE project_id = ? AND document_id = ?",
                (project_id, document_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def create_project(self, name: str, *, project_id: str | None = None) -> str:
        """Provision a project row. Membership mutations stay explicit."""
        resolved_id = project_id or f"proj_{uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute(
                    "INSERT INTO projects (project_id, name, created_at) VALUES (?, ?, ?)",
                    (resolved_id, name, now),
                )
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise StoreDocumentConflictError(str(exc)) from exc
            except Exception:
                connection.rollback()
                raise
        return resolved_id

    # --- M12-D3: engineering link persistence. The three commit_* methods are
    # the ONLY link write paths: each re-validates every frozen invariant
    # inside a BEGIN IMMEDIATE transaction (D79-2) and writes mutation +
    # governance audit + tool-call closure + approval consumption + session
    # closure atomically (D79-1). Early stable errors and preview live in
    # EngineeringLinkService / the runtime adapter. ---

    def batch_document_state(
        self, document_ids: list[str]
    ) -> dict[str, tuple[str, int | None]]:
        """One-connection batch read of (registry domain, current revision)
        for many documents — pid revisions come from the documents table,
        cable revisions from cable_documents. Unknown ids are absent."""
        unique = sorted(set(document_ids))
        if not unique:
            return {}
        placeholders = ",".join("?" for _ in unique)
        state: dict[str, tuple[str, int | None]] = {}
        with self._lock, self._connect() as connection:
            for document_id, domain in connection.execute(
                f"SELECT document_id, domain FROM documents_registry "
                f"WHERE document_id IN ({placeholders})",
                unique,
            ).fetchall():
                state[str(document_id)] = (str(domain), None)
            for document_id, revision in connection.execute(
                f"SELECT document_id, revision FROM cable_documents "
                f"WHERE document_id IN ({placeholders})",
                unique,
            ).fetchall():
                if str(document_id) in state:
                    state[str(document_id)] = (state[str(document_id)][0], int(revision))
            for document_id, revision in connection.execute(
                f"SELECT id, revision FROM documents WHERE id IN ({placeholders})",
                unique,
            ).fetchall():
                if str(document_id) in state:
                    state[str(document_id)] = (state[str(document_id)][0], int(revision))
        return state

    def document_domain(self, document_id: str) -> str | None:
        """Registry domain of a registered document, or None. The registry is
        the single source of domain truth (R77-Q1): membership never stores a
        domain copy, so identity cannot drift."""
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT domain FROM documents_registry WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        return None if row is None else str(row[0])

    def get_engineering_link(self, link_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM engineering_links WHERE link_id = ?", (link_id,)
            ).fetchone()
        if row is None:
            return None
        return dict(row)

    def list_active_engineering_links(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM engineering_links WHERE project_id = ? AND deleted_at = '' "
                "ORDER BY link_id",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _link_endpoint_facts(
        self,
        connection,
        *,
        project_id: str,
        source_document_id: str,
        source_object_ref: str,
        source_endpoint: str,
        target_document_id: str,
        target_object_ref: str,
        known_symbol_keys: frozenset[str],
        instrument_symbol_keys: frozenset[str],
        expected: tuple[int, int] | None = None,
    ) -> tuple[int, int]:
        """Frozen R77-Q2 invariants 1-4 + the equipment predicate, re-checked
        on the WRITE connection so the check-then-write window cannot race
        (D79-2). When ``expected`` is given (the approval-bound revisions), the
        current revisions must match it exactly — approval against one state
        can never commit onto another. Returns (current cable revision,
        current pid revision)."""
        domains = dict(
            connection.execute(
                "SELECT document_id, domain FROM documents_registry "
                "WHERE document_id IN (?, ?)",
                (source_document_id, target_document_id),
            ).fetchall()
        )
        if domains.get(source_document_id) != "cable" or domains.get(target_document_id) != "pid":
            raise ValueError("relation_orientation: source must be cable and target pid")
        if source_endpoint not in ("from", "to"):
            raise ValueError(f"invalid_endpoint: {source_endpoint!r}")
        membership = connection.execute(
            "SELECT COUNT(*) FROM project_documents WHERE project_id = ? "
            "AND document_id IN (?, ?)",
            (project_id, source_document_id, target_document_id),
        ).fetchone()[0]
        if membership != 2:
            raise ValueError("not_in_project: both endpoints must be project members")
        cable_row = connection.execute(
            "SELECT revision, data_json FROM cable_documents WHERE document_id = ?",
            (source_document_id,),
        ).fetchone()
        if cable_row is None:
            raise ValueError(f"missing_source_object: cable document {source_document_id!r}")
        cable_revision = int(cable_row["revision"])
        cable_document = parse_cable_payload(
            str(cable_row["data_json"]), envelope_revision=cable_revision
        )
        segment = next(
            (s for s in cable_document.segments if s.id == source_object_ref), None
        )
        if segment is None:
            raise ValueError(f"missing_source_object: segment {source_object_ref!r}")
        pid_row = connection.execute(
            "SELECT revision, data_json FROM documents WHERE id = ?",
            (target_document_id,),
        ).fetchone()
        if pid_row is None:
            raise ValueError(f"missing_target_object: pid document {target_document_id!r}")
        pid_revision = int(pid_row["revision"])
        pid_document = Document.model_validate(json.loads(str(pid_row["data_json"])))
        element = next(
            (e for e in pid_document.elements if e.id == target_object_ref), None
        )
        if element is None:
            raise ValueError(f"missing_target_object: element {target_object_ref!r}")
        symbol_key = getattr(element, "symbol_key", "")
        if not symbol_key or symbol_key not in known_symbol_keys:
            raise ValueError(f"target_not_equipment: symbol {symbol_key!r} unknown")
        if symbol_key in instrument_symbol_keys:
            raise ValueError(f"target_not_equipment: symbol {symbol_key!r} is an instrument")
        if expected is not None and (cable_revision, pid_revision) != expected:
            raise StoreRevisionConflictError(
                "revision_conflict: approval-bound revisions "
                f"{expected} but current is {(cable_revision, pid_revision)}"
            )
        return cable_revision, pid_revision

    def commit_engineering_link_create(
        self,
        *,
        link_id: str,
        project_id: str,
        relation_type: str,
        source_document_id: str,
        source_object_ref: str,
        source_endpoint: str,
        target_document_id: str,
        target_object_ref: str,
        known_symbol_keys: frozenset[str],
        instrument_symbol_keys: frozenset[str],
        expected: tuple[int, int],
        created_by: str,
        audit: AuditRecordDraft,
        tool_call: ToolCallRecord,
        approval: ToolApproval | None,
        session: AgentSession,
    ) -> tuple[int, int]:
        """Atomic governed link creation (D79-1/D79-2): full in-transaction
        invariant re-check, INSERT (active-endpoint uniqueness enforced by the
        partial unique index), governance audit, tool-call closure, approval
        consumption and session closure in one BEGIN IMMEDIATE. Any failure
        rolls back everything. Returns the pinned (cable, pid) revisions."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                pins = self._link_endpoint_facts(
                    connection,
                    project_id=project_id,
                    source_document_id=source_document_id,
                    source_object_ref=source_object_ref,
                    source_endpoint=source_endpoint,
                    target_document_id=target_document_id,
                    target_object_ref=target_object_ref,
                    known_symbol_keys=known_symbol_keys,
                    instrument_symbol_keys=instrument_symbol_keys,
                    expected=expected,
                )
                try:
                    connection.execute(
                        "INSERT INTO engineering_links ("
                        " link_id, project_id, relation_type, source_domain,"
                        " source_document_id, source_object_ref, source_endpoint,"
                        " target_domain, target_document_id, target_object_ref,"
                        " pinned_source_revision, pinned_target_revision,"
                        " created_at, created_by"
                        ") VALUES (?, ?, ?, 'cable', ?, ?, ?, 'pid', ?, ?, ?, ?, ?, ?)",
                        (
                            link_id,
                            project_id,
                            relation_type,
                            source_document_id,
                            source_object_ref,
                            source_endpoint,
                            target_document_id,
                            target_object_ref,
                            pins[0],
                            pins[1],
                            now,
                            created_by,
                        ),
                    )
                except sqlite3.IntegrityError as exc:
                    # R79-F3: ONLY the active-endpoint partial unique index may
                    # map to endpoint conflict; any other constraint fault
                    # keeps its real error instead of masquerading.
                    message = str(exc)
                    if (
                        "UNIQUE constraint failed: engineering_links.relation_type,"
                        in message
                        and "engineering_links.source_endpoint" in message
                    ):
                        raise StoreDocumentConflictError(str(exc)) from exc
                    raise
                self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                self._write_agent_session(connection, session)
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return pins

    def commit_engineering_link_repin(
        self,
        *,
        link_id: str,
        known_symbol_keys: frozenset[str],
        instrument_symbol_keys: frozenset[str],
        expected: tuple[int, int],
        audit: AuditRecordDraft,
        tool_call: ToolCallRecord,
        approval: ToolApproval | None,
        session: AgentSession,
    ) -> tuple[int, int]:
        """Atomic governed re-pin: the link must be active; every invariant is
        re-checked and pins re-derived from the CURRENT revisions inside the
        write transaction (D79-2). Returns the new (cable, pid) pins."""
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT * FROM engineering_links WHERE link_id = ? AND deleted_at = ''",
                    (link_id,),
                ).fetchone()
                if row is None:
                    raise StoreDocumentIdentityError(
                        f"active link {link_id!r} not found"
                    )
                pins = self._link_endpoint_facts(
                    connection,
                    project_id=str(row["project_id"]),
                    source_document_id=str(row["source_document_id"]),
                    source_object_ref=str(row["source_object_ref"]),
                    source_endpoint=str(row["source_endpoint"]),
                    target_document_id=str(row["target_document_id"]),
                    target_object_ref=str(row["target_object_ref"]),
                    known_symbol_keys=known_symbol_keys,
                    instrument_symbol_keys=instrument_symbol_keys,
                    expected=expected,
                )
                connection.execute(
                    "UPDATE engineering_links SET pinned_source_revision = ?, "
                    "pinned_target_revision = ? WHERE link_id = ? AND deleted_at = ''",
                    (pins[0], pins[1], link_id),
                )
                self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                self._write_agent_session(connection, session)
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return pins

    def commit_engineering_link_delete(
        self,
        *,
        link_id: str,
        deleted_by: str,
        audit: AuditRecordDraft,
        tool_call: ToolCallRecord,
        approval: ToolApproval | None,
        session: AgentSession,
    ) -> None:
        """Atomic governed soft delete (M12 has no hard delete)."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    "UPDATE engineering_links SET deleted_at = ?, deleted_by = ? "
                    "WHERE link_id = ? AND deleted_at = ''",
                    (now, deleted_by, link_id),
                )
                if cursor.rowcount != 1:
                    raise StoreDocumentIdentityError(
                        f"active link {link_id!r} not found"
                    )
                self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                self._write_agent_session(connection, session)
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    # --- M13-D2: change-set persistence primitives. Governance audits ride
    # the D4 executor transactions; these methods are plain durable state. ---

    def insert_change_set(
        self,
        *,
        change_set_id: str,
        project_id: str,
        base_pins: str,
        intent: str,
        intent_hash: str,
        impacted: str = "{}",
        preview: str = "{}",
        created_by: str,
    ) -> None:
        """Stage a change set (status='staged'). base_pins/intent are already
        canonical JSON; the caller owns C1/C2 validation (D3/D4)."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute(
                    "INSERT INTO project_change_sets ("
                    " change_set_id, project_id, status, base_pins, intent,"
                    " intent_hash, impacted, preview, created_at, created_by,"
                    " updated_at"
                    ") VALUES (?, ?, 'staged', ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        change_set_id,
                        project_id,
                        base_pins,
                        intent,
                        intent_hash,
                        impacted,
                        preview,
                        now,
                        created_by,
                        now,
                    ),
                )
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise StoreDocumentConflictError(str(exc)) from exc
            except Exception:
                connection.rollback()
                raise

    def get_change_set(self, change_set_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM project_change_sets WHERE change_set_id = ?",
                (change_set_id,),
            ).fetchone()
        if row is None:
            return None
        return dict(row)

    _CHANGE_SET_TRANSITIONS = frozenset(
        {("staged", "approved"), ("approved", "applied"), ("approved", "refused")}
    )

    def update_change_set_status(
        self,
        *,
        change_set_id: str,
        expected_status: str,
        new_status: str,
        result_pins: str | None = None,
        evidence: str | None = None,
        session_id: str | None = None,
        approval_id: str | None = None,
        tool_call_id: str | None = None,
    ) -> bool:
        """CAS state-machine transition over legal edges only: staged->approved,
        approved->applied, approved->refused (applied/refused are terminal).
        False when the change set is missing, not in expected_status, or the
        transition is illegal; the row is never modified. Never an
        authorization by itself (C4)."""
        if (expected_status, new_status) not in self._CHANGE_SET_TRANSITIONS:
            return False
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE project_change_sets SET status = ?, updated_at = ?,"
                " result_pins = COALESCE(?, result_pins),"
                " evidence = COALESCE(?, evidence),"
                " session_id = COALESCE(?, session_id),"
                " approval_id = COALESCE(?, approval_id),"
                " tool_call_id = COALESCE(?, tool_call_id)"
                " WHERE change_set_id = ? AND status = ?",
                (
                    new_status,
                    now,
                    result_pins,
                    evidence,
                    session_id,
                    approval_id,
                    tool_call_id,
                    change_set_id,
                    expected_status,
                ),
            )
            connection.commit()
        return cursor.rowcount == 1

    def commit_project_change_set(
        self,
        *,
        change_set_id: str,
        project_id: str,
        pid_writes: list[tuple[str, int, str]],
        cable_writes: list[tuple[str, int, str]],
        repin_actions: list[tuple[str, int, int]],
        declared_pins: dict[str, int],
        member_identity: list[tuple[str, str]],
        known_symbol_keys: frozenset[str],
        instrument_symbol_keys: frozenset[str],
        history_entries: list[Any],
        evidence_base: dict[str, Any],
        result_pins: str,
        history_limit: int = 100,
        audit: AuditRecordDraft,
        tool_call: ToolCallRecord,
        approval: ToolApproval,
        session: AgentSession,
    ) -> None:
        """M13-D4 atomic governed multi-domain commit (D85-hardened): ONE
        BEGIN IMMEDIATE carrying, in order —

        1. full in-transaction C1: project membership identity plus every
           declared pin vs the current revisions on the WRITE connection
           (unmutated members included);
        2. approval liveness CAS: the approval row must still be 'approved'
           in the database — single consumption is enforced HERE, not from
           an in-memory snapshot;
        3. P&ID CAS writes that also push the previous revision onto the
           undo stack, clear redo, and write a document_history row, so
           undo()/history semantics are identical to apply_transaction;
        4. Cable CAS writes;
        5. per re-pin: re-read the link on the write connection and re-run
           the frozen D3 endpoint facts (membership, segment, endpoint,
           equipment predicate, current revisions) — the in-transaction
           result must equal the approval-bound pins or everything rolls
           back;
        6. the governance audit (exactly one applied record) whose
           record_id enters the change-set evidence;
        7. the change-set approved->applied CAS carrying the full evidence.

        Any failure rolls back EVERYTHING — a change set can never leave a
        half-project state."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")

                # (1) full C1: membership identity + every declared pin.
                actual_members = sorted(
                    (str(row[0]), str(row[1]))
                    for row in connection.execute(
                        "SELECT m.document_id, r.domain FROM project_documents m "
                        "JOIN documents_registry r ON r.document_id = m.document_id "
                        "WHERE m.project_id = ?",
                        (project_id,),
                    ).fetchall()
                )
                # The expected member set is derived from the DECLARED pins
                # themselves — a preflight snapshot can never weaken this
                # check (concurrent membership drift is caught here).
                expected_members = sorted(
                    (document_id, domain) for document_id, domain in actual_members
                )
                if {document_id for document_id, _domain in actual_members} != set(
                    declared_pins
                ):
                    raise StoreDocumentIdentityError(
                        "project membership drifted between approval and commit"
                    )
                member_identity = expected_members
                for document_id, domain in member_identity:
                    declared = int(declared_pins[document_id])
                    if domain == "cable":
                        row = connection.execute(
                            "SELECT revision FROM cable_documents WHERE document_id = ?",
                            (document_id,),
                        ).fetchone()
                    else:
                        row = connection.execute(
                            "SELECT revision FROM documents WHERE id = ?", (document_id,)
                        ).fetchone()
                    current = None if row is None else int(row[0])
                    if current != declared:
                        raise StoreRevisionConflictError(
                            f"member {document_id!r} declared pin {declared} "
                            f"is not the current revision {current}"
                        )

                # (2) approval liveness on the write connection.
                approval_row = connection.execute(
                    "SELECT status FROM agent_approvals WHERE id = ?", (approval.id,)
                ).fetchone()
                if approval_row is None or str(approval_row[0]) != "approved":
                    raise StoreDocumentIdentityError(
                        "approval is not live (already consumed or missing)"
                    )

                # (3) P&ID CAS writes with undo/redo + history parity.
                history_by_doc = {entry.document_id: entry for entry in history_entries}
                for document_id, new_revision, data_json in pid_writes:
                    current = connection.execute(
                        "SELECT revision, data_json, undo_json, redo_json FROM documents WHERE id = ?",
                        (document_id,),
                    ).fetchone()
                    if current is None or int(current["revision"]) != new_revision - 1:
                        raise StoreRevisionConflictError(
                            f"pid document {document_id!r} no longer has revision "
                            f"{new_revision - 1}"
                        )
                    undo_stack = json.loads(str(current["undo_json"] or "[]"))
                    undo_stack.append(json.loads(str(current["data_json"])))
                    undo_stack = undo_stack[-history_limit :]
                    connection.execute(
                        "UPDATE documents SET revision = ?, data_json = ?, undo_json = ?, "
                        "redo_json = '[]', updated_at = ? WHERE id = ? AND revision = ?",
                        (
                            new_revision,
                            data_json,
                            json.dumps(undo_stack, ensure_ascii=False),
                            now,
                            document_id,
                            new_revision - 1,
                        ),
                    )
                    history = history_by_doc.get(document_id)
                    if history is not None:
                        connection.execute(
                            "INSERT INTO document_history ("
                            " document_id, revision, timestamp, source, action, label,"
                            " operation_count, details_json"
                            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                history.document_id,
                                history.revision,
                                history.timestamp.isoformat(),
                                history.source,
                                history.action,
                                history.label,
                                history.operation_count,
                                json.dumps({}, ensure_ascii=False),
                            ),
                        )

                # (4) Cable CAS writes.
                for document_id, new_revision, data_json in cable_writes:
                    cursor = connection.execute(
                        "UPDATE cable_documents SET revision = ?, data_json = ?, "
                        "updated_at = ? WHERE document_id = ? AND revision = ?",
                        (new_revision, data_json, now, document_id, new_revision - 1),
                    )
                    if cursor.rowcount != 1:
                        raise StoreRevisionConflictError(
                            f"cable document {document_id!r} no longer has revision "
                            f"{new_revision - 1}"
                        )

                # (5) re-pin with in-transaction invariant re-validation.
                for link_id, pinned_source, pinned_target in repin_actions:
                    row = connection.execute(
                        "SELECT * FROM engineering_links WHERE link_id = ? AND deleted_at = ''",
                        (link_id,),
                    ).fetchone()
                    if row is None:
                        raise StoreDocumentIdentityError(
                            f"active link {link_id!r} not found for re-pin"
                        )
                    facts = self._link_endpoint_facts(
                        connection,
                        project_id=str(row["project_id"]),
                        source_document_id=str(row["source_document_id"]),
                        source_object_ref=str(row["source_object_ref"]),
                        source_endpoint=str(row["source_endpoint"]),
                        target_document_id=str(row["target_document_id"]),
                        target_object_ref=str(row["target_object_ref"]),
                        known_symbol_keys=known_symbol_keys,
                        instrument_symbol_keys=instrument_symbol_keys,
                        expected=(int(pinned_source), int(pinned_target)),
                    )
                    if facts != (int(pinned_source), int(pinned_target)):
                        raise StoreRevisionConflictError(
                            f"link {link_id!r} in-transaction pins differ from "
                            "the approval-bound pins"
                        )
                    connection.execute(
                        "UPDATE engineering_links SET pinned_source_revision = ?, "
                        "pinned_target_revision = ? WHERE link_id = ? AND deleted_at = ''",
                        (pinned_source, pinned_target, link_id),
                    )

                # (6) governance audit — its record_id enters the evidence.
                record = self._append_audit_record(connection, audit)
                evidence = {
                    **evidence_base,
                    "audit_record_ids": [record.record_id],
                }

                # (7) change-set transition with the full evidence.
                cursor = connection.execute(
                    "UPDATE project_change_sets SET status = 'applied', updated_at = ?,"
                    " result_pins = ?, evidence = ?, session_id = ?, approval_id = ?,"
                    " tool_call_id = ? WHERE change_set_id = ? AND status = 'approved'",
                    (
                        now,
                        result_pins,
                        json.dumps(evidence, ensure_ascii=False, sort_keys=True),
                        session.id,
                        approval.id,
                        tool_call.id,
                        change_set_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoreDocumentIdentityError(
                        f"change set {change_set_id!r} is not in 'approved' state"
                    )
                self._write_tool_call(connection, tool_call)
                self._write_tool_approval(connection, approval)
                self._write_agent_session(connection, session)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def change_set_failure_closeout(
        self,
        *,
        change_set_id: str,
        tool_call: ToolCallRecord,
        session: AgentSession,
        audit: AuditRecordDraft,
    ) -> None:
        """M13-D4 failure closeout (separate transaction, after the
        engineering transaction rolled back): change set -> refused (when it
        was approved), failed tool call, failed session, exactly one rejected
        audit — never any domain/link residue, never a half-closed harness."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                # Best-effort row transition: only an approved row becomes
                # refused here. A staged/applied row was never authorized in
                # this execution, so its status is left untouched; the failed
                # tool call / session / rejected audit are still recorded.
                connection.execute(
                    "UPDATE project_change_sets SET status = 'refused', updated_at = ?"
                    " WHERE change_set_id = ? AND status = 'approved'",
                    (now, change_set_id),
                )
                # Concurrent-replay guard: a tool call / session that already
                # reached a terminal state belongs to the SUCCESSFUL execution
                # and must never be rewritten by a losing closeout.
                cursor = connection.execute(
                    "UPDATE agent_tool_calls SET approval_id = ?, result_revision = ?,"
                    " status = ?, error_code = ?, completed_at = ?, metadata_json = ?"
                    " WHERE id = ? AND status = 'running'",
                    (
                        tool_call.approval_id,
                        tool_call.result_revision,
                        tool_call.status,
                        tool_call.error_code,
                        tool_call.completed_at.isoformat() if tool_call.completed_at else None,
                        json.dumps(tool_call.metadata, ensure_ascii=False),
                        tool_call.id,
                    ),
                )
                if cursor.rowcount == 1:
                    connection.execute(
                        "UPDATE agent_sessions SET actor = ?, project_id = ?, provider = ?,"
                        " model = ?, start_revision = ?, end_revision = ?, status = ?,"
                        " updated_at = ?, metadata_json = ? WHERE id = ? AND status = 'running'",
                        (
                            session.actor,
                            session.project_id,
                            session.provider,
                            session.model,
                            session.start_revision,
                            session.end_revision,
                            session.status,
                            session.updated_at.isoformat(),
                            json.dumps(session.metadata, ensure_ascii=False),
                            session.id,
                        ),
                    )
                    # Only a closeout that actually closed something records
                    # the rejection evidence; a pure no-op (the execution
                    # already reached a terminal state elsewhere) appends
                    # nothing — the raised refusal is the evidence.
                    self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def save_change_set_analysis(
        self,
        *,
        change_set_id: str,
        expected_status: str = "staged",
        impacted: str | None = None,
        preview: str | None = None,
    ) -> bool:
        """Controlled primitive for persisting impact/preview snapshots onto a
        staged change-set row (M13-D3). CAS on expected_status; False changes
        nothing."""
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "UPDATE project_change_sets SET updated_at = ?,"
                " impacted = COALESCE(?, impacted),"
                " preview = COALESCE(?, preview)"
                " WHERE change_set_id = ? AND status = ?",
                (now, impacted, preview, change_set_id, expected_status),
            )
            connection.commit()
        return cursor.rowcount == 1

    def list_change_sets(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM project_change_sets WHERE project_id = ?"
                " ORDER BY change_set_id",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def engineering_link_failure_closeout(
        self,
        *,
        tool_call: ToolCallRecord,
        session: AgentSession,
        audit: AuditRecordDraft,
    ) -> None:
        """Failure closeout (mirrors cable_failure_closeout): failed tool call
        + session closure + refusal audit in one transaction — a refused link
        mutation never leaves a successful audit or a half-closed harness."""
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                self._write_tool_call(connection, tool_call)
                self._write_agent_session(connection, session)
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def get_cable_envelope(self, document_id: str) -> tuple[int, str] | None:
        """(revision, data_json) of one cable document, or None. Pure read of
        the cable plane — P&ID ids never resolve here (fail-closed isolation)."""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT revision, data_json FROM cable_documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        if row is None:
            return None
        return int(row[0]), str(row[1])

    def commit_cable_write(
        self,
        *,
        document_id: str,
        expected_revision: int,
        data_json: str,
        new_revision: int,
        audit: AuditRecordDraft,
        tool_call: ToolCallRecord,
        approval: ToolApproval | None,
        session: AgentSession,
    ) -> None:
        """The single atomic Cable governed write (M11-D2): envelope CAS +
        payload + tool-call closure + approval consumption + session closure +
        audit append in one BEGIN IMMEDIATE. Any failure rolls back everything."""

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    "UPDATE cable_documents SET revision = ?, data_json = ?, updated_at = ? "
                    "WHERE document_id = ? AND revision = ?",
                    (new_revision, data_json, datetime.now(UTC).isoformat(), document_id, expected_revision),
                )
                if cursor.rowcount != 1:
                    raise StoreRevisionConflictError(
                        f"cable document {document_id!r} no longer has revision {expected_revision}"
                    )
                self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                self._write_agent_session(connection, session)
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def cable_failure_closeout(
        self,
        *,
        tool_call: ToolCallRecord,
        session: AgentSession,
        audit: AuditRecordDraft,
    ) -> None:
        """Failure-closeout transaction (M11-D2 R11-D2-3): failed tool call +
        failed session + exactly one rejected audit fact, bound to the call.
        If this transaction itself cannot persist, it rolls back and raises —
        the caller must let the original error propagate (level-2 honesty)."""

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                self._write_tool_call(connection, tool_call)
                self._write_agent_session(connection, session)
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    # ------------------------------------------------------ release evidence

    def commit_release(
        self,
        state: ReviewState,
        *,
        expected_governance_seq: int,
        expected_engineering_revision: int,
        release_id: str,
        manifest_sha256: str,
        package_sha256: str,
        package_blob: bytes,
        audit: AuditRecordDraft,
        extra_audits: tuple[AuditRecordDraft, ...] = (),
    ) -> None:
        """The single atomic primitive that lands one release (M9-WS2, Gate-frozen).

        One short ``BEGIN IMMEDIATE`` transaction performs, in order: the
        engineering-revision recheck (a drawing edit that raced Phase A fails the
        whole release here), the governance CAS, the ReviewState write, the
        immutable evidence-package row, and the ``release.released`` audit. Any
        failure rolls back everything — a released-never-happened is the only
        acceptable partial outcome. Package bytes are generated in Phase A (in
        memory, no DB write lock held) and passed in ready to persist.
        """

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT revision FROM documents WHERE id = ?",
                    (state.document_id,),
                ).fetchone()
                current_revision = row["revision"] if row is not None else None
                if current_revision != expected_engineering_revision:
                    raise ReviewStateConflictError(
                        f"engineering revision of {state.document_id!r} moved from "
                        f"{expected_engineering_revision} to {current_revision} "
                        "while the evidence package was being built; retry the release"
                    )
                cursor = connection.execute(
                    """
                    UPDATE engineering_review_state
                    SET governance_seq = ?, data_json = ?, updated_at = ?
                    WHERE document_id = ? AND governance_seq = ?
                    """,
                    (
                        state.governance_seq,
                        self._encode(state.model_dump(mode="json")),
                        datetime.now(UTC).isoformat(),
                        state.document_id,
                        expected_governance_seq,
                    ),
                )
                if cursor.rowcount != 1:
                    raise ReviewStateConflictError(
                        f"review state of {state.document_id!r} moved past governance "
                        f"seq {expected_governance_seq}; retry against the fresh state"
                    )
                connection.execute(
                    """
                    INSERT INTO release_evidence_packages
                        (release_id, document_id, manifest_sha256, package_sha256,
                         package_blob, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        release_id,
                        state.document_id,
                        manifest_sha256,
                        package_sha256,
                        sqlite3.Binary(package_blob),
                        datetime.now(UTC).isoformat(),
                    ),
                )
                self._append_audit_record(connection, audit)
                for extra in extra_audits:
                    self._append_audit_record(connection, extra)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def get_release_package(self, release_id: str) -> ReleaseEvidencePackage | None:
        """The immutable evidence package of one release, or None."""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT release_id, document_id, manifest_sha256, package_sha256,
                       package_blob, created_at
                FROM release_evidence_packages WHERE release_id = ?
                """,
                (release_id,),
            ).fetchone()
        if row is None:
            return None
        return ReleaseEvidencePackage(
            release_id=row["release_id"],
            document_id=row["document_id"],
            manifest_sha256=row["manifest_sha256"],
            package_sha256=row["package_sha256"],
            package_blob=bytes(row["package_blob"]),
            created_at=row["created_at"],
        )

    def delete(
        self,
        document_id: str,
        *,
        expected_revision: int,
        audit: AuditRecordDraft | None = None,
    ) -> bool:
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    "DELETE FROM documents WHERE id = ? AND revision = ?",
                    (document_id, expected_revision),
                )
                if cursor.rowcount == 1:
                    if _registry_available(connection):
                        connection.execute(
                            "DELETE FROM documents_registry WHERE document_id = ?",
                            (document_id,),
                        )
                    # The audit row deliberately has no foreign key to documents: the
                    # evidence for a deletion must outlive the deleted document.
                    if audit is not None:
                        self._append_audit_record(connection, audit)
                    connection.commit()
                    return True

                current = connection.execute(
                    "SELECT revision FROM documents WHERE id = ?",
                    (document_id,),
                ).fetchone()
                connection.rollback()
                if current is None:
                    return False
                raise StoreRevisionConflictError(
                    f"document {document_id} no longer has revision {expected_revision}; "
                    f"current revision is {current['revision']}"
                )
            except Exception:
                connection.rollback()
                raise

    def list(self) -> list[DocumentSummary]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT data_json FROM documents ORDER BY updated_at DESC"
            ).fetchall()
        summaries: list[DocumentSummary] = []
        for row in rows:
            document = Document.model_validate_json(row["data_json"])
            summaries.append(
                DocumentSummary(
                    id=document.id,
                    name=document.name,
                    revision=document.revision,
                    element_count=len(document.elements),
                    updated_at=document.updated_at,
                    metadata=document.metadata,
                )
            )
        return summaries

    def list_history(self, document_id: str, limit: int = 100) -> list[HistoryEntry]:
        return [
            HistoryEntry.model_validate(
                {key: value for key, value in item.items() if key != "details"}
            )
            for item in self.list_history_detailed(document_id, limit)
        ]

    def get_history_revision_detailed(
        self,
        document_id: str,
        revision: int,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, document_id, revision, timestamp, source, action, label,
                       operation_count, details_json
                FROM document_history
                WHERE document_id = ? AND revision = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (document_id, revision),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        raw_details = item.pop("details_json", "{}")
        try:
            details = json.loads(raw_details) if raw_details else {}
        except json.JSONDecodeError:
            details = {"decode_error": True}
        item["details"] = details if isinstance(details, dict) else {}
        return item

    def list_history_detailed(self, document_id: str, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 500))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, document_id, revision, timestamp, source, action, label,
                       operation_count, details_json
                FROM document_history
                WHERE document_id = ?
                ORDER BY revision DESC, id DESC
                LIMIT ?
                """,
                (document_id, safe_limit),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            raw_details = item.pop("details_json", "{}")
            try:
                details = json.loads(raw_details) if raw_details else {}
            except json.JSONDecodeError:
                details = {"decode_error": True}
            item["details"] = details if isinstance(details, dict) else {}
            result.append(item)
        return result

    def create_agent_session(self, session: AgentSession) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_sessions (
                    id, document_id, actor, project_id, provider, model,
                    start_revision, end_revision, status, created_at, updated_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.id,
                    session.document_id,
                    session.actor,
                    session.project_id,
                    session.provider,
                    session.model,
                    session.start_revision,
                    session.end_revision,
                    session.status,
                    session.created_at.isoformat(),
                    session.updated_at.isoformat(),
                    self._encode(session.metadata),
                ),
            )

    def get_agent_session(self, session_id: str) -> AgentSession | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, document_id, actor, project_id, provider, model,
                       start_revision, end_revision, status, created_at, updated_at, metadata_json
                FROM agent_sessions WHERE id = ?
                """,
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        payload = dict(row)
        payload["metadata"] = json.loads(payload.pop("metadata_json") or "{}")
        return AgentSession.model_validate(payload)

    def _write_agent_session(self, connection: sqlite3.Connection, session: AgentSession) -> None:
        cursor = connection.execute(
            """
            UPDATE agent_sessions SET
                actor = ?, project_id = ?, provider = ?, model = ?,
                start_revision = ?, end_revision = ?, status = ?,
                updated_at = ?, metadata_json = ?
            WHERE id = ?
            """,
            (
                session.actor,
                session.project_id,
                session.provider,
                session.model,
                session.start_revision,
                session.end_revision,
                session.status,
                session.updated_at.isoformat(),
                self._encode(session.metadata),
                session.id,
            ),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"agent session not found: {session.id}")

    def update_agent_session(self, session: AgentSession) -> None:
        with self._lock, self._connect() as connection:
            self._write_agent_session(connection, session)

    def create_tool_approval(self, approval: ToolApproval) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
            INSERT INTO agent_approvals (
                id, session_id, tool_name, document_id, intent_hash, status,
                requested_by, resolved_by, reason, note, created_at, resolved_at, consumed_at,
                diff_preview_hash, evidence_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    approval.id,
                    approval.session_id,
                    approval.tool_name,
                    approval.document_id,
                    approval.intent_hash,
                    approval.status,
                    approval.requested_by,
                    approval.resolved_by,
                    approval.reason,
                    approval.note,
                    approval.created_at.isoformat(),
                    approval.resolved_at.isoformat() if approval.resolved_at else None,
                    approval.consumed_at.isoformat() if approval.consumed_at else None,
                    approval.diff_preview_hash,
                    self._encode(approval.evidence),
                ),
            )

    def get_tool_approval(self, approval_id: str) -> ToolApproval | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, session_id, tool_name, document_id, intent_hash, status,
                       requested_by, resolved_by, reason, note, created_at, resolved_at, consumed_at,
                       diff_preview_hash, evidence_json
                FROM agent_approvals WHERE id = ?
                """,
                (approval_id,),
            ).fetchone()
        return self._approval_from_row(row) if row is not None else None

    @staticmethod
    def _approval_from_row(row: sqlite3.Row) -> ToolApproval:
        payload = dict(row)
        raw_evidence = payload.pop("evidence_json", "{}")
        try:
            evidence = json.loads(raw_evidence) if raw_evidence else {}
        except json.JSONDecodeError:
            evidence = {}
        payload["evidence"] = evidence if isinstance(evidence, dict) else {}
        return ToolApproval.model_validate(payload)

    def _write_tool_approval(self, connection: sqlite3.Connection, approval: ToolApproval) -> None:
        cursor = connection.execute(
            """
            UPDATE agent_approvals SET
                status = ?, resolved_by = ?, reason = ?, note = ?,
                resolved_at = ?, consumed_at = ?, diff_preview_hash = ?, evidence_json = ?
            WHERE id = ?
            """,
            (
                approval.status,
                approval.resolved_by,
                approval.reason,
                approval.note,
                approval.resolved_at.isoformat() if approval.resolved_at else None,
                approval.consumed_at.isoformat() if approval.consumed_at else None,
                approval.diff_preview_hash,
                self._encode(approval.evidence),
                approval.id,
            ),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"tool approval not found: {approval.id}")

    def update_tool_approval(self, approval: ToolApproval) -> None:
        with self._lock, self._connect() as connection:
            self._write_tool_approval(connection, approval)

    def list_tool_approvals(self, session_id: str) -> list[ToolApproval]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, session_id, tool_name, document_id, intent_hash, status,
                       requested_by, resolved_by, reason, note, created_at, resolved_at, consumed_at,
                       diff_preview_hash, evidence_json
                FROM agent_approvals
                WHERE session_id = ?
                ORDER BY created_at ASC, id ASC
                """,
                (session_id,),
            ).fetchall()
        return [self._approval_from_row(row) for row in rows]

    def create_tool_call(self, record: ToolCallRecord) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_tool_calls (
                    id, session_id, tool_name, document_id, permission, risk, approval_id,
                    intent_hash, base_revision, result_revision, status, error_code,
                    started_at, completed_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.session_id,
                    record.tool_name,
                    record.document_id,
                    record.permission,
                    record.risk,
                    record.approval_id,
                    record.intent_hash,
                    record.base_revision,
                    record.result_revision,
                    record.status,
                    record.error_code,
                    record.started_at.isoformat(),
                    record.completed_at.isoformat() if record.completed_at else None,
                    self._encode(record.metadata),
                ),
            )

    def _write_tool_call(self, connection: sqlite3.Connection, record: ToolCallRecord) -> None:
        cursor = connection.execute(
            """
            UPDATE agent_tool_calls SET
                approval_id = ?, result_revision = ?, status = ?, error_code = ?,
                completed_at = ?, metadata_json = ?
            WHERE id = ?
            """,
            (
                record.approval_id,
                record.result_revision,
                record.status,
                record.error_code,
                record.completed_at.isoformat() if record.completed_at else None,
                self._encode(record.metadata),
                record.id,
            ),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"tool call not found: {record.id}")

    def update_tool_call(self, record: ToolCallRecord) -> None:
        with self._lock, self._connect() as connection:
            self._write_tool_call(connection, record)

    def get_tool_call(self, tool_call_id: str) -> ToolCallRecord | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, session_id, tool_name, document_id, permission, risk, approval_id,
                       intent_hash, base_revision, result_revision, status, error_code,
                       started_at, completed_at, metadata_json
                FROM agent_tool_calls WHERE id = ?
                """,
                (tool_call_id,),
            ).fetchone()
        if row is None:
            return None
        payload = dict(row)
        try:
            payload["metadata"] = json.loads(payload.pop("metadata_json") or "{}")
        except json.JSONDecodeError:
            payload["metadata"] = {}
        return ToolCallRecord.model_validate(payload)

    def list_tool_calls(self, session_id: str) -> list[ToolCallRecord]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, session_id, tool_name, document_id, permission, risk, approval_id,
                       intent_hash, base_revision, result_revision, status, error_code,
                       started_at, completed_at, metadata_json
                FROM agent_tool_calls
                WHERE session_id = ?
                ORDER BY started_at ASC, id ASC
                """,
                (session_id,),
            ).fetchall()
        result: list[ToolCallRecord] = []
        for row in rows:
            payload = dict(row)
            payload["metadata"] = json.loads(payload.pop("metadata_json") or "{}")
            result.append(ToolCallRecord.model_validate(payload))
        return result

    # ------------------------------------------------------- derived project index

    _PROJECT_INDEX_COLUMNS = (
        "document_id, document_name, revision, content_hash, graph_hash, builder_version, "
        "object_count, equipment_count, valve_count, instrument_count, signal_count, "
        "line_count, off_page_count, error_count, warning_count, graph_json, built_at, built_by"
    )

    def upsert_project_index(self, record: dict[str, Any]) -> None:
        """Insert or replace one derived index row (never part of the audit chain).

        The index is a cache of a pure function of the document, so it carries no
        engineering authority and is deliberately not audited: auditing a
        recomputable cache would add noise to the evidence chain without adding
        evidence. Staleness is expressed by ``revision``/``content_hash`` instead.
        """

        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO project_index (
                    document_id, document_name, revision, content_hash, graph_hash,
                    builder_version, object_count, equipment_count, valve_count,
                    instrument_count, signal_count, line_count, off_page_count, error_count,
                    warning_count, graph_json, built_at, built_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id) DO UPDATE SET
                    document_name = excluded.document_name,
                    revision = excluded.revision,
                    content_hash = excluded.content_hash,
                    graph_hash = excluded.graph_hash,
                    builder_version = excluded.builder_version,
                    object_count = excluded.object_count,
                    equipment_count = excluded.equipment_count,
                    valve_count = excluded.valve_count,
                    instrument_count = excluded.instrument_count,
                    signal_count = excluded.signal_count,
                    line_count = excluded.line_count,
                    off_page_count = excluded.off_page_count,
                    error_count = excluded.error_count,
                    warning_count = excluded.warning_count,
                    graph_json = excluded.graph_json,
                    built_at = excluded.built_at,
                    built_by = excluded.built_by
                """,
                (
                    record["document_id"],
                    record["document_name"],
                    record["revision"],
                    record["content_hash"],
                    record["graph_hash"],
                    record["builder_version"],
                    record["object_count"],
                    record["equipment_count"],
                    record["valve_count"],
                    record["instrument_count"],
                    record["signal_count"],
                    record["line_count"],
                    record["off_page_count"],
                    record["error_count"],
                    record["warning_count"],
                    record["graph_json"],
                    record["built_at"],
                    record.get("built_by", ""),
                ),
            )

    def get_project_index(self, document_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                f"SELECT {self._PROJECT_INDEX_COLUMNS} FROM project_index WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_project_index(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT {self._PROJECT_INDEX_COLUMNS} FROM project_index ORDER BY document_id ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_project_index(self, document_id: str) -> bool:
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM project_index WHERE document_id = ?",
                (document_id,),
            )
            return cursor.rowcount == 1

    # -- M6 review aggregates ------------------------------------------------------------
    #
    # Three insert-only tables with no foreign key to `documents`, deliberately: review
    # evidence must outlive the drawing it is about, exactly like `audit_records`. The
    # methods below expose no update path at all, which is how "immutable" is enforced
    # rather than promised: a second insert with the same id conflicts, and there is no way
    # to rewrite a recorded decision.

    def insert_semantic_candidate(self, candidate: SemanticCandidate) -> None:
        with self._lock, self._connect() as connection:
            self._insert_semantic_candidate(connection, candidate)

    def _insert_semantic_candidate(
        self, connection: sqlite3.Connection, candidate: SemanticCandidate
    ) -> None:
        """Connection-scoped insert, so a batch filing can share one transaction."""

        connection.execute(
            """
            INSERT INTO semantic_candidates (
                candidate_id, source_document_id, source_revision, region_id,
                candidate_type, review_status_at_creation, producer_key,
                producer_version, contract_version, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                candidate.candidate_id,
                candidate.artifact.source_document_id,
                candidate.artifact.source_revision,
                candidate.region.region_id,
                candidate.candidate_type,
                candidate.review_status,
                candidate.producer.key,
                candidate.producer.version,
                candidate.contract,
                candidate.created_at.isoformat(),
                self._encode(candidate.model_dump(mode="json", by_alias=True)),
            ),
        )

    def get_semantic_candidate(self, candidate_id: str) -> SemanticCandidate | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM semantic_candidates WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        if row is None:
            return None
        return SemanticCandidate.model_validate_json(row["payload_json"])

    def _verify_m6_source_on_write_connection(
        self,
        connection: sqlite3.Connection,
        *,
        source_document_id: str,
        expected_source_revision: int,
        expected_source_content_hash: str,
    ) -> None:
        """Re-verify the pinned source triple inside a write transaction (D88-2).

        The window between a caller's pre-check and the write closes here: the document row
        is re-read on the write connection and compared with the pinned revision and content
        hash. Any drift fails the whole transaction closed.
        """

        row = connection.execute(
            "SELECT data_json FROM documents WHERE id = ?", (source_document_id,)
        ).fetchone()
        if row is None:
            raise M6FilingError(
                "source_snapshot_unavailable",
                f"source document {source_document_id!r} does not exist",
            )
        document = Document.model_validate_json(row["data_json"])
        if document.revision != expected_source_revision:
            raise M6FilingError(
                "source_revision_drift",
                f"source document {source_document_id!r} moved from pinned revision "
                f"{expected_source_revision} to {document.revision}",
            )
        if not expected_source_content_hash:
            raise M6FilingError(
                "source_snapshot_unavailable",
                "the pinned source carries no content hash to verify against",
            )
        # Deferred import: engineering_ir reaches the store through
        # flow_topology -> diagram_quality -> annotation_layout -> service, so a
        # module-level import here would close a cycle. The hash口径 itself stays
        # in exactly one place (engineering_ir.document_content_hash).
        from .engineering_ir import document_content_hash

        if document_content_hash(document) != expected_source_content_hash:
            raise M6FilingError(
                "source_content_drift",
                f"source document {source_document_id!r} content hash drifted at the "
                f"pinned revision {expected_source_revision}",
            )

    def _verify_m6_target_on_write_connection(
        self,
        connection: sqlite3.Connection,
        *,
        expected_target_document_id: str | None,
        expected_target_revision: int | None,
        expected_target_content_hash: str | None,
        expected_target_canvas: tuple[float, float] | None,
        expected_target_origin: tuple[float, float] | None,
    ) -> None:
        expectations = (
            expected_target_document_id,
            expected_target_revision,
            expected_target_content_hash,
            expected_target_canvas,
            expected_target_origin,
        )
        if all(value is None for value in expectations):
            return
        if any(value is None for value in expectations):
            raise M6FilingError(
                "target_expectation_incomplete",
                "target verification requires document, revision, content, canvas and origin",
            )
        row = connection.execute(
            "SELECT data_json FROM documents WHERE id = ?", (expected_target_document_id,)
        ).fetchone()
        if row is None:
            raise M6FilingError(
                "target_snapshot_unavailable",
                f"target document {expected_target_document_id!r} does not exist",
            )
        document = Document.model_validate_json(row["data_json"])
        if document.revision != expected_target_revision:
            raise M6FilingError(
                "target_revision_drift",
                f"target document {expected_target_document_id!r} moved from pinned revision "
                f"{expected_target_revision} to {document.revision}",
            )
        from .engineering_ir import document_content_hash

        if document_content_hash(document) != expected_target_content_hash:
            raise M6FilingError(
                "target_content_drift",
                f"target document {expected_target_document_id!r} content hash drifted at "
                f"pinned revision {expected_target_revision}",
            )
        actual_canvas = (document.canvas.width, document.canvas.height)
        if actual_canvas != expected_target_canvas:
            raise M6FilingError(
                "target_canvas_drift",
                f"target document {expected_target_document_id!r} canvas changed from "
                f"{expected_target_canvas} to {actual_canvas}",
            )
        origin = document.metadata.get("raster_origin", [0, 0])
        actual_origin = (
            tuple(origin)
            if isinstance(origin, (list, tuple)) and len(origin) == 2
            else None
        )
        if actual_origin != expected_target_origin:
            raise M6FilingError(
                "target_canvas_drift",
                f"target document {expected_target_document_id!r} origin changed from "
                f"{expected_target_origin} to {actual_origin}",
            )

    def _verify_m6_source_for_decision(
        self, connection: sqlite3.Connection, decision: ReviewDecision
    ) -> None:
        """Re-verify the *candidate's* pinned source inside the decision's write transaction.

        D89-1: the pin comes from the stored candidate row (insert-only, so it cannot have
        moved), never from caller-supplied parameters. A drifted or missing source refuses
        the decision before anything is written.
        """

        row = connection.execute(
            "SELECT payload_json FROM semantic_candidates WHERE candidate_id = ?",
            (decision.candidate_id,),
        ).fetchone()
        if row is None:
            raise M6FilingError(
                "candidate_not_found",
                f"decision references unknown candidate {decision.candidate_id!r}",
            )
        artifact = SemanticCandidate.model_validate_json(row["payload_json"]).artifact
        self._verify_m6_source_on_write_connection(
            connection,
            source_document_id=artifact.source_document_id,
            expected_source_revision=artifact.source_revision,
            expected_source_content_hash=artifact.content_hash,
        )

    def _check_decision_log_cas(
        self, connection: sqlite3.Connection, decision: ReviewDecision
    ) -> None:
        """Replay the candidate's decision log on the write connection and CAS the move.

        D89-2: ``current_status`` computed outside the transaction is a stale read by the
        time the write lands. Replaying on the write connection (under BEGIN IMMEDIATE)
        sees the locked state; if the log no longer supports the decision's claimed
        ``from_status``, the queue moved and the decision is refused — the conflict is
        expressed by the refusal, never by appending a contradictory decision.
        """

        candidate_row = connection.execute(
            "SELECT review_status_at_creation FROM semantic_candidates WHERE candidate_id = ?",
            (decision.candidate_id,),
        ).fetchone()
        if candidate_row is None:
            raise M6FilingError(
                "candidate_not_found",
                f"decision references unknown candidate {decision.candidate_id!r}",
            )
        status = str(candidate_row["review_status_at_creation"])
        rows = connection.execute(
            "SELECT payload_json FROM review_decisions WHERE candidate_id = ? "
            "ORDER BY decided_at ASC, review_decision_id ASC",
            (decision.candidate_id,),
        ).fetchall()
        for row in rows:
            logged = ReviewDecision.model_validate_json(row["payload_json"])
            if logged.from_status != status:
                raise M6FilingError(
                    "decision_log_out_of_order",
                    f"logged decision {logged.review_decision_id} claims to leave "
                    f"{logged.from_status!r} but the log is at {status!r}",
                )
            if not any(
                edge.from_state == status and edge.to_state == logged.to_status
                for edge in CANDIDATE_TRANSITIONS
            ):
                raise M6FilingError(
                    "decision_log_out_of_order",
                    f"logged transition {status!r} -> {logged.to_status!r} is not declared",
                )
            status = logged.to_status
        if decision.from_status != status:
            raise M6FilingError(
                "decision_state_moved",
                f"the decision claims to leave {decision.from_status!r} but the candidate "
                f"log is at {status!r}: a concurrent decision moved it — write nothing, "
                "let the caller re-read and re-decide",
            )

    @staticmethod
    def _m6_decision_audit(audit: AuditRecordDraft, decision: ReviewDecision) -> AuditRecordDraft:
        """The audit fact of a decision names the decision it belongs to (D89 suggestion)."""

        return audit.model_copy(
            update={
                "evidence": {
                    **audit.evidence,
                    "review_decision_id": decision.review_decision_id,
                }
            }
        )

    def file_semantic_candidates(
        self,
        entries: list[tuple[SemanticCandidate, ReviewDecision]],
        *,
        source_document_id: str,
        expected_source_revision: int,
        expected_source_content_hash: str,
        expected_target_document_id: str | None = None,
        expected_target_revision: int | None = None,
        expected_target_content_hash: str | None = None,
        expected_target_canvas: tuple[float, float] | None = None,
        expected_target_origin: tuple[float, float] | None = None,
    ) -> tuple[list[str], list[str]]:
        """File a batch of candidates and their filing decisions atomically (M6-2B-D2).

        One ``BEGIN IMMEDIATE`` transaction carries, in order:

        1. the **final** source verification on the write connection — the pinned
           ``(document, revision, content hash)`` triple is re-read and re-checked here,
           so the window between the caller's pre-check and the write cannot race;
        2. optional target verification under the same lock, when the caller supplies a
           complete target document/revision/content/canvas/origin expectation;
        3. the per-candidate identity pre-check — an unknown id is filed, an id already
           stored with identical (non-volatile) content is skipped as an idempotent
           re-filing, and an id stored with *different* content fails the whole batch;
        4. the candidate rows and their ``filed`` decision rows.

        Any failure rolls back everything: an ingest either files its full candidate set
        or leaves the review tables exactly as they were.
        """

        filed: list[str] = []
        already_present: list[str] = []
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                self._verify_m6_source_on_write_connection(
                    connection,
                    source_document_id=source_document_id,
                    expected_source_revision=expected_source_revision,
                    expected_source_content_hash=expected_source_content_hash,
                )
                self._verify_m6_target_on_write_connection(
                    connection,
                    expected_target_document_id=expected_target_document_id,
                    expected_target_revision=expected_target_revision,
                    expected_target_content_hash=expected_target_content_hash,
                    expected_target_canvas=expected_target_canvas,
                    expected_target_origin=expected_target_origin,
                )
                for candidate, decision in entries:
                    if (
                        candidate.artifact.source_document_id != source_document_id
                        or candidate.artifact.source_revision != expected_source_revision
                        or candidate.review_status != "proposed"
                        or decision.candidate_id != candidate.candidate_id
                        or decision.kind != "filed"
                        or decision.from_status != "proposed"
                        or decision.to_status != "needs_review"
                    ):
                        raise M6FilingError(
                            "batch_consistency_violation",
                            f"entry for candidate {candidate.candidate_id} does not match the "
                            "batch's pinned source or the born-proposed filing shape",
                        )
                    existing = connection.execute(
                        "SELECT payload_json FROM semantic_candidates WHERE candidate_id = ?",
                        (candidate.candidate_id,),
                    ).fetchone()
                    if existing is None:
                        self._insert_semantic_candidate(connection, candidate)
                        self._insert_review_decision(connection, decision)
                        filed.append(candidate.candidate_id)
                        continue
                    stored = SemanticCandidate.model_validate_json(existing["payload_json"])
                    if candidate_comparison_payload(stored) == candidate_comparison_payload(
                        candidate
                    ):
                        already_present.append(candidate.candidate_id)
                        continue
                    raise M6FilingError(
                        "candidate_identity_conflict",
                        f"candidate {candidate.candidate_id} exists with different content; "
                        "the identity is content-derived, so this is a contradiction, not "
                        "an update",
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return filed, already_present

    def list_semantic_candidates(
        self, *, source_document_id: str | None = None
    ) -> list[SemanticCandidate]:
        query = "SELECT payload_json FROM semantic_candidates"
        params: tuple[Any, ...] = ()
        if source_document_id is not None:
            query += " WHERE source_document_id = ?"
            params = (source_document_id,)
        query += " ORDER BY created_at ASC, candidate_id ASC"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [SemanticCandidate.model_validate_json(row["payload_json"]) for row in rows]

    def insert_review_decision(self, decision: ReviewDecision) -> None:
        with self._lock, self._connect() as connection:
            self._insert_review_decision(connection, decision)

    def record_review_decision(
        self, decision: ReviewDecision, *, audit: AuditRecordDraft | None = None
    ) -> str | None:
        """Write one review decision and its audit fact in one transaction (M6-2B-D3).

        A decision the queue acts on is a governance fact; its audit record is not a
        follow-up that may lag behind. When ``audit`` is given the two commit together or
        not at all, and the audit record id is returned. With ``audit=None`` this is
        exactly ``insert_review_decision``.
        """

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                # D89: the decision's source pin and its claimed from-status are re-verified
                # on the write connection before anything lands.
                self._verify_m6_source_for_decision(connection, decision)
                self._check_decision_log_cas(connection, decision)
                self._insert_review_decision(connection, decision)
                record = (
                    self._append_audit_record(
                        connection, self._m6_decision_audit(audit, decision)
                    )
                    if audit is not None
                    else None
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return record.record_id if record is not None else None

    def file_superseding_candidate(
        self,
        candidate: SemanticCandidate,
        *,
        filing_decision: ReviewDecision,
        supersede_decision: ReviewDecision,
        audit: AuditRecordDraft,
    ) -> str:
        """A reassignment's three rows and its audit fact, atomically (M6-2B-D3).

        Reassigning a binding never edits the old candidate: the corrected candidate is
        filed, and the old one is marked superseded by it. Four writes — the new candidate,
        its filing event, the supersede decision on the old candidate, and the audit fact —
        commit in one transaction. The source identity is derived from the *stored* old
        candidate (never from caller-supplied parameters — D89 review item): the new
        candidate's pinned artifact must agree with the old candidate's, and the source is
        re-verified against the documents table on the write connection. Any failure leaves
        both candidates exactly as they were. Returns the audit record id.
        """

        if filing_decision.candidate_id != candidate.candidate_id:
            raise ValueError("the filing decision must belong to the candidate being filed")
        if supersede_decision.successor_candidate_id != candidate.candidate_id:
            raise ValueError("the supersede decision must name the candidate being filed")
        if supersede_decision.candidate_id == candidate.candidate_id:
            raise ValueError("a candidate cannot supersede itself")
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                old_row = connection.execute(
                    "SELECT payload_json FROM semantic_candidates WHERE candidate_id = ?",
                    (supersede_decision.candidate_id,),
                ).fetchone()
                if old_row is None:
                    raise M6FilingError(
                        "candidate_not_found",
                        f"supersede references unknown candidate "
                        f"{supersede_decision.candidate_id!r}",
                    )
                old_artifact = SemanticCandidate.model_validate_json(
                    old_row["payload_json"]
                ).artifact
                # The corrected candidate must name the *same* pinned evidence chain —
                # a reassignment re-anchors a reading, it never moves the evidence.
                if (
                    candidate.artifact.source_document_id != old_artifact.source_document_id
                    or candidate.artifact.source_revision != old_artifact.source_revision
                    or candidate.artifact.content_hash != old_artifact.content_hash
                ):
                    raise M6FilingError(
                        "apply_identity_chain_mismatch",
                        "the corrected candidate's source identity disagrees with the "
                        "superseded candidate's",
                    )
                self._verify_m6_source_on_write_connection(
                    connection,
                    source_document_id=old_artifact.source_document_id,
                    expected_source_revision=old_artifact.source_revision,
                    expected_source_content_hash=old_artifact.content_hash,
                )
                # The new candidate's filing leaves "proposed"; the supersede CASes the old
                # candidate's log (a concurrent decision on it refuses the whole reassign).
                self._insert_semantic_candidate(connection, candidate)
                self._check_decision_log_cas(connection, filing_decision)
                self._insert_review_decision(connection, filing_decision)
                self._check_decision_log_cas(connection, supersede_decision)
                self._insert_review_decision(connection, supersede_decision)
                record = self._append_audit_record(
                    connection, self._m6_decision_audit(audit, supersede_decision)
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return record.record_id

    def list_review_decisions(self, candidate_id: str) -> list[ReviewDecision]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM review_decisions WHERE candidate_id = ? "
                "ORDER BY decided_at ASC, review_decision_id ASC",
                (candidate_id,),
            ).fetchall()
        return [ReviewDecision.model_validate_json(row["payload_json"]) for row in rows]

    def get_review_decision(self, review_decision_id: str) -> ReviewDecision | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM review_decisions WHERE review_decision_id = ?",
                (review_decision_id,),
            ).fetchone()
        if row is None:
            return None
        return ReviewDecision.model_validate_json(row["payload_json"])

    def record_confirmation(
        self,
        decision: ReviewDecision,
        finding: ConfirmedSemanticFinding,
        *,
        audit: AuditRecordDraft | None = None,
    ) -> str | None:
        """Write a confirmation and the finding it creates in one transaction.

        A confirmation is one decision that produces two durable rows. Writing them separately
        leaves a window where the state machine says ``confirmed`` and no finding can be traced
        to the person who decided — so both rows commit together, or neither does. The exception
        path rolls the transaction back through the connection's own context manager. When
        ``audit`` is given (M6-2B-D3), the decision's audit fact joins the same transaction:
        a confirmed fact never exists without its evidence, and the audit record id is returned.
        """

        if decision.kind != "human_confirm" or decision.to_status != "confirmed":
            raise ValueError(
                "record_confirmation writes a human confirmation; "
                f"got kind={decision.kind!r} to_status={decision.to_status!r}"
            )
        if finding.candidate_id != decision.candidate_id:
            raise ValueError("the finding and the decision must belong to the same candidate")
        if finding.review_decision_id != decision.review_decision_id:
            raise ValueError("the finding must cite the decision that produced it")
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                self._verify_m6_source_for_decision(connection, decision)
                self._check_decision_log_cas(connection, decision)
                self._insert_review_decision(connection, decision)
                self._insert_confirmed_finding(connection, finding)
                record = (
                    self._append_audit_record(
                        connection, self._m6_decision_audit(audit, decision)
                    )
                    if audit is not None
                    else None
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return record.record_id if record is not None else None

    def _insert_review_decision(
        self, connection: sqlite3.Connection, decision: ReviewDecision
    ) -> None:
        baseline = decision.baseline
        connection.execute(
            """
            INSERT INTO review_decisions (
                review_decision_id, candidate_id, kind, is_human, from_status, to_status,
                reviewer_identity, reviewer_action, baseline_revision, baseline_path,
                baseline_digest, decided_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision.review_decision_id,
                decision.candidate_id,
                decision.kind,
                1 if decision.is_human else 0,
                decision.from_status,
                decision.to_status,
                decision.reviewer_identity,
                decision.reviewer_action,
                baseline.baseline_revision if baseline is not None else None,
                baseline.comparison_path if baseline is not None else "",
                baseline.value_digest if baseline is not None else "",
                decision.decided_at.isoformat(),
                self._encode(decision.model_dump(mode="json", by_alias=True)),
            ),
        )

    def _insert_confirmed_finding(
        self, connection: sqlite3.Connection, finding: ConfirmedSemanticFinding
    ) -> None:
        connection.execute(
            """
            INSERT INTO confirmed_semantic_findings (
                finding_id, candidate_id, review_decision_id, source_document_id,
                source_revision, region_id, candidate_type, baseline_revision,
                confirmed_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                finding.finding_id,
                finding.candidate_id,
                finding.review_decision_id,
                finding.artifact.source_document_id,
                finding.artifact.source_revision,
                finding.region_id,
                finding.candidate_type,
                finding.baseline.baseline_revision,
                finding.confirmed_at.isoformat(),
                self._encode(finding.model_dump(mode="json", by_alias=True)),
            ),
        )

    def insert_confirmed_finding(self, finding: ConfirmedSemanticFinding) -> None:
        with self._lock, self._connect() as connection:
            self._insert_confirmed_finding(connection, finding)

    def get_confirmed_finding(self, finding_id: str) -> ConfirmedSemanticFinding | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM confirmed_semantic_findings WHERE finding_id = ?",
                (finding_id,),
            ).fetchone()
        if row is None:
            return None
        return ConfirmedSemanticFinding.model_validate_json(row["payload_json"])

    def list_confirmed_findings(
        self, *, source_document_id: str | None = None
    ) -> list[ConfirmedSemanticFinding]:
        query = "SELECT payload_json FROM confirmed_semantic_findings"
        params: tuple[Any, ...] = ()
        if source_document_id is not None:
            query += " WHERE source_document_id = ?"
            params = (source_document_id,)
        query += " ORDER BY confirmed_at ASC, finding_id ASC"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [ConfirmedSemanticFinding.model_validate_json(row["payload_json"]) for row in rows]

    # ----------------------------------------------------------------------------------
    # M6-2B-D4: patch persistence + the governed apply ledger (schema v17).
    #
    # m6_structured_patches is truly append-only: a patch's content IS its identity, so a
    # second insert of the same id is idempotent only when the content is byte-identical;
    # same id with different content is a contradiction and fails closed. There is no update
    # or delete method.
    #
    # m6_apply_records is the CAS-constrained lifecycle ledger (D87-3): the only legal
    # transitions are applied->reverted (the compensation revert, inside commit_m6_revert)
    # and applied->superseded; both carry the original status as the CAS guard, and no
    # other write path exists.
    # ----------------------------------------------------------------------------------

    def insert_structured_patch(
        self,
        *,
        patch_id: str,
        finding_ids: list[str],
        intent: str,
        policy_disposition: str,
        operations_json: str,
        compiler_name: str,
        compiler_version: str,
        compiler_rules: str,
        baseline_revision: int,
        canonical_digest: str,
        source_document_id: str,
        target_document_id: str,
        audit: AuditRecordDraft | None = None,
    ) -> bool:
        """Persist one compiled patch. Append-only: identical re-insert is a no-op proof.

        Returns True when the row was created, False when an identical row already existed
        (compilation is idempotent, so re-compiling a finding is not a new fact). When
        ``audit`` is given it commits in the same transaction as the new row.
        """

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                existing = connection.execute(
                    "SELECT canonical_digest, operations_json, finding_ids_json, intent, "
                    "baseline_revision, source_document_id, target_document_id "
                    "FROM m6_structured_patches WHERE patch_id = ?",
                    (patch_id,),
                ).fetchone()
                if existing is not None:
                    identical = (
                        str(existing["canonical_digest"]) == canonical_digest
                        and str(existing["operations_json"]) == operations_json
                        and str(existing["finding_ids_json"]) == json.dumps(finding_ids)
                        and str(existing["intent"]) == intent
                        and int(existing["baseline_revision"]) == baseline_revision
                        and str(existing["source_document_id"]) == source_document_id
                        and str(existing["target_document_id"]) == target_document_id
                    )
                    if identical:
                        connection.commit()
                        return False
                    raise M6FilingError(
                        "patch_identity_conflict",
                        f"patch {patch_id} exists with different content; a patch id is derived "
                        "from its content, so this is a contradiction, not an update",
                    )
                connection.execute(
                    """
                    INSERT INTO m6_structured_patches (
                        patch_id, finding_ids_json, intent, policy_disposition, operations_json,
                        compiler_name, compiler_version, compiler_rules, baseline_revision,
                        canonical_digest, source_document_id, target_document_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        patch_id,
                        json.dumps(finding_ids),
                        intent,
                        policy_disposition,
                        operations_json,
                        compiler_name,
                        compiler_version,
                        compiler_rules,
                        baseline_revision,
                        canonical_digest,
                        source_document_id,
                        target_document_id,
                        datetime.now(UTC).isoformat(),
                    ),
                )
                if audit is not None:
                    self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return True

    def get_structured_patch(self, patch_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM m6_structured_patches WHERE patch_id = ?", (patch_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def list_structured_patches(
        self, *, target_document_id: str | None = None
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM m6_structured_patches"
        params: tuple[Any, ...] = ()
        if target_document_id is not None:
            query += " WHERE target_document_id = ?"
            params = (target_document_id,)
        query += " ORDER BY created_at ASC, patch_id ASC"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_apply_record(self, apply_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM m6_apply_records WHERE apply_id = ?", (apply_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def list_apply_records(
        self,
        *,
        target_document_id: str | None = None,
        patch_id: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if target_document_id is not None:
            clauses.append("target_document_id = ?")
            params.append(target_document_id)
        if patch_id is not None:
            clauses.append("patch_id = ?")
            params.append(patch_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM m6_apply_records {where} "
                "ORDER BY applied_at ASC, apply_id ASC",
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def _replay_m6_candidate_status(
        self, connection: sqlite3.Connection, candidate_id: str
    ) -> str:
        """Replay one candidate's decision log on *this* connection to its current status.

        Shared by the decision-log CAS (D89-2) and the apply-time identity cross-check
        (D87-3 L1): the read happens on the write connection, so it sees the locked state.
        """

        candidate_row = connection.execute(
            "SELECT review_status_at_creation FROM semantic_candidates WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        if candidate_row is None:
            raise M6FilingError(
                "candidate_not_found",
                f"unknown candidate {candidate_id!r}",
            )
        status = str(candidate_row["review_status_at_creation"])
        rows = connection.execute(
            "SELECT payload_json FROM review_decisions WHERE candidate_id = ? "
            "ORDER BY decided_at ASC, review_decision_id ASC",
            (candidate_id,),
        ).fetchall()
        for row in rows:
            logged = ReviewDecision.model_validate_json(row["payload_json"])
            if logged.from_status != status:
                raise M6FilingError(
                    "decision_log_out_of_order",
                    f"logged decision {logged.review_decision_id} claims to leave "
                    f"{logged.from_status!r} but the log is at {status!r}",
                )
            if not any(
                edge.from_state == status and edge.to_state == logged.to_status
                for edge in CANDIDATE_TRANSITIONS
            ):
                raise M6FilingError(
                    "decision_log_out_of_order",
                    f"logged transition {status!r} -> {logged.to_status!r} is not declared",
                )
            status = logged.to_status
        return status

    def _cross_check_apply_identity(
        self,
        connection: sqlite3.Connection,
        *,
        patch_id: str,
        candidate_id: str,
        target_document_id: str,
    ) -> SourceArtifactRef:
        """D87-3 L1: the identity chain an apply record claims, cross-checked on the write
        connection — patch exists, digest re-derives to its id, every finding exists and
        replays to confirmed, the candidate belongs to those findings, and the source/target
        pair agrees on both sides. Any mismatch fails the whole transaction. Returns the
        candidate's pinned artifact (the source identity is derived from the stored evidence,
        never from caller-supplied parameters)."""

        patch_row = connection.execute(
            "SELECT * FROM m6_structured_patches WHERE patch_id = ?", (patch_id,)
        ).fetchone()
        if patch_row is None:
            raise M6FilingError(
                "patch_not_found", f"apply references unknown patch {patch_id!r}"
            )
        # L1②: the stored digest must re-derive to the patch id, and the id is the digest.
        from .m6_candidate_core import canonical_digest
        from .m6_ingestion_contract import identity_prefix

        recomputed = identity_prefix("patch_id") + str(patch_row["canonical_digest"])
        if recomputed != patch_id:
            raise M6FilingError(
                "apply_identity_chain_mismatch",
                f"patch row {patch_id} does not re-derive from its stored digest",
            )
        # The digest input itself is re-computed from the stored row + findings, so a row
        # whose content was edited in place fails here instead of passing the id check.
        finding_ids = json.loads(str(patch_row["finding_ids_json"]))
        findings = []
        for finding_id in finding_ids:
            finding_row = connection.execute(
                "SELECT payload_json FROM confirmed_semantic_findings WHERE finding_id = ?",
                (finding_id,),
            ).fetchone()
            if finding_row is None:
                raise M6FilingError(
                    "apply_identity_chain_mismatch",
                    f"patch {patch_id} cites missing finding {finding_id}",
                )
            findings.append(
                ConfirmedSemanticFinding.model_validate_json(finding_row["payload_json"])
            )
        from .m6_candidate_core import finding_facts_payload

        rebuilt = canonical_digest(
            {
                "compiler": str(patch_row["compiler_name"]),
                "compiler_version": str(patch_row["compiler_version"]),
                "compiler_rules": str(patch_row["compiler_rules"]),
                "intent": str(patch_row["intent"]),
                "finding_facts": [finding_facts_payload(finding) for finding in findings][0]
                if len(findings) == 1
                else [finding_facts_payload(finding) for finding in findings],
                "operations": json.loads(str(patch_row["operations_json"])),
                "baseline_revision": int(patch_row["baseline_revision"]),
            }
        )
        if rebuilt != str(patch_row["canonical_digest"]):
            raise M6FilingError(
                "apply_identity_chain_mismatch",
                f"patch {patch_id} content hash does not recompute",
            )
        # L1③: every finding's candidate must replay to confirmed on the write connection.
        finding_candidate_ids: list[str] = []
        for finding in findings:
            replayed = self._replay_m6_candidate_status(connection, finding.candidate_id)
            if replayed != "confirmed":
                raise M6FilingError(
                    "finding_not_confirmed",
                    f"finding {finding.finding_id} replays to {replayed!r}, not confirmed",
                )
            finding_candidate_ids.append(finding.candidate_id)
        # L1④: the apply's candidate belongs to the findings.
        if candidate_id not in finding_candidate_ids:
            raise M6FilingError(
                "apply_identity_chain_mismatch",
                f"candidate {candidate_id} is not among the patch's findings",
            )
        # L1⑤: source/target agree on both sides.
        candidate_row = connection.execute(
            "SELECT payload_json FROM semantic_candidates WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        if candidate_row is None:
            raise M6FilingError(
                "apply_identity_chain_mismatch", f"unknown candidate {candidate_id!r}"
            )
        candidate = SemanticCandidate.model_validate_json(candidate_row["payload_json"])
        source_document_id = candidate.artifact.source_document_id
        if (
            str(patch_row["source_document_id"]) != source_document_id
            or str(patch_row["target_document_id"]) != target_document_id
            or candidate.target_document_id != target_document_id
        ):
            raise M6FilingError(
                "apply_identity_chain_mismatch",
                "source/target document ids disagree across candidate, patch and apply",
            )
        return candidate.artifact

    def commit_m6_apply(
        self,
        *,
        document: Document,
        expected_revision: int,
        history: HistoryEntry,
        history_details: dict[str, Any],
        audit: AuditRecordDraft,
        tool_call: ToolCallRecord,
        approval: ToolApproval | None,
        session: AgentSession,
        symbols: SymbolRegistry,
        apply_id: str,
        patch_id: str,
        candidate_id: str,
        baseline_revision: int,
        expected_semantic_identity: str,
        expected_semantic_path: str,
        expected_baseline_digest: str,
        history_limit: int = 100,
    ) -> None:
        """M6-2B-D4's single atomic governed-apply commit (L1+L3, M13 discipline).

        One BEGIN IMMEDIATE carries, in order: the L1 identity-chain cross-check; the final
        source verification against the candidate's pinned triple; the semantic baseline
        recheck on the *current* target read on the write connection; the N7 duplicate-apply
        guard; the document CAS write with undo/history parity; the apply ledger row
        (applied, bound to the audit record); and the harness close-out (tool call, approval
        consumption, session). Any failure rolls back everything — the caller closes out in
        a separate transaction with exactly one rejected audit.
        """

        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")

                # L1: the identity chain, cross-checked on the write connection.
                artifact = self._cross_check_apply_identity(
                    connection,
                    patch_id=patch_id,
                    candidate_id=candidate_id,
                    target_document_id=document.id,
                )
                # Final source verification against the candidate's pinned triple.
                self._verify_m6_source_on_write_connection(
                    connection,
                    source_document_id=artifact.source_document_id,
                    expected_source_revision=artifact.source_revision,
                    expected_source_content_hash=artifact.content_hash,
                )

                # N7: a patch that already has an applied record may not apply twice.
                existing = connection.execute(
                    "SELECT apply_id FROM m6_apply_records "
                    "WHERE patch_id = ? AND status = 'applied'",
                    (patch_id,),
                ).fetchone()
                if existing is not None:
                    raise M6FilingError(
                        "patch_already_applied",
                        f"patch {patch_id} already has applied record "
                        f"{existing['apply_id']}",
                    )

                # Semantic baseline recheck: recompute the reviewed value against the
                # current committed target on the write connection; a moved value is a
                # conflict, not a write.
                current_row = connection.execute(
                    "SELECT revision, data_json, undo_json FROM documents WHERE id = ?",
                    (document.id,),
                ).fetchone()
                if current_row is None or int(current_row["revision"]) != expected_revision:
                    raise StoreRevisionConflictError(
                        f"target document {document.id} no longer has revision "
                        f"{expected_revision}"
                    )
                current_document = Document.model_validate_json(current_row["data_json"])
                from .engineering_ir import build_engineering_graph
                from .m6_candidate_core import semantic_value, value_digest

                current_digest = value_digest(
                    expected_semantic_path,
                    semantic_value(
                        current_document,
                        build_engineering_graph(current_document, symbols),
                        expected_semantic_identity,
                        expected_semantic_path,
                    ),
                )
                if current_digest != expected_baseline_digest:
                    raise M6FilingError(
                        "semantic_baseline_moved",
                        f"the reviewed value at {expected_semantic_identity}/"
                        f"{expected_semantic_path} moved since the decision",
                    )

                # The document CAS write with undo/history parity (same shape as save()).
                undo_stack = json.loads(str(current_row["undo_json"] or "[]"))
                undo_stack.append(json.loads(str(current_row["data_json"])))
                undo_stack = undo_stack[-history_limit:]
                cursor = connection.execute(
                    "UPDATE documents SET revision = ?, data_json = ?, undo_json = ?, "
                    "redo_json = '[]', updated_at = ? WHERE id = ? AND revision = ?",
                    (
                        document.revision,
                        self._encode(document.model_dump(mode="json")),
                        json.dumps(undo_stack, ensure_ascii=False),
                        now,
                        document.id,
                        expected_revision,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoreRevisionConflictError(
                        f"target document {document.id} no longer has revision "
                        f"{expected_revision}"
                    )
                connection.execute(
                    """
                    INSERT INTO document_history (
                        document_id, revision, timestamp, source, action, label,
                        operation_count, details_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        history.document_id,
                        history.revision,
                        history.timestamp.isoformat(),
                        history.source,
                        history.action,
                        history.label,
                        history.operation_count,
                        self._encode(history_details),
                    ),
                )
                record = self._append_audit_record(connection, audit)
                self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                self._write_agent_session(connection, session)
                connection.execute(
                    """
                    INSERT INTO m6_apply_records (
                        apply_id, patch_id, candidate_id, source_document_id,
                        target_document_id, base_revision, result_revision, status,
                        tool_intent_hash, approval_id, audit_record_id, applied_at,
                        reverted_at, revert_apply_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'applied', ?, ?, ?, ?, '', '')
                    """,
                    (
                        apply_id,
                        patch_id,
                        candidate_id,
                        artifact.source_document_id,
                        document.id,
                        baseline_revision,
                        document.revision,
                        tool_call.intent_hash,
                        approval.id if approval is not None else "",
                        record.record_id,
                        now,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def commit_m6_revert(
        self,
        *,
        document: Document,
        expected_revision: int,
        history: HistoryEntry,
        history_details: dict[str, Any],
        audit: AuditRecordDraft,
        tool_call: ToolCallRecord,
        approval: ToolApproval | None,
        session: AgentSession,
        symbols: SymbolRegistry,
        revert_apply_id: str,
        revert_patch_id: str,
        original_apply_id: str,
        candidate_id: str,
        base_revision: int,
        expected_semantic_identity: str,
        expected_semantic_path: str,
        expected_post_digest: str,
        history_limit: int = 100,
    ) -> None:
        """The compensation revert (D87-3 L4): one transaction carries the inverse document
        write, the compensation apply record (status applied), and the original record's
        CAS transition applied->reverted with revert_apply_id/reverted_at backfilled. The
        original record must still be applied; a terminal or missing record refuses the
        whole transaction."""

        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                original = connection.execute(
                    "SELECT * FROM m6_apply_records WHERE apply_id = ?",
                    (original_apply_id,),
                ).fetchone()
                if original is None:
                    raise M6FilingError(
                        "apply_record_not_found",
                        f"revert references unknown apply record {original_apply_id!r}",
                    )
                if str(original["status"]) != "applied":
                    raise M6FilingError(
                        "apply_record_not_applied",
                        f"apply record {original_apply_id} is {original['status']!r}; "
                        "only an applied record can be reverted",
                    )
                self._cross_check_apply_identity(
                    connection,
                    patch_id=revert_patch_id,
                    candidate_id=candidate_id,
                    target_document_id=document.id,
                )
                artifact_row = connection.execute(
                    "SELECT payload_json FROM semantic_candidates WHERE candidate_id = ?",
                    (candidate_id,),
                ).fetchone()
                artifact = SemanticCandidate.model_validate_json(
                    artifact_row["payload_json"]
                ).artifact
                self._verify_m6_source_on_write_connection(
                    connection,
                    source_document_id=artifact.source_document_id,
                    expected_source_revision=artifact.source_revision,
                    expected_source_content_hash=artifact.content_hash,
                )
                current_row = connection.execute(
                    "SELECT revision, data_json, undo_json FROM documents WHERE id = ?",
                    (document.id,),
                ).fetchone()
                if current_row is None or int(current_row["revision"]) != expected_revision:
                    raise StoreRevisionConflictError(
                        f"target document {document.id} no longer has revision "
                        f"{expected_revision}"
                    )
                current_document = Document.model_validate_json(current_row["data_json"])
                from .engineering_ir import build_engineering_graph
                from .m6_candidate_core import semantic_value, value_digest

                current_digest = value_digest(
                    expected_semantic_path,
                    semantic_value(
                        current_document,
                        build_engineering_graph(current_document, symbols),
                        expected_semantic_identity,
                        expected_semantic_path,
                    ),
                )
                if current_digest != expected_post_digest:
                    raise M6FilingError(
                        "semantic_baseline_moved",
                        "the applied value moved since the apply; the revert would not "
                        "restore what the apply wrote",
                    )

                undo_stack = json.loads(str(current_row["undo_json"] or "[]"))
                undo_stack.append(json.loads(str(current_row["data_json"])))
                undo_stack = undo_stack[-history_limit:]
                cursor = connection.execute(
                    "UPDATE documents SET revision = ?, data_json = ?, undo_json = ?, "
                    "redo_json = '[]', updated_at = ? WHERE id = ? AND revision = ?",
                    (
                        document.revision,
                        self._encode(document.model_dump(mode="json")),
                        json.dumps(undo_stack, ensure_ascii=False),
                        now,
                        document.id,
                        expected_revision,
                    ),
                )
                if cursor.rowcount != 1:
                    raise StoreRevisionConflictError(
                        f"target document {document.id} no longer has revision "
                        f"{expected_revision}"
                    )
                connection.execute(
                    """
                    INSERT INTO document_history (
                        document_id, revision, timestamp, source, action, label,
                        operation_count, details_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        history.document_id,
                        history.revision,
                        history.timestamp.isoformat(),
                        history.source,
                        history.action,
                        history.label,
                        history.operation_count,
                        self._encode(history_details),
                    ),
                )
                record = self._append_audit_record(connection, audit)
                self._write_tool_call(connection, tool_call)
                if approval is not None:
                    self._write_tool_approval(connection, approval)
                self._write_agent_session(connection, session)
                connection.execute(
                    """
                    INSERT INTO m6_apply_records (
                        apply_id, patch_id, candidate_id, source_document_id,
                        target_document_id, base_revision, result_revision, status,
                        tool_intent_hash, approval_id, audit_record_id, applied_at,
                        reverted_at, revert_apply_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'applied', ?, ?, ?, ?, '', '')
                    """,
                    (
                        revert_apply_id,
                        revert_patch_id,
                        candidate_id,
                        artifact.source_document_id,
                        document.id,
                        base_revision,
                        document.revision,
                        tool_call.intent_hash,
                        approval.id if approval is not None else "",
                        record.record_id,
                        now,
                    ),
                )
                cursor = connection.execute(
                    "UPDATE m6_apply_records SET status = 'reverted', reverted_at = ?, "
                    "revert_apply_id = ? WHERE apply_id = ? AND status = 'applied'",
                    (now, revert_apply_id, original_apply_id),
                )
                if cursor.rowcount != 1:
                    raise M6FilingError(
                        "apply_record_not_applied",
                        f"apply record {original_apply_id} left 'applied' during the revert",
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def m6_apply_failure_closeout(
        self,
        *,
        tool_call: ToolCallRecord,
        session: AgentSession,
        audit: AuditRecordDraft,
    ) -> None:
        """M6-2B-D4 failure closeout (separate transaction, after the engineering
        transaction rolled back): failed tool call + failed session + exactly one rejected
        audit — never any document or ledger residue (M13's change-set discipline)."""

        with self._lock, self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                self._write_tool_call(connection, tool_call)
                self._write_agent_session(connection, session)
                self._append_audit_record(connection, audit)
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    # ----------------------------------------------------------------------------------
    # M7 phase 2A: proposal evidence. Append-only on purpose -- a replan must add a row,
    # never rewrite the record of what was proposed before it.
    # ----------------------------------------------------------------------------------

    def append_synthesis_proposal_evidence(self, evidence: SynthesisProposalEvidence) -> None:
        problems = evidence.problems()
        if problems:
            raise ValueError(
                "refusing to persist an incoherent proposal record: " + "; ".join(problems)
            )
        with self._lock, self._connect() as connection:
            existing = connection.execute(
                f"SELECT 1 FROM {PROPOSAL_EVIDENCE_TABLE} WHERE proposal_evidence_id = ?",
                (evidence.proposal_evidence_id,),
            ).fetchone()
            if existing is not None:
                raise ValueError(
                    f"proposal evidence {evidence.proposal_evidence_id} already exists; "
                    "the table is append-only"
                )
            clashing = connection.execute(
                f"SELECT 1 FROM {PROPOSAL_EVIDENCE_TABLE} "
                "WHERE session_id = ? AND proposal_attempt_index = ?",
                (evidence.session_id, evidence.proposal_attempt_index),
            ).fetchone()
            if clashing is not None:
                # The attempt index is the audit order, so two "attempt 2" rows in one session
                # is a broken trail rather than a row to append. The unique index is the
                # cross-process guard; this is the same refusal with a readable reason.
                raise ValueError(
                    f"session {evidence.session_id} already has an evidence row for attempt "
                    f"{evidence.proposal_attempt_index}; proposal_attempt_index must be unique "
                    "within a session"
                )
            connection.execute(
                f"""
                INSERT INTO {PROPOSAL_EVIDENCE_TABLE} (
                    proposal_evidence_id, session_id, document_id, proposal_attempt_index,
                    operation_accounting, validity, completeness, proposed_operation_count,
                    accepted_operation_count, compiled_operation_count, rejected_operation_count,
                    global_failure_reason, proposal_payload_digest, assessment_digest,
                    related_tool_call_id, created_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evidence.proposal_evidence_id,
                    evidence.session_id,
                    evidence.document_id,
                    evidence.proposal_attempt_index,
                    evidence.operation_accounting,
                    evidence.validity,
                    evidence.completeness,
                    evidence.proposed_operation_count,
                    evidence.accepted_operation_count,
                    evidence.compiled_operation_count,
                    evidence.rejected_operation_count,
                    evidence.global_failure_reason,
                    evidence.proposal_payload_digest,
                    evidence.assessment_digest,
                    evidence.related_tool_call_id,
                    evidence.created_at.isoformat(),
                    self._encode(evidence.model_dump(mode="json")),
                ),
            )
            connection.commit()

    def get_synthesis_proposal_evidence(
        self, proposal_evidence_id: str
    ) -> SynthesisProposalEvidence | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                f"SELECT payload_json FROM {PROPOSAL_EVIDENCE_TABLE} "
                "WHERE proposal_evidence_id = ?",
                (proposal_evidence_id,),
            ).fetchone()
        if row is None:
            return None
        return SynthesisProposalEvidence.model_validate_json(row["payload_json"])

    def list_synthesis_proposal_evidence(
        self, *, session_id: str | None = None
    ) -> list[SynthesisProposalEvidence]:
        query = f"SELECT payload_json FROM {PROPOSAL_EVIDENCE_TABLE}"
        params: tuple[Any, ...] = ()
        if session_id is not None:
            query += " WHERE session_id = ?"
            params = (session_id,)
        query += " ORDER BY proposal_attempt_index ASC, created_at ASC, proposal_evidence_id ASC"
        with self._lock, self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [SynthesisProposalEvidence.model_validate_json(row["payload_json"]) for row in rows]

    def latest_synthesis_proposal_evidence(
        self, session_id: str
    ) -> SynthesisProposalEvidence | None:
        """The most recent attempt for a session, which is the one session completion answers to."""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                f"SELECT payload_json FROM {PROPOSAL_EVIDENCE_TABLE} WHERE session_id = ? "
                "ORDER BY proposal_attempt_index DESC, created_at DESC, "
                "proposal_evidence_id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return SynthesisProposalEvidence.model_validate_json(row["payload_json"])

    def prune_project_index(self) -> list[str]:
        """Drop index rows whose document no longer exists; return their ids."""

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT document_id FROM project_index "
                "WHERE document_id NOT IN (SELECT id FROM documents) "
                "ORDER BY document_id ASC"
            ).fetchall()
            orphans = [str(row["document_id"]) for row in rows]
            if orphans:
                connection.execute(
                    "DELETE FROM project_index WHERE document_id NOT IN (SELECT id FROM documents)"
                )
        return orphans
