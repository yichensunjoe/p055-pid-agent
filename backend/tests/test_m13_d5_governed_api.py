"""M13-D5: change-set governed write path (HTTP stage/apply).

Hard locks: stage runs the SEALED D3 analyzer + shadow previewer and
persists via D2 primitives — zero engineering writes (pins unchanged);
apply routes through the full M10/D4 governed runtime (session -> approval
-> authorization -> atomic executor) with no copied domain logic; local
deployment may auto-resolve the operator approval, shared mode refuses it
(approval_not_self_served, fail-closed).
"""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from nl_approval_helpers import nl_apply, nl_prepare, nl_resolve
from test_m13_d4_executor import AS_OF, DEFAULT_PROJECT, Plane
from test_text_plan_surface import SENTENCE as NL_SENTENCE
from test_text_plan_surface import _JudgeStub as NLJudgeStub

from agentcad.config import Settings
from agentcad.main import create_app
from agentcad.project_change_set import change_set_intent_hash
from agentcad.project_readiness import ProjectReadinessService
from agentcad.typesafe import TypesafeClient


def _client(tmp_path: Path, name: str, plane: Plane, mode: str) -> TestClient:
    settings = Settings(
        database_path=tmp_path / name,
        cors_origins=["http://localhost:5173"],
        frontend_dist=tmp_path / "dist",
        deployment_mode=mode,  # type: ignore[arg-type]
        api_token="deployment-token" if mode == "shared" else None,
        operator_identity="李工",
    )
    return TestClient(create_app(settings))


def _stage_payload(plane: Plane) -> dict:
    intent = plane.intent()
    payload = intent.model_dump(mode="json")
    payload.pop("project_id")
    return payload


def test_stage_runs_shadow_preview_with_zero_engineering_writes(tmp_path: Path) -> None:
    plane = Plane(tmp_path, "stage.db")
    pins = plane.pins()
    client = _client(tmp_path, "stage.db", plane, "local")

    response = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
    )
    assert response.status_code == 200
    body = response.json()
    change_set_id = body["change_set_id"]
    assert body["status"] == "staged"
    assert body["impacted"]["affected_documents"]
    assert body["preview"]["intent_hash"] == change_set_intent_hash(plane.intent())

    # the shadow preview must not have moved any engineering fact
    assert plane.pins() == pins
    link = plane.store.get_engineering_link("lnk_seed")
    assert link["pinned_source_revision"] == pins[plane.cable_id]

    # exactly one governance-plane staged audit, chain intact
    staged_events = [
        e
        for e in plane.recorder.store.all_audit_records()
        if e.event_type == "project_change_set.staged"
    ]
    assert len(staged_events) == 1
    assert staged_events[0].project_id == DEFAULT_PROJECT
    assert staged_events[0].evidence["zero_engineering_writes"] is True
    assert plane.recorder.verify_chain().ok

    detail = client.get(f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}").json()
    assert detail["status"] == "staged"
    assert detail["preview"]["intent_hash"]
    assert detail["result_pins"] == {}
    assert detail["created_by"] == "web-user"


def test_apply_local_full_governed_flow(tmp_path: Path) -> None:
    plane = Plane(tmp_path, "apply.db")
    pins = plane.pins()
    client = _client(tmp_path, "apply.db", plane, "local")

    change_set_id = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
    ).json()["change_set_id"]

    applied = client.post(f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/apply")
    assert applied.status_code == 200
    result_pins = applied.json()["result_pins"]
    assert result_pins == {doc: pin + 1 for doc, pin in pins.items()}

    detail = client.get(f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}").json()
    assert detail["status"] == "applied"
    assert detail["result_pins"] == result_pins
    assert detail["approval_id"] and detail["session_id"] and detail["tool_call_id"]
    evidence = detail["evidence"]
    assert evidence["before_pins"] == pins
    assert evidence["after_pins"] == result_pins
    assert evidence["audit_record_ids"]

    # post-commit readiness hash equals the frozen in-transaction snapshot
    post = ProjectReadinessService(plane.store, plane.service, plane.cable).assess(
        project_id=DEFAULT_PROJECT, evaluation_as_of=AS_OF
    )
    assert evidence["readiness_result_hash"] == post.result_hash

    # governance chain survived the endpoint-driven flow
    assert plane.recorder.verify_chain().ok


def test_apply_twice_is_rejected_after_terminal_closeout(tmp_path: Path) -> None:
    plane = Plane(tmp_path, "twice.db")
    client = _client(tmp_path, "twice.db", plane, "local")
    change_set_id = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
    ).json()["change_set_id"]
    assert (
        client.post(
            f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/apply"
        ).status_code
        == 200
    )

    second = client.post(f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/apply")
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "change_set_not_staged"


def test_stage_invalid_intent_is_422(tmp_path: Path) -> None:
    plane = Plane(tmp_path, "invalid.db")
    client = _client(tmp_path, "invalid.db", plane, "local")
    response = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json={"base_member_pins": {}, "mutations": []},  # missing evaluation_as_of
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_intent"


def test_apply_fail_closed_in_shared_mode(tmp_path: Path) -> None:
    plane = Plane(tmp_path, "shared.db")
    headers = {"Authorization": "Bearer deployment-token"}
    client = _client(tmp_path, "shared.db", plane, "shared")

    staged = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
        headers=headers,
    )
    assert staged.status_code == 200
    change_set_id = staged.json()["change_set_id"]

    refused = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/apply",
        headers=headers,
    )
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "approval_not_self_served"
    # staging a row never mutated engineering state
    row = plane.store.get_change_set(change_set_id)
    assert row["status"] == "staged"
    assert json.loads(row["result_pins"]) == {}


