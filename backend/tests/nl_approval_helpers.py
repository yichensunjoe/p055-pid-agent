"""Shared two-phase NL write driver used by the public-surface regressions."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from fastapi.testclient import TestClient


def nl_prepare(
    client: TestClient,
    document_id: str,
    surface: str,
    body: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
):
    return client.post(
        f"/api/v2/documents/{document_id}/agent/{surface}",
        json=body,
        headers=headers,
    )


def nl_resolve(
    client: TestClient,
    pending: dict[str, Any],
    *,
    actor: str = "王工",
    headers: dict[str, str] | None = None,
):
    response = client.post(
        f"/api/v2/agent/approvals/{pending['approval_id']}/resolve",
        json={"approved": True, "actor": actor, "note": "现场复核 exact intent"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    return response


def nl_apply(
    client: TestClient,
    document_id: str,
    surface: str,
    body: dict[str, Any],
    pending: dict[str, Any],
    *,
    approval_intent: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
):
    apply_body = {
        **body,
        "approval_id": pending["approval_id"],
        "approval_intent": deepcopy(approval_intent or pending["approval_intent"]),
    }
    return client.post(
        f"/api/v2/documents/{document_id}/agent/{surface}",
        json=apply_body,
        headers=headers,
    )


def nl_commit(
    client: TestClient,
    document_id: str,
    surface: str,
    body: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
):
    """Commit successful writes in two phases; return failures and dry-runs unchanged."""

    prepared = nl_prepare(client, document_id, surface, body, headers=headers)
    if prepared.status_code != 202:
        return prepared
    pending = prepared.json()
    nl_resolve(client, pending, headers=headers)
    return nl_apply(client, document_id, surface, body, pending, headers=headers)
