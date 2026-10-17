from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .audit_models import AuditContext, ProvenanceState
from .models import TransactionRequest, TransactionResult


@dataclass(frozen=True)
class NLExecution:
    approval_intent: dict[str, Any]
    transaction: TransactionRequest
    write: Callable[[AuditContext, ProvenanceState], TransactionResult]


__all__ = ["NLExecution"]
