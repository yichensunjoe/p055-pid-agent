"""Wire contract for external agents submitting 1:100 DTTN plant layout specs to E001."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import Field

from .models import StrictModel
from .plant_layout_composer import (
    PlantLayoutSpec,
    PlantLayoutValidationReport,
    build_dttn_offgas_plant_layout_spec,
)

PLANT_LAYOUT_GUIDE_VERSION = "e001-plant-layout/1"
PLANT_LAYOUT_TOOL = "agent_draw_plant_layout"
PLANT_LAYOUT_AUDIT_KEY = "external_agent_plant_layout"
PLANT_LAYOUT_PAPER_SIZES: tuple[str, ...] = ("A1", "A0")

TITLE_BLOCK_SLOTS: tuple[str, ...] = (
    "project_name",
    "project_code",
    "sub_item_code",
    "specialty",
    "stage",
    "drawing_number",
    "revision",
    "sheet_number",
    "sheet_total",
    "scale",
    "confidentiality",
    "ip_cn",
    "ip_en",
    "prepared_by",
    "checked_by",
    "reviewed_by",
    "approved_by",
    "authorized_by",
    "approval_record_id",
)
TITLE_BLOCK_SLOT_SET: frozenset[str] = frozenset(TITLE_BLOCK_SLOTS)
SIGNOFF_SLOTS: tuple[str, ...] = (
    "prepared_by",
    "checked_by",
    "reviewed_by",
    "approved_by",
    "authorized_by",
)


class AgentPlantLayoutRequest(StrictModel):
    name: str = Field(min_length=1, max_length=240)
    task_id: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9._~-]+$")
    spec: dict[str, Any] | None = None
    preset: Literal["offgas_default"] | None = None
    paper_size: Literal["A0", "A1"] | None = None
    title_block: dict[str, str] = Field(default_factory=dict)
    general_notes: list[str] = Field(default_factory=list)
    revisions: list[dict[str, str]] = Field(default_factory=list)
    dry_run: bool = False


def plant_layout_guide() -> dict[str, Any]:
    return {
        "version": PLANT_LAYOUT_GUIDE_VERSION,
        "drawing_endpoint": "/api/v2/agent/draw-plant-layout",
        "verified_svg_endpoint": "/api/v2/documents/{document_id}/agent/verified.svg",
        "spec_schema": PlantLayoutSpec.model_json_schema(),
        "paper_sizes": list(PLANT_LAYOUT_PAPER_SIZES),
        "title_block_slots": list(TITLE_BLOCK_SLOTS),
        "rules": [
            "按 1:100 真实物理毫米比例绘制（100 mm 建筑实体 = 1 mm 图纸），支持 A1（841×594 mm，默认）与 A0（1189×841 mm）国家电投 SPIC · 电投钍能 DTTN 标准图框。",
            "物理设备间、设备条目与穿墙边界接口严禁混入抽象跨页符 OPC（off_page_connector / opc_*），进出厂房管道须改用 boundary_penetrations 与 wall_sleeves。",
            "建筑垂直轴号按 GB/T 50001 严禁使用字母 I（自动跳过 I/O/Z），闭合圆圈轴网与外围三道 45° 斜线尺寸链由引擎确定性自动生成。",
            "设备按真实物理外形（vertical_cylinder/horizontal_vessel/compressor_skid/retention_coil/cold_box/adsorption_skid/bottle_rack）及 rows×cols 阵列足额展开，fail-closed 零撞墙、零撞柱、零重叠并强制校核检修净距。",
            "标题栏仅接受已登记的 19 个槽位；签审栏（prepared_by/checked_by/reviewed_by/approved_by/authorized_by）及版次批准人默认留空，非空须绑定真实已批准人工 ToolApproval（approval_record_id）。",
            "正式落库前请先提交 dry_run=true 预检（零写库），通过后再以 dry_run=false 落库并凭 document_id 与 revision 拉取 verified.svg。",
        ],
        "example_preset": "offgas_default",
    }


def sanitize_plant_layout_revisions(
    revisions: Sequence[Mapping[str, str]],
    *,
    approved_by: str | None = None,
) -> list[dict[str, str]]:
    """Ensure revision rows never carry forged approvers without a bound ToolApproval."""
    allowed_approver = approved_by.strip() if approved_by else ""
    sanitized: list[dict[str, str]] = []
    for row in revisions:
        clean_row = {str(key): str(val) for key, val in row.items()}
        if not allowed_approver:
            clean_row["approved_by"] = ""
        else:
            raw_approver = clean_row.get("approved_by", "").strip()
            clean_row["approved_by"] = allowed_approver if raw_approver == allowed_approver else ""
        sanitized.append(clean_row)
    return sanitized


def resolve_base_plant_layout_spec(request: AgentPlantLayoutRequest) -> PlantLayoutSpec:
    """Resolve the raw PlantLayoutSpec from request.spec or a supported preset."""
    if request.spec is not None:
        return PlantLayoutSpec.model_validate(request.spec)
    if request.preset == "offgas_default":
        return build_dttn_offgas_plant_layout_spec(
            drawing_name=request.name.strip(),
            paper_size=request.paper_size or "A1",
        )
    raise ValueError("必须提供 spec 或有效的 preset（如 'offgas_default'）。")


def merge_plant_layout_spec(
    base_spec: PlantLayoutSpec,
    request: AgentPlantLayoutRequest,
    *,
    merged_title_block: dict[str, str],
    approved_by: str | None = None,
    document_id: str | None = None,
) -> PlantLayoutSpec:
    """Apply validated sheet overrides onto a base PlantLayoutSpec deterministically."""
    raw_revisions = request.revisions if request.revisions else base_spec.revisions
    sanitized_revisions = sanitize_plant_layout_revisions(
        raw_revisions, approved_by=approved_by
    )
    merged_notes = (
        list(request.general_notes) if request.general_notes else list(base_spec.general_notes)
    )
    return base_spec.model_copy(
        update={
            "drawing_name": request.name.strip(),
            "paper_size": request.paper_size or base_spec.paper_size,
            "title_block": dict(merged_title_block),
            "general_notes": merged_notes,
            "revisions": sanitized_revisions,
            "document_id": document_id,
        }
    )


def plant_layout_spec_digest(spec: PlantLayoutSpec) -> str:
    """Deterministic SHA-256 digest of canonical JSON for PlantLayoutSpec + sheet metadata."""
    payload = spec.model_dump(mode="json", exclude={"document_id"})
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def serialize_plant_layout_validation(report: PlantLayoutValidationReport) -> dict[str, Any]:
    error_count = sum(1 for item in report.issues if item.severity == "error")
    warning_count = sum(1 for item in report.issues if item.severity == "warning")
    return {
        "passed": report.passed,
        "error_count": error_count,
        "warning_count": warning_count,
        "declared_equipment_units": report.declared_equipment_units,
        "rendered_equipment_units": report.rendered_equipment_units,
        "issues": [
            {
                "code": item.code,
                "severity": item.severity,
                "message": item.message,
                "element_ids": list(item.element_ids),
                "details": dict(item.details),
            }
            for item in report.issues
        ],
    }