def test_shared_full_chain_with_human_approval(tmp_path: Path) -> None:
    """D86-1: shared mode is fully usable with a token — stage, request the
    project-change approval, a HUMAN resolves it, then apply consumes that
    exact binding through the sealed M10 authorize validation."""
    plane = Plane(tmp_path, "shared_chain.db")
    headers = {"Authorization": "Bearer deployment-token"}
    client = _client(tmp_path, "shared_chain.db", plane, "shared")
    pins = plane.pins()

    change_set_id = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
        headers=headers,
    ).json()["change_set_id"]

    requested = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/approval-requests",
        headers=headers,
    )
    assert requested.status_code == 200
    request_body = requested.json()
    assert request_body["status"] == "pending"

    # the human decision rides the existing M10 resolve surface
    resolved = client.post(
        f"/api/v2/agent/approvals/{request_body['approval_id']}/resolve",
        json={"approved": True, "actor": "王工", "note": "现场复核通过"},
        headers=headers,
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "approved"

    applied = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/apply",
        json={
            "session_id": request_body["session_id"],
            "approval_id": request_body["approval_id"],
        },
        headers=headers,
    )
    assert applied.status_code == 200
    assert applied.json()["result_pins"] == {doc: pin + 1 for doc, pin in pins.items()}
    assert plane.pins() == applied.json()["result_pins"]

    detail = client.get(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}",
        headers=headers,
    ).json()
    assert detail["status"] == "applied"
    assert detail["evidence"]["after_pins"] == applied.json()["result_pins"]
    assert plane.recorder.verify_chain().ok


def test_shared_apply_rejects_mismatched_human_approval(tmp_path: Path) -> None:
    """An approval bound to change set A can never authorize change set B:
    the M10 authorize step hash-compares the exact intent binding."""
    plane = Plane(tmp_path, "shared_mismatch.db")
    headers = {"Authorization": "Bearer deployment-token"}
    client = _client(tmp_path, "shared_mismatch.db", plane, "shared")
    pins = plane.pins()

    cs_a = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
        headers=headers,
    ).json()["change_set_id"]
    cs_b = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
        headers=headers,
    ).json()["change_set_id"]
    approval_b = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{cs_b}/approval-requests",
        headers=headers,
    ).json()
    client.post(
        f"/api/v2/agent/approvals/{approval_b['approval_id']}/resolve",
        json={"approved": True, "actor": "王工"},
        headers=headers,
    )

    refused = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{cs_a}/apply",
        json={
            "session_id": approval_b["session_id"],
            "approval_id": approval_b["approval_id"],
        },
        headers=headers,
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "tool_intent_mismatch"
    # zero engineering movement, and both rows are still staged
    assert plane.pins() == pins
    assert plane.store.get_change_set(cs_a)["status"] == "staged"
    assert plane.store.get_change_set(cs_b)["status"] == "staged"


def test_approval_request_requires_staged_row(tmp_path: Path) -> None:
    plane = Plane(tmp_path, "local_req.db")
    client = _client(tmp_path, "local_req.db", plane, "local")
    change_set_id = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets",
        json=_stage_payload(plane),
    ).json()["change_set_id"]
    assert (
        client.post(
            f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/approval-requests"
        ).status_code
        == 200
    )
    # once approved/applied the row is no longer staged
    assert (
        client.post(
            f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/apply"
        ).status_code
        == 200
    )
    conflict = client.post(
        f"/api/v2/projects/{DEFAULT_PROJECT}/change-sets/{change_set_id}/approval-requests"
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "change_set_not_staged"


def test_shared_nl_pending_human_resolve_and_exact_apply(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(TypesafeClient, "judge", NLJudgeStub())
    settings = Settings(
        database_path=tmp_path / "shared_nl.db",
        cors_origins=["http://localhost:5173"],
        frontend_dist=tmp_path / "dist",
        deployment_mode="shared",
        api_token="deployment-token",
    )
    headers = {"Authorization": "Bearer deployment-token"}
    with TestClient(create_app(settings)) as client:
        created = client.post("/api/v2/documents", json={"name": "shared NL"}, headers=headers)
        assert created.status_code == 201, created.text
        document_id = created.json()["id"]
        body = {"sentence": NL_SENTENCE, "api_key": "test-key"}

        prepared = nl_prepare(client, document_id, "text-plan", body, headers=headers)
        assert prepared.status_code == 202, prepared.text
        pending = prepared.json()
        assert pending["approval_required"] is True
        assert client.app.state.service.get_document(document_id).revision == 0

        nl_resolve(client, pending, actor="王工", headers=headers)
        applied = nl_apply(client, document_id, "text-plan", body, pending, headers=headers)
        assert applied.status_code == 200, applied.text
        assert applied.json()["committed"] is True
        assert applied.json()["revision"] == 1
        assert client.app.state.service.get_document(document_id).revision == 1
        store = client.app.state.service.store
        assert store.get_tool_approval(pending["approval_id"]).status == "consumed"
        assert store.get_agent_session(pending["session_id"]).status == "completed"
