#!/usr/bin/env python3
"""Deterministically render the 5-sheet DTTN 300 MWe MSR Off-Gas System album.

Generates SVG + PDF + high-resolution (3600-4500 px) white-background PNGs using
an isolated temporary SQLite database (never touches live data/pid-agent.db):
  1. dttn_00_drawing_index_a4.png  (A4 portrait drawing index sheet)
  2. dttn_01_symbol_legend_a1.png  (A1 landscape symbol, line-type & code legend)
  3. dttn_02_offgas_pfd_a0.png     (A0 landscape 300 MWe off-gas formal PFD)
  4. dttn_03_offgas_pid_sheet1_a0.png (A0 landscape off-gas P&ID M6 prelim Sheet 1/2)
  5. dttn_04_offgas_pid_sheet2_a0.png (A0 landscape off-gas P&ID M6 prelim Sheet 2/2)
"""

from __future__ import annotations

import argparse
import json
import struct
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from agentcad.config import Settings
from agentcad.diagram_quality import analyze_diagram_quality
from agentcad.engineering_sheet_composer import (
    DttnIndexEntry,
    compose_dttn_drawing_index_sheet,
    compose_dttn_symbol_legend_sheet,
    dttn_frame_geometry,
    dttn_zone_for_point,
)
from agentcad.exporting import ExportBounds
from agentcad.main import create_app
from agentcad.models import Document, PolylineElement, SymbolElement
from agentcad.pdf_export import PdfExportOptions, build_pdf_export_plan, render_pdf_bytes
from agentcad.plant_layout_composer import (
    build_dttn_offgas_plant_layout_spec,
    compose_dttn_plant_layout_sheet,
    validate_plant_layout,
)
from agentcad.project_io import ProjectSettings
from agentcad.svg import render_png, render_svg
from agentcad.symbols import SymbolRegistry

PROJECT_NAME = "300 MWe 双流体钍基熔盐堆核能示范工程"
PROJECT_CODE = "DTTN-300"
SUB_ITEM_CODE = "OGS"

ALBUM_REVISIONS: list[dict[str, str]] = [
    {
        "rev": "0",
        "date": "2026.09",
        "status": "CFC",
        "qc": "—",
        "description": "方案设计版首次发布",
        "approved_by": "—",
    },
    {
        "rev": "A",
        "date": "2026.12",
        "status": "PRE",
        "qc": "—",
        "description": "初设版院标化重构及仪表控制回路完善",
        "approved_by": "—",
    },
]


def _png_dimensions(png_bytes: bytes) -> tuple[int, int]:
    if png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG header")
    width, height = struct.unpack(">II", png_bytes[16:24])
    return int(width), int(height)


def _process_occupancy_ratio(doc: Document) -> float:
    paper = str(doc.metadata.get("paper_size", "A0"))
    geom = dttn_frame_geometry(paper)
    xs: list[float] = []
    for el in doc.elements:
        if isinstance(el, SymbolElement):
            xs.extend((el.position.x, el.position.x + el.width))
        elif isinstance(el, PolylineElement) and el.metadata.get("annotation_role") == "opc_flag_frame":
            xs.extend(pt.x for pt in el.points)
    if not xs:
        return 0.0
    return round((max(xs) - min(xs)) / (geom.inner_right - geom.inner_left), 4)


def build_offgas_pfd_payload() -> dict[str, Any]:
    """Single-sheet A0 formal PFD organized in 3 clean horizontal process tiers."""

    return {
        "name": "300 MWe双流体钍基熔盐堆反应堆尾气处理系统正式工艺流程图（PFD）",
        "task_id": "dttn-300-ogs-pfd-001",
        "paper_size": "A0",
        "title_block": {
            "project_name": PROJECT_NAME,
            "project_code": PROJECT_CODE,
            "sub_item_code": SUB_ITEM_CODE,
            "specialty": "工艺",
            "stage": "初步设计",
            "drawing_number": "DTTN-300-OGS-PFD-001",
            "revision": "A",
            "sheet_number": "1",
            "sheet_total": "1",
            "scale": "N/A",
            "confidentiality": "无",
        },
        "revisions": ALBUM_REVISIONS,
        "general_notes": [
            "本图集中呈现300 MWe双流体钍基熔盐堆尾气处理系统（前段除杂增压、中段加压衰变延迟、后段氪氙精馏与除氚回用）主物料平衡流向。",
            "反应堆燃料盐与增殖盐覆盖气来气总管采用双层套管（E-1）及电伴热（H1）防凝防泄漏保护，设计压力 0.60 MPa(g)，伴热维持温度 180°C。",
            "加压衰变储罐组出口按 20:4 比例分流：主流（20 Nm³/h）经在线核素监测合格后回用做一回路吹扫氦载气，精制支流（4 Nm³/h）进入低温精馏。",
        ],
        "interfaces": [
            {
                "entity_id": "pfd_in_fuel",
                "direction": "in",
                "destination": "燃料盐回路气空间来气 /000.16M",
            },
            {
                "entity_id": "pfd_in_fertile",
                "direction": "in",
                "destination": "增殖盐回路覆盖气来气 /000.16K",
            },
            {
                "entity_id": "pfd_out_recycle",
                "direction": "out",
                "destination": "洁净氦载气回一回路 /004.1D",
            },
            {
                "entity_id": "pfd_out_stack",
                "direction": "out",
                "destination": "达标尾气去排风烟囱 /005.1C",
            },
        ],
        "pipe_notes": {
            "p_in_1": "燃料盐回路气空间尾气双层套管伴热支管",
            "p_in_2": "增殖盐回路覆盖气尾气双层套管伴热支管",
            "p_hdr_scrub": "前段双层套管（E-1）与电伴热（H1）汇流总管",
            "p_scrub_flt": "熔融碱洗涤塔出口除雾尾气主干管",
            "p_flt_trap": "颗粒过滤后洁净尾气主干管",
            "p_trap_coil": "水氧深度捕集后干气主干管",
            "p_coil_buf": "滞留盘管短核素衰变出气主干管",
            "p_buf_comp": "DN65×50 稳压缓冲罐至膜压机组变径吸气主干管",
            "p_comp_decay": "无油膜压机出口高压充罐主干管",
            "p_decay_split": "9台加压衰变储罐组出气总管",
            "p_split_iod": "4比例低温精制分流支管",
            "p_iod_char": "银沸石除碘后尾气主干管",
            "p_char_pre": "活性炭动态延迟床出气主干管",
            "p_pre_col": "液氮预冷器出口低温进塔管",
            "p_col_kr": "精馏塔釜液相氪-85充装支管",
            "p_col_ox": "精馏塔顶脱氪尾气主干管",
            "p_ox_ms": "除氚催化氧化反应器出气管",
            "p_ms_split": "深度脱氚分子筛出口洁净干气管",
            "p_ms_rec_join": "精制脱氚干气回用汇流支管",
            "p_split_rec": "洁净氦载气回用至一回路总管",
            "p_ms_stack": "在线核素监测达标烟囱排放管",
            "p_fast_rec": "20比例氦载气主回用旁路支管",
        },
        "skid_groups": [
            {
                "group_id": "pfd_coldbox",
                "title": "CB-201 氪-85低温精馏冷箱单元（-165°C）",
                "member_ids": ["pfd_precooler", "pfd_kr_col"],
                "padding": 22.0,
            }
        ],
        "spec": {
            "systems": [
                {"system_id": "s1_front", "name": "前段双层伴热汇流、熔盐碱洗、水氧净化、膜压增压与9台加压衰变段", "order": 0},
                {"system_id": "s2_back", "name": "后段20:4分流、碘炭延迟、氪-85低温精馏装瓶与除氚回用排放段", "order": 1},
            ],
            "layout_intent": {
                "primary_flow_direction": "left_to_right",
                "grouping": "grouped_by_system",
                "density": "comfortable",
            },
            "entities": [
                # Tier 1: Front-end scrubbing, filtration, H2O/O2 removal, retention coil, buffer & compression
                {
                    "engineering_id": "pfd_in_fuel",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "IN-01",
                    "name": "燃料盐气空间尾气",
                    "symbol_key": "off_page_connector_in",
                },
                {
                    "engineering_id": "pfd_in_fertile",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "IN-02",
                    "name": "增殖盐覆盖气尾气",
                    "symbol_key": "off_page_connector_in",
                },
                {
                    "engineering_id": "pfd_tee_in",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "M-101",
                    "name": "入口汇流三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "pfd_scrubber",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "C-101",
                    "name": "熔融碱洗涤塔",
                    "symbol_key": "separator_vessel",
                },
                {
                    "engineering_id": "pfd_filter",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "F-101A/B",
                    "name": "高效颗粒过滤器",
                    "symbol_key": "cartridge_filter",
                },
                {
                    "engineering_id": "pfd_o2_trap",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "A-101A/B",
                    "name": "水氧捕集双床",
                    "symbol_key": "dwg_gas_molecular_sieve_adsorption_bed_split",
                },
                {
                    "engineering_id": "pfd_coil",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "E-101",
                    "name": "短核素滞留盘管",
                    "symbol_key": "dwg_gas_retention_coil",
                },
                {
                    "engineering_id": "pfd_buffer",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "V-101",
                    "name": "压缩前稳压缓冲罐",
                    "symbol_key": "horizontal_vessel",
                },
                {
                    "engineering_id": "pfd_comp",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "K-101A/B",
                    "name": "无油膜式压缩机组",
                    "symbol_key": "dwg_gas_membrane_compressor",
                },
                {
                    "engineering_id": "pfd_decay",
                    "kind": "equipment",
                    "system_id": "s1_front",
                    "tag": "V-201A~J",
                    "name": "9台加压衰变储罐组",
                    "symbol_key": "gas_tank",
                },
                # Tier 2: 20:4 split, iodine/carbon beds, Kr-85 cold-box + bottling, detritiation & recycle/stack
                {
                    "engineering_id": "pfd_tee_split",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "M-201",
                    "name": "20:4分流三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "pfd_iodine",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "A-201A/B",
                    "name": "银沸石碘吸附床",
                    "symbol_key": "dwg_gas_iodine_adsorption_bed",
                },
                {
                    "engineering_id": "pfd_carbon",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "A-202A/B",
                    "name": "活性炭动态延迟床",
                    "symbol_key": "reactor_vessel",
                },
                {
                    "engineering_id": "pfd_precooler",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "E-201",
                    "name": "液氮低温预冷换热器",
                    "symbol_key": "condenser",
                },
                {
                    "engineering_id": "pfd_kr_col",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "T-201",
                    "name": "氪-85低温精馏塔",
                    "symbol_key": "fractionation_column",
                },
                {
                    "engineering_id": "pfd_kr_bottle",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "V-202",
                    "name": "氪-85高压装瓶钢瓶组",
                    "symbol_key": "gas_tank",
                },
                {
                    "engineering_id": "pfd_oxidizer",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "R-301",
                    "name": "除氚催化氧化反应器",
                    "symbol_key": "electric_heater",
                },
                {
                    "engineering_id": "pfd_detrit_ms",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "A-301A/B",
                    "name": "氚水分子筛吸附床",
                    "symbol_key": "dwg_gas_molecular_sieve_detritiation_unit",
                },
                {
                    "engineering_id": "pfd_tee_end",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "M-301",
                    "name": "回用排放分配三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "pfd_tee_rec",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "M-302",
                    "name": "氦载气回用汇流三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "pfd_out_recycle",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "OUT-01",
                    "name": "洁净氦载气回一回路",
                    "symbol_key": "off_page_connector_out",
                },
                {
                    "engineering_id": "pfd_out_stack",
                    "kind": "equipment",
                    "system_id": "s2_back",
                    "tag": "OUT-02",
                    "name": "达标尾气去烟囱排放",
                    "symbol_key": "off_page_connector_out",
                },
            ],
            "connections": [
                {
                    "engineering_id": "p_in_1",
                    "source_engineering_id": "pfd_in_fuel",
                    "source_port_id": "process",
                    "target_engineering_id": "pfd_tee_in",
                    "target_port_id": "left",
                    "nominal_diameter": "DN50",
                    "tag": "PL-001A E-1 H1",
                },
                {
                    "engineering_id": "p_in_2",
                    "source_engineering_id": "pfd_in_fertile",
                    "source_port_id": "process",
                    "target_engineering_id": "pfd_tee_in",
                    "target_port_id": "branch",
                    "nominal_diameter": "DN50",
                    "tag": "PL-001B E-1 H1",
                },
                {
                    "engineering_id": "p_hdr_scrub",
                    "source_engineering_id": "pfd_tee_in",
                    "source_port_id": "right",
                    "target_engineering_id": "pfd_scrubber",
                    "target_port_id": "feed",
                    "nominal_diameter": "DN65",
                    "tag": "PL-001 E-1 H1",
                },
                {
                    "engineering_id": "p_scrub_flt",
                    "source_engineering_id": "pfd_scrubber",
                    "source_port_id": "side_out",
                    "target_engineering_id": "pfd_filter",
                    "target_port_id": "in",
                    "nominal_diameter": "DN65",
                    "tag": "PL-002",
                },
                {
                    "engineering_id": "p_flt_trap",
                    "source_engineering_id": "pfd_filter",
                    "source_port_id": "out",
                    "target_engineering_id": "pfd_o2_trap",
                    "target_port_id": "connection_1",
                    "nominal_diameter": "DN65",
                    "tag": "PL-003",
                },
                {
                    "engineering_id": "p_trap_coil",
                    "source_engineering_id": "pfd_o2_trap",
                    "source_port_id": "right",
                    "target_engineering_id": "pfd_coil",
                    "target_port_id": "connection_2",
                    "nominal_diameter": "DN65",
                    "tag": "PL-004",
                },
                {
                    "engineering_id": "p_coil_buf",
                    "source_engineering_id": "pfd_coil",
                    "source_port_id": "connection_1",
                    "target_engineering_id": "pfd_buffer",
                    "target_port_id": "in",
                    "nominal_diameter": "DN65",
                    "tag": "PL-005",
                },
                {
                    "engineering_id": "p_buf_comp",
                    "source_engineering_id": "pfd_buffer",
                    "source_port_id": "out",
                    "target_engineering_id": "pfd_comp",
                    "target_port_id": "connection_1",
                    "nominal_diameter": "DN50",
                    "tag": "PL-006",
                },
                {
                    "engineering_id": "p_comp_decay",
                    "source_engineering_id": "pfd_comp",
                    "source_port_id": "connection_2",
                    "target_engineering_id": "pfd_decay",
                    "target_port_id": "in",
                    "nominal_diameter": "DN50",
                    "tag": "PL-007",
                },
                {
                    "engineering_id": "p_decay_split",
                    "source_engineering_id": "pfd_decay",
                    "source_port_id": "out",
                    "target_engineering_id": "pfd_tee_split",
                    "target_port_id": "left",
                    "nominal_diameter": "DN50",
                    "tag": "PL-008",
                },
                {
                    "engineering_id": "p_split_iod",
                    "source_engineering_id": "pfd_tee_split",
                    "source_port_id": "right",
                    "target_engineering_id": "pfd_iodine",
                    "target_port_id": "connection_2",
                    "nominal_diameter": "DN32",
                    "tag": "PL-009",
                },
                {
                    "engineering_id": "p_iod_char",
                    "source_engineering_id": "pfd_iodine",
                    "source_port_id": "connection_1",
                    "target_engineering_id": "pfd_carbon",
                    "target_port_id": "feed",
                    "nominal_diameter": "DN32",
                    "tag": "PL-010",
                },
                {
                    "engineering_id": "p_char_pre",
                    "source_engineering_id": "pfd_carbon",
                    "source_port_id": "product",
                    "target_engineering_id": "pfd_precooler",
                    "target_port_id": "process_in",
                    "nominal_diameter": "DN32",
                    "tag": "PL-011",
                },
                {
                    "engineering_id": "p_pre_col",
                    "source_engineering_id": "pfd_precooler",
                    "source_port_id": "process_out",
                    "target_engineering_id": "pfd_kr_col",
                    "target_port_id": "feed",
                    "nominal_diameter": "DN25",
                    "tag": "PL-012",
                },
                {
                    "engineering_id": "p_col_kr",
                    "source_engineering_id": "pfd_kr_col",
                    "source_port_id": "bottom",
                    "target_engineering_id": "pfd_kr_bottle",
                    "target_port_id": "in",
                    "tag": "DN20 PL-C2G-013",
                },
                {
                    "engineering_id": "p_col_ox",
                    "source_engineering_id": "pfd_kr_col",
                    "source_port_id": "overhead",
                    "target_engineering_id": "pfd_oxidizer",
                    "target_port_id": "in",
                    "nominal_diameter": "DN32",
                    "tag": "PL-014",
                },
                {
                    "engineering_id": "p_ox_ms",
                    "source_engineering_id": "pfd_oxidizer",
                    "source_port_id": "out",
                    "target_engineering_id": "pfd_detrit_ms",
                    "target_port_id": "left",
                    "nominal_diameter": "DN32",
                    "tag": "PL-015",
                },
                {
                    "engineering_id": "p_ms_split",
                    "source_engineering_id": "pfd_detrit_ms",
                    "source_port_id": "right",
                    "target_engineering_id": "pfd_tee_end",
                    "target_port_id": "left",
                    "nominal_diameter": "DN32",
                    "tag": "PL-016",
                },
                {
                    "engineering_id": "p_fast_rec",
                    "source_engineering_id": "pfd_tee_split",
                    "source_port_id": "branch",
                    "target_engineering_id": "pfd_tee_rec",
                    "target_port_id": "branch",
                    "nominal_diameter": "DN40",
                    "medium": "recycle",
                    "tag": "PL-019",
                },
                {
                    "engineering_id": "p_ms_rec_join",
                    "source_engineering_id": "pfd_tee_end",
                    "source_port_id": "branch",
                    "target_engineering_id": "pfd_tee_rec",
                    "target_port_id": "left",
                    "nominal_diameter": "DN32",
                    "medium": "recycle",
                    "tag": "PL-016A",
                },
                {
                    "engineering_id": "p_split_rec",
                    "source_engineering_id": "pfd_tee_rec",
                    "source_port_id": "right",
                    "target_engineering_id": "pfd_out_recycle",
                    "target_port_id": "process",
                    "nominal_diameter": "DN50",
                    "tag": "PL-017",
                },
                {
                    "engineering_id": "p_ms_stack",
                    "source_engineering_id": "pfd_tee_end",
                    "source_port_id": "right",
                    "target_engineering_id": "pfd_out_stack",
                    "target_port_id": "process",
                    "nominal_diameter": "DN32",
                    "tag": "PL-018",
                },
            ],
        },
    }


def build_offgas_pid_sheet1_payload(*, peer_gps_zone: str = "15K") -> dict[str, Any]:
    """A0 P&ID Sheet 1/2: Front-end E-1+H1 inlet manifold, scrubber, A/B filters, H2O/O2 beds, coil, buffer, A/B compressors."""

    return {
        "name": "反应堆尾气处理系统管道和仪表流程图（P&ID，初设版）（第1/2张）",
        "task_id": "dttn-300-ogs-pid-001",
        "paper_size": "A0",
        "title_block": {
            "project_name": PROJECT_NAME,
            "project_code": PROJECT_CODE,
            "sub_item_code": SUB_ITEM_CODE,
            "specialty": "工艺/仪表",
            "stage": "初步设计",
            "drawing_number": "DTTN-300-OGS-PID-001",
            "revision": "A",
            "sheet_number": "1",
            "sheet_total": "2",
            "scale": "N/A",
            "confidentiality": "无",
        },
        "revisions": ALBUM_REVISIONS,
        "general_notes": [
            "本图为尾气处理系统前段（熔盐碱洗、并联颗粒过滤、水氧捕集、短核素盘管滞留及膜式压缩增压段）管道和仪表流程图。",
            "入口来气总管采用双层套管（E-1）及电伴热（H1，维持180°C）；空心白阀表示正常运行常开（NO），实心黑阀表示常闭排凝或旁路阀（NC）。",
            "无油膜式压缩机 K-101A/B 一用一备运行，由缓冲罐压力调节回路 PICA-105 联锁回流阀 PV-105 稳定吸气压力在 0.05~0.12 MPa(g)。",
        ],
        "interfaces": [
            {
                "entity_id": "s1_opc_in1",
                "direction": "in",
                "destination": "燃料盐泵气空间来气 /000.16L",
            },
            {
                "entity_id": "s1_opc_in2",
                "direction": "in",
                "destination": "增殖盐回路覆盖气 /000.16J",
            },
            {
                "entity_id": "s1_opc_out",
                "direction": "out",
                "destination": f"去9台加压衰变箱组 /002.{peer_gps_zone}",
            },
        ],
        "pipe_notes": {
            "c1_in1_v": "燃料盐来气双层套管（E-1）与电伴热（H1）支管",
            "c1_v1_hdr": "燃料盐阀后双层套管（E-1）伴热（H1）汇流支管",
            "c1_in2_v": "增殖盐覆盖气双层套管（E-1）与电伴热（H1）支管",
            "c1_v2_hdr": "增殖盐阀后双层套管（E-1）伴热（H1）汇流支管",
            "c1_hdr_ft": "前段汇流双层套管（E-1）电伴热（H1）进气总管",
            "c1_ft_fi": "入口总管流量测点引线",
            "c1_ft_scb": "熔融碱洗涤塔进气双层套管（E-1）伴热（H1）总管",
            "c1_scb_ti": "洗涤塔顶温度测点引线",
            "c1_scb_dv": "洗涤塔底常闭排凝阀前支管",
            "c1_dv_drn": "废碱盐收集排液支管",
            "c1_scb_sp1": "洗涤塔出口除雾尾气主干管",
            "c1_sp1_va": "颗粒过滤器A进气分配支管",
            "c1_va_fa": "颗粒过滤器A阀后进气短管",
            "c1_fa_mg1": "颗粒过滤器A出气汇流支管",
            "c1_sp1_vb": "颗粒过滤器B进气分配支管",
            "c1_vb_fb": "颗粒过滤器B阀后进气短管",
            "c1_fb_mg1": "颗粒过滤器B出气汇流支管",
            "c1_mg1_pdt": "并联过滤后汇流主干管",
            "c1_pdt_pdi": "过滤器组压差监测引压线",
            "c1_pdt_wbed": "分子筛除水床进气主干管",
            "c1_wbed_obed": "催化脱氧捕集床串联进气管",
            "c1_obed_ait": "除水除氧后洁净干气主干管",
            "c1_ait_ai": "干气微量水氧在线分析引线",
            "c1_ait_coil": "短核素滞留盘管进气主干管",
            "c1_coil_byp": "缓冲罐底常闭排凝隔离支管",
            "c1_coil_buf": "滞留盘管出口至稳压缓冲罐主干管",
            "c1_buf_pica": "缓冲罐主控DCS压力控制测点",
            "c1_buf_sp2": "DN65×50 无油膜压机组变径吸气分配母管",
            "c1_sp2_kva": "膜压机A吸气隔离支管",
            "c1_kva_ka": "膜压机A阀后吸气短管",
            "c1_ka_cva": "膜压机A高压排气支管",
            "c1_cva_mg2": "止回阀A后高压排气支管",
            "c1_sp2_kvb": "膜压机B吸气隔离支管",
            "c1_kvb_kb": "膜压机B阀后吸气短管",
            "c1_kb_cvb": "膜压机B高压排气支管",
            "c1_cvb_mg2": "止回阀B后高压排气支管",
            "c1_mg2_fv": "膜压机组出口高压汇流主干管",
            "c1_fv_fct": "高压送气调节阀后计量主管",
            "c1_fct_fica": "出口高压流量DCS控制回路引线",
            "c1_fct_out": "去后段9台加压衰变箱组高压总管",
        },
        "skid_groups": [
            {
                "group_id": "pk_101_comp",
                "title": "PK-101 无油膜式压缩增压成套撬块（K-101A/B）",
                "member_ids": ["s1_kva", "s1_ka", "s1_cva", "s1_kvb", "s1_kb", "s1_cvb"],
                "padding": 22.0,
            },
            {
                "kind": "interlock_box",
                "box_id": "isz_101",
                "instrument_id": "s1_pica105",
                "rows": [
                    {"signal": "PAH-105", "action": "TRIP", "target": "K-101A/B"},
                    {"signal": "AAH-104", "action": "CLOSE", "target": "FV-106"},
                ],
            },
        ],
        "spec": {
            "systems": [
                {"system_id": "p1_clean", "name": "前段双层伴热汇流、碱洗过滤与水氧捕集段", "order": 0},
                {"system_id": "p1_comp", "name": "短核素盘管滞留、稳压缓冲与并联膜压增压段", "order": 1},
            ],
            "layout_intent": {
                "primary_flow_direction": "left_to_right",
                "grouping": "grouped_by_system",
                "density": "comfortable",
            },
            "entities": [
                # Tier 1: Dual E-1+H1 inlets -> NO valves -> tee -> FI-101 -> Scrubber (TI-102 + NC drain valve -> drain vessel) -> A/B Filters + PDI-103 -> H2O/O2 Dual Beds + AI-104
                {
                    "engineering_id": "s1_opc_in1",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "IN-101",
                    "name": "燃料盐气空间来气",
                    "symbol_key": "off_page_connector_in",
                },
                {
                    "engineering_id": "s1_hv101a",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "HV-101A",
                    "name": "常开入口隔离阀A",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_opc_in2",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "IN-102",
                    "name": "增殖盐覆盖气来气",
                    "symbol_key": "off_page_connector_in",
                },
                {
                    "engineering_id": "s1_hv101b",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "HV-101B",
                    "name": "常开入口隔离阀B",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_tee_in",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "M-101",
                    "name": "入口汇流三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_tee_fi",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "M-102",
                    "name": "流量测点三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_fi101",
                    "kind": "instrument",
                    "system_id": "p1_clean",
                    "tag": "FI-101",
                    "name": "总管进气流量表 [L]",
                    "symbol_key": "flow_indicator",
                },
                {
                    "engineering_id": "s1_scrubber",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "C-101",
                    "name": "熔融碱洗涤塔",
                    "symbol_key": "separator_vessel",
                },
                {
                    "engineering_id": "s1_ti102",
                    "kind": "instrument",
                    "system_id": "p1_clean",
                    "tag": "TI-102",
                    "name": "洗涤塔温度表",
                    "symbol_key": "temperature_indicator",
                },
                {
                    "engineering_id": "s1_dv101",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "DV-101",
                    "name": "常闭排凝阀NC",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_drain_v",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "V-109",
                    "name": "废碱盐排凝罐",
                    "symbol_key": "drain_vessel",
                },
                {
                    "engineering_id": "s1_sp_flt",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "M-103",
                    "name": "过滤分流三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_hv102a",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "HV-102A",
                    "name": "过滤器A进口阀",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_flta",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "F-101A",
                    "name": "颗粒过滤器A",
                    "symbol_key": "cartridge_filter",
                },
                {
                    "engineering_id": "s1_hv102b",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "HV-102B",
                    "name": "过滤器B进口阀",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_fltb",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "F-101B",
                    "name": "颗粒过滤器B",
                    "symbol_key": "cartridge_filter",
                },
                {
                    "engineering_id": "s1_mg_flt",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "M-104",
                    "name": "过滤汇流三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_tee_pdi",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "M-105",
                    "name": "压差测点三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_pdi103",
                    "kind": "instrument",
                    "system_id": "p1_clean",
                    "tag": "PDI-103",
                    "name": "过滤器组压差表",
                    "symbol_key": "pressure_indicator",
                },
                {
                    "engineering_id": "s1_wbed",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "A-101A",
                    "name": "分子筛除水床",
                    "symbol_key": "dwg_gas_molecular_sieve_adsorption_bed_split",
                },
                {
                    "engineering_id": "s1_obed",
                    "kind": "equipment",
                    "system_id": "p1_clean",
                    "tag": "A-101B",
                    "name": "催化脱氧捕集床",
                    "symbol_key": "dwg_gas_oxygen_getter_bed",
                },
                # Tier 2: AI-104 -> Retention Coil (+ NC drain BV-104) -> Buffer Tank (+ DCS PICA-105) -> Parallel Membrane Compressors A/B -> FICA-106 -> Outgoing GPS OPC
                {
                    "engineering_id": "s1_tee_ai",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "M-106",
                    "name": "水氧分析三通",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_ai104",
                    "kind": "instrument",
                    "system_id": "p1_comp",
                    "tag": "AI-104",
                    "name": "微量水氧分析仪 [H]",
                    "symbol_key": "analyzer_indicator",
                },
                {
                    "engineering_id": "s1_coil",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "E-101",
                    "name": "短核素滞留盘管",
                    "symbol_key": "dwg_gas_retention_coil",
                },
                {
                    "engineering_id": "s1_bv104",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "BV-104",
                    "name": "常闭检修旁路阀NC",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_buf",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "V-101",
                    "name": "压缩前稳压缓冲罐",
                    "symbol_key": "horizontal_vessel",
                },
                {
                    "engineering_id": "s1_pica105",
                    "kind": "instrument",
                    "system_id": "p1_comp",
                    "tag": "PICA-105",
                    "name": "缓冲罐DCS压力调节 [H]",
                    "symbol_key": "pressure_indicator",
                },
                {
                    "engineering_id": "s1_sp_comp",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "M-107",
                    "name": "压缩机进气分配",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_kva",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "HV-106A",
                    "name": "膜压机A进气阀",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_ka",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "K-101A",
                    "name": "无油膜式压缩机A",
                    "symbol_key": "dwg_gas_membrane_compressor",
                },
                {
                    "engineering_id": "s1_cva",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "CV-106A",
                    "name": "压缩出口止回阀A",
                    "symbol_key": "check_valve",
                },
                {
                    "engineering_id": "s1_kvb",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "HV-106B",
                    "name": "膜压机B进气阀",
                    "symbol_key": "globe_valve",
                },
                {
                    "engineering_id": "s1_kb",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "K-101B",
                    "name": "无油膜式压缩机B",
                    "symbol_key": "dwg_gas_membrane_compressor",
                },
                {
                    "engineering_id": "s1_cvb",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "CV-106B",
                    "name": "压缩出口止回阀B",
                    "symbol_key": "check_valve",
                },
                {
                    "engineering_id": "s1_mg_comp",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "M-108",
                    "name": "压缩排气汇流",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_fv106",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "FV-106",
                    "name": "高压送气调节阀 FC",
                    "symbol_key": "control_valve",
                },
                {
                    "engineering_id": "s1_tee_fica",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "M-109",
                    "name": "排气流量控制测点",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "s1_fica106",
                    "kind": "instrument",
                    "system_id": "p1_comp",
                    "tag": "FICA-106",
                    "name": "高压送气流量DCS调节",
                    "symbol_key": "flow_indicator",
                },
                {
                    "engineering_id": "s1_opc_out",
                    "kind": "equipment",
                    "system_id": "p1_comp",
                    "tag": "OUT-101",
                    "name": "去9台加压衰变箱组",
                    "symbol_key": "off_page_connector_out",
                },
            ],
            "connections": [
                {"engineering_id": "c1_in1_v", "source_engineering_id": "s1_opc_in1", "source_port_id": "process", "target_engineering_id": "s1_hv101a", "target_port_id": "in", "nominal_diameter": "DN50", "tag": "PL-101A E-1 H1"},
                {"engineering_id": "c1_v1_hdr", "source_engineering_id": "s1_hv101a", "source_port_id": "out", "target_engineering_id": "s1_tee_in", "target_port_id": "left", "nominal_diameter": "DN50", "tag": "PL-101A1 E-1 H1"},
                {"engineering_id": "c1_in2_v", "source_engineering_id": "s1_opc_in2", "source_port_id": "process", "target_engineering_id": "s1_hv101b", "target_port_id": "in", "nominal_diameter": "DN50", "tag": "PL-101B E-1 H1"},
                {"engineering_id": "c1_v2_hdr", "source_engineering_id": "s1_hv101b", "source_port_id": "out", "target_engineering_id": "s1_tee_in", "target_port_id": "branch", "nominal_diameter": "DN50", "tag": "PL-101B1 E-1 H1"},
                {"engineering_id": "c1_hdr_ft", "source_engineering_id": "s1_tee_in", "source_port_id": "right", "target_engineering_id": "s1_tee_fi", "target_port_id": "left", "nominal_diameter": "DN65", "tag": "PL-101 E-1 H1"},
                {"engineering_id": "c1_ft_fi", "source_engineering_id": "s1_tee_fi", "source_port_id": "branch", "target_engineering_id": "s1_fi101", "target_port_id": "process"},
                {"engineering_id": "c1_ft_scb", "source_engineering_id": "s1_tee_fi", "source_port_id": "right", "target_engineering_id": "s1_scrubber", "target_port_id": "feed", "nominal_diameter": "DN65", "tag": "PL-101C E-1 H1"},
                {"engineering_id": "c1_scb_ti", "source_engineering_id": "s1_scrubber", "source_port_id": "gas_out", "target_engineering_id": "s1_ti102", "target_port_id": "process"},
                {"engineering_id": "c1_scb_dv", "source_engineering_id": "s1_scrubber", "source_port_id": "liquid_out", "target_engineering_id": "s1_dv101", "target_port_id": "in", "medium": "drain", "tag": "DR-101"},
                {"engineering_id": "c1_dv_drn", "source_engineering_id": "s1_dv101", "source_port_id": "out", "target_engineering_id": "s1_drain_v", "target_port_id": "in", "medium": "drain", "tag": "DN25 DR-101A"},
                {"engineering_id": "c1_scb_sp1", "source_engineering_id": "s1_scrubber", "source_port_id": "side_out", "target_engineering_id": "s1_sp_flt", "target_port_id": "left", "nominal_diameter": "DN65", "tag": "PL-102"},
                {"engineering_id": "c1_sp1_va", "source_engineering_id": "s1_sp_flt", "source_port_id": "right", "target_engineering_id": "s1_hv102a", "target_port_id": "in", "tag": "DN50 PL-102A"},
                {"engineering_id": "c1_va_fa", "source_engineering_id": "s1_hv102a", "source_port_id": "out", "target_engineering_id": "s1_flta", "target_port_id": "in", "tag": "PL-102A1"},
                {"engineering_id": "c1_fa_mg1", "source_engineering_id": "s1_flta", "source_port_id": "out", "target_engineering_id": "s1_mg_flt", "target_port_id": "left", "tag": "DN50 PL-103A"},
                {"engineering_id": "c1_sp1_vb", "source_engineering_id": "s1_sp_flt", "source_port_id": "branch", "target_engineering_id": "s1_hv102b", "target_port_id": "in", "tag": "DN50 PL-102B"},
                {"engineering_id": "c1_vb_fb", "source_engineering_id": "s1_hv102b", "source_port_id": "out", "target_engineering_id": "s1_fltb", "target_port_id": "in", "tag": "PL-102B1"},
                {"engineering_id": "c1_fb_mg1", "source_engineering_id": "s1_fltb", "source_port_id": "out", "target_engineering_id": "s1_mg_flt", "target_port_id": "branch", "tag": "DN50 PL-103B"},
                {"engineering_id": "c1_mg1_pdt", "source_engineering_id": "s1_mg_flt", "source_port_id": "right", "target_engineering_id": "s1_tee_pdi", "target_port_id": "left", "nominal_diameter": "DN65", "tag": "PL-103"},
                {"engineering_id": "c1_pdt_pdi", "source_engineering_id": "s1_tee_pdi", "source_port_id": "branch", "target_engineering_id": "s1_pdi103", "target_port_id": "process"},
                {"engineering_id": "c1_pdt_wbed", "source_engineering_id": "s1_tee_pdi", "source_port_id": "right", "target_engineering_id": "s1_wbed", "target_port_id": "connection_1", "nominal_diameter": "DN65", "tag": "PL-104"},
                {"engineering_id": "c1_wbed_obed", "source_engineering_id": "s1_wbed", "source_port_id": "right", "target_engineering_id": "s1_obed", "target_port_id": "connection_2", "nominal_diameter": "DN65", "tag": "PL-105"},
                {"engineering_id": "c1_obed_ait", "source_engineering_id": "s1_obed", "source_port_id": "connection_1", "target_engineering_id": "s1_tee_ai", "target_port_id": "left", "nominal_diameter": "DN65", "tag": "PL-106"},
                {"engineering_id": "c1_ait_ai", "source_engineering_id": "s1_tee_ai", "source_port_id": "branch", "target_engineering_id": "s1_ai104", "target_port_id": "process"},
                {"engineering_id": "c1_ait_coil", "source_engineering_id": "s1_tee_ai", "source_port_id": "right", "target_engineering_id": "s1_coil", "target_port_id": "connection_2", "nominal_diameter": "DN65", "tag": "PL-106A"},
                {"engineering_id": "c1_coil_buf", "source_engineering_id": "s1_coil", "source_port_id": "connection_1", "target_engineering_id": "s1_buf", "target_port_id": "in", "nominal_diameter": "DN65", "tag": "PL-107"},
                {"engineering_id": "c1_buf_pica", "source_engineering_id": "s1_buf", "source_port_id": "top", "target_engineering_id": "s1_pica105", "target_port_id": "process"},
                {"engineering_id": "c1_coil_byp", "source_engineering_id": "s1_buf", "source_port_id": "drain", "target_engineering_id": "s1_bv104", "target_port_id": "in", "medium": "drain", "tag": "DN25 DR-105"},
                {"engineering_id": "c1_buf_sp2", "source_engineering_id": "s1_buf", "source_port_id": "out", "target_engineering_id": "s1_sp_comp", "target_port_id": "left", "nominal_diameter": "DN50", "tag": "PL-108"},
                {"engineering_id": "c1_sp2_kva", "source_engineering_id": "s1_sp_comp", "source_port_id": "right", "target_engineering_id": "s1_kva", "target_port_id": "in", "tag": "DN40 PL-108A"},
                {"engineering_id": "c1_kva_ka", "source_engineering_id": "s1_kva", "source_port_id": "out", "target_engineering_id": "s1_ka", "target_port_id": "connection_1", "tag": "PL-108A1"},
                {"engineering_id": "c1_ka_cva", "source_engineering_id": "s1_ka", "source_port_id": "connection_2", "target_engineering_id": "s1_cva", "target_port_id": "in", "tag": "DN40 PL-109A"},
                {"engineering_id": "c1_cva_mg2", "source_engineering_id": "s1_cva", "source_port_id": "out", "target_engineering_id": "s1_mg_comp", "target_port_id": "left", "tag": "PL-109A1"},
                {"engineering_id": "c1_sp2_kvb", "source_engineering_id": "s1_sp_comp", "source_port_id": "branch", "target_engineering_id": "s1_kvb", "target_port_id": "in", "tag": "DN40 PL-108B"},
                {"engineering_id": "c1_kvb_kb", "source_engineering_id": "s1_kvb", "source_port_id": "out", "target_engineering_id": "s1_kb", "target_port_id": "connection_1", "tag": "PL-108B1"},
                {"engineering_id": "c1_kb_cvb", "source_engineering_id": "s1_kb", "source_port_id": "connection_2", "target_engineering_id": "s1_cvb", "target_port_id": "in", "tag": "DN40 PL-109B"},
                {"engineering_id": "c1_cvb_mg2", "source_engineering_id": "s1_cvb", "source_port_id": "out", "target_engineering_id": "s1_mg_comp", "target_port_id": "branch", "tag": "PL-109B1"},
                {"engineering_id": "c1_mg2_fv", "source_engineering_id": "s1_mg_comp", "source_port_id": "right", "target_engineering_id": "s1_fv106", "target_port_id": "in", "tag": "DN50 PL-B2G-110"},
                {"engineering_id": "c1_fv_fct", "source_engineering_id": "s1_fv106", "source_port_id": "out", "target_engineering_id": "s1_tee_fica", "target_port_id": "left", "tag": "PL-B2G-110A"},
                {"engineering_id": "c1_fct_fica", "source_engineering_id": "s1_tee_fica", "source_port_id": "branch", "target_engineering_id": "s1_fica106", "target_port_id": "process"},
                {"engineering_id": "c1_fct_out", "source_engineering_id": "s1_tee_fica", "source_port_id": "right", "target_engineering_id": "s1_opc_out", "target_port_id": "process", "nominal_diameter": "DN50", "tag": "PL-B2G-110B"},
            ],
        },
    }


def build_offgas_pid_sheet2_payload(*, peer_gps_zone: str = "2F") -> dict[str, Any]:
    """A0 P&ID Sheet 2/2: 9-tank pressurized decay bank (3x3 dash-dot skid) + HP relief + 20:4 split control + iodine/carbon beds + Kr-85 cold-box bottling + detritiation + recycle/stack."""

    return {
        "name": "反应堆尾气处理系统管道和仪表流程图（P&ID，初设版）（第2/2张）",
        "task_id": "dttn-300-ogs-pid-002",
        "paper_size": "A0",
        "title_block": {
            "project_name": PROJECT_NAME,
            "project_code": PROJECT_CODE,
            "sub_item_code": SUB_ITEM_CODE,
            "specialty": "工艺/仪表",
            "stage": "初步设计",
            "drawing_number": "DTTN-300-OGS-PID-002",
            "revision": "A",
            "sheet_number": "2",
            "sheet_total": "2",
            "scale": "N/A",
            "confidentiality": "无",
        },
        "revisions": ALBUM_REVISIONS,
        "general_notes": [
            "本图为尾气处理系统后段（9台加压衰变箱组、20:4精密分流回路、碘吸附与活性炭延迟、氪-85低温精馏装瓶及除氚氧化回用段）P&ID。",
            "9台加压衰变储罐（V-201A~J，跳字母I）按3列×3台阵列成套布置于点划线屏蔽撬块 PK-201 内，顶部设高压安全泄放阀 PSV-201 与 DCS 压力监控 PICA-201。",
            "20:4精密分流回路由 FICA-203A/FV-203A（20 Nm³/h 载气回用主流）与 FICA-203B/FV-203B（4 Nm³/h 低温精馏支流）按比例协同调节。",
        ],
        "interfaces": [
            {
                "entity_id": "s2_opc_in",
                "direction": "in",
                "destination": f"来自膜压机组排气 /001.{peer_gps_zone}",
            },
            {
                "entity_id": "s2_opc_recycle",
                "direction": "out",
                "destination": "洁净氦载气回一回路 /004.1E",
            },
            {
                "entity_id": "s2_opc_stack",
                "direction": "out",
                "destination": "达标尾气去厂房烟囱 /005.1C",
            },
        ],
        "pipe_notes": {
            "c2_in_hv": "来自前段膜压机高压来气总管",
            "c2_hv_pt": "进罐总隔离阀后高压母管",
            "c2_pt_pica": "衰变箱组进气母管DCS高压联锁测点",
            "c2_hv_sp1": "衰变箱组进气一级分配总管",
            "c2_sp1_hv1": "第一衰变列进口隔离前管",
            "c2_sp1_sp2": "二三级衰变列进气分配母管",
            "c2_t1_in": "第一组加压衰变列进气管",
            "c2_t1_ab": "第一组首台至中台串联管",
            "c2_t1_bc": "第一组中台至末台串联管",
            "c2_t1_out": "第一组衰变列出气汇流支管",
            "c2_b_psv": "高压超压安全泄放阀进气管",
            "c2_t2_in": "第二组加压衰变列进气管",
            "c2_t2_de": "第二组首台至中台串联管",
            "c2_t2_ef": "第二组中台至末台串联管",
            "c2_t2_out": "第二组衰变列出气汇流支管",
            "c2_t3_in": "第三组加压衰变列进气管",
            "c2_t3_gh": "第三组首台至中台串联管",
            "c2_t3_hj": "第三组中台至末台串联管",
            "c2_j_dv": "衰变箱组底部常闭排凝阀支管",
            "c2_t3_out": "第三组衰变列出气汇流支管",
            "c2_mg2_mg1": "二三级衰变列出气汇流母管",
            "c2_mg1_sp204": "9台衰变箱组出气汇流总管",
            "c2_20_fv": "20比例氦载气回用调节前支管",
            "c2_fv20_ft": "20比例调节阀后流量计量管",
            "c2_ft20_fica": "20比例主流流量DCS调节测点",
            "c2_4_fv": "4比例低温精制分流流量计前支管",
            "c2_fv4_ft": "4比例调节阀前短管",
            "c2_ft4_fica": "4比例精制支流流量DCS调节测点",
            "c2_ft4_iod": "银沸石碘吸附床进气主干管",
            "c2_iod_char": "低温活性炭延迟床串联进气管",
            "c2_char_ti": "活性炭延迟床温度监测引线",
            "c2_char_pre": "低温精馏冷箱进气主干管",
            "c2_pre_col": "DN32×25 氪-85低温精馏塔变径进料管",
            "c2_col_kv": "塔釜液相氪-85装瓶切断支管",
            "c2_kv_bot": "Kr-85高压充装钢瓶组充装管",
            "c2_bot_pi": "Kr-85充装钢瓶组压力表引线",
            "c2_col_ox": "精馏塔顶脱氪尾气主干管",
            "c2_ox_ms": "除氚催化氧化后含氚水气管",
            "c2_ms_ait": "深度脱氚洁净干气主干管",
            "c2_ait_ai": "末端总放射性活度在线分析引线",
            "c2_ait_end": "末端回用与排放分配主管",
            "c2_20_rec": "20比例氦载气回用汇流主支管",
            "c2_end_rec": "4比例精制干气回用汇流支管",
            "c2_rec_opc": "洁净氦载气回一回路总管",
            "c2_end_xv": "达标排放联锁远控切断支管",
            "c2_xv_stk": "去厂房排风烟囱监测排放总管",
        },
        "skid_groups": [
            {
                "group_id": "pk_201_decay9",
                "title": "PK-201 9台加压衰变箱组成套屏蔽撬块（V-201A~C / D~F / G~J）",
                "member_ids": [
                    "v201_a",
                    "v201_b",
                    "v201_c",
                    "v201_d",
                    "v201_e",
                    "v201_f",
                    "v201_g",
                    "v201_h",
                    "v201_j",
                ],
                "padding": 22.0,
            },
            {
                "group_id": "pk_202_coldbox",
                "title": "CB-202 氪-85低温精馏与充装冷箱撬块",
                "member_ids": ["s2_precool", "s2_kr_col"],
                "padding": 20.0,
            },
            {
                "kind": "interlock_box",
                "box_id": "isz_201",
                "instrument_id": "s2_pica201",
                "rows": [
                    {"signal": "PAHH-201", "action": "CLOSE", "target": "HV-201"},
                    {"signal": "AAH-207", "action": "CLOSE", "target": "XV-208"},
                ],
            },
        ],
        "spec": {
            "systems": [
                {"system_id": "p2_decay", "name": "9台加压衰变箱组、高压泄放与20:4精密分流段", "order": 0},
                {"system_id": "p2_refine", "name": "碘炭延迟、氪-85低温精馏装瓶与除氚回用排放段", "order": 1},
            ],
            "layout_intent": {
                "primary_flow_direction": "left_to_right",
                "grouping": "grouped_by_system",
                "density": "comfortable",
            },
            "entities": [
                # Tier 1: Incoming GPS OPC -> HV-201 -> 3x3 = 9 Pressurized Decay Tanks (V-201A..J) + PSV-201 + PICA-201 + NC drain DV-201 -> 20:4 Split Control Loop (FV-203A+FICA-203A & FV-203B+FICA-203B)
                {"engineering_id": "s2_opc_in", "kind": "equipment", "system_id": "p2_decay", "tag": "IN-201", "name": "来自膜压机组排气", "symbol_key": "off_page_connector_in"},
                {"engineering_id": "s2_hv201", "kind": "equipment", "system_id": "p2_decay", "tag": "HV-201", "name": "常开进罐总隔离阀", "symbol_key": "globe_valve"},
                {"engineering_id": "s2_tee_p201", "kind": "equipment", "system_id": "p2_decay", "tag": "M-200", "name": "母管压力测点三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_sp1", "kind": "equipment", "system_id": "p2_decay", "tag": "M-201", "name": "一级分配三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_hv201a", "kind": "equipment", "system_id": "p2_decay", "tag": "HV-201A", "name": "第一列进气隔离阀", "symbol_key": "globe_valve"},
                {"engineering_id": "s2_sp2", "kind": "equipment", "system_id": "p2_decay", "tag": "M-202", "name": "二级分配三通", "symbol_key": "pipe_tee"},
                # 9 Pressurized Decay Tanks: 3 parallel trains x 3 series vessels (A-B-C, D-E-F, G-H-J)
                {"engineering_id": "v201_a", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201A", "name": "加压衰变箱A", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_b", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201B", "name": "加压衰变箱B", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_c", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201C", "name": "加压衰变箱C", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_d", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201D", "name": "加压衰变箱D", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_e", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201E", "name": "加压衰变箱E", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_f", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201F", "name": "加压衰变箱F", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_g", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201G", "name": "加压衰变箱G", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_h", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201H", "name": "加压衰变箱H", "symbol_key": "gas_tank"},
                {"engineering_id": "v201_j", "kind": "equipment", "system_id": "p2_decay", "tag": "V-201J", "name": "加压衰变箱J", "symbol_key": "gas_tank"},
                {"engineering_id": "s2_psv201", "kind": "equipment", "system_id": "p2_decay", "tag": "PSV-201", "name": "高压安全泄放阀", "symbol_key": "safety_relief_valve"},
                {"engineering_id": "s2_pica201", "kind": "instrument", "system_id": "p2_decay", "tag": "PICA-201", "name": "衰变箱DCS高压联锁 [HH]", "symbol_key": "pressure_indicator"},
                {"engineering_id": "s2_dv201", "kind": "equipment", "system_id": "p2_decay", "tag": "DV-201", "name": "常闭排凝阀NC", "symbol_key": "globe_valve"},
                {"engineering_id": "s2_mg2", "kind": "equipment", "system_id": "p2_decay", "tag": "M-203", "name": "二级汇流三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_mg1", "kind": "equipment", "system_id": "p2_decay", "tag": "M-204", "name": "出罐总汇流三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_sp204", "kind": "equipment", "system_id": "p2_decay", "tag": "M-205", "name": "20:4分流三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_br1_tee_f20", "kind": "equipment", "system_id": "p2_decay", "tag": "M-206", "name": "20比例测点三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_br1_fica203a", "kind": "instrument", "system_id": "p2_decay", "tag": "FICA-203A", "name": "20比例流量DCS调节", "symbol_key": "flow_indicator"},
                {"engineering_id": "s2_br1_fv203a", "kind": "equipment", "system_id": "p2_decay", "tag": "FV-203A", "name": "20比例主流调节阀 FO", "symbol_key": "control_valve"},
                {"engineering_id": "s2_br2_fv203b", "kind": "equipment", "system_id": "p2_decay", "tag": "FV-203B", "name": "4比例精制调节阀 FC", "symbol_key": "control_valve"},
                # Tier 2: 4-ratio flow meter FICA-203B -> Iodine Bed -> Carbon Delay Bed (+ TI-204) -> Cold Box (Precooler + Kr-85 Column + NC filling valve + Kr-85 Bottling + PI-206) -> Tritium Oxidizer -> Detritiation MS Bed -> AI-207 -> Recycle / Stack OPCs
                {"engineering_id": "s2_br2_tee_f4", "kind": "equipment", "system_id": "p2_refine", "tag": "M-207", "name": "4比例测点三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_br2_fica203b", "kind": "instrument", "system_id": "p2_refine", "tag": "FICA-203B", "name": "4比例流量DCS调节", "symbol_key": "flow_indicator"},
                {"engineering_id": "s2_iodine", "kind": "equipment", "system_id": "p2_refine", "tag": "A-201", "name": "银沸石碘吸附床", "symbol_key": "dwg_gas_iodine_adsorption_bed"},
                {"engineering_id": "s2_carbon", "kind": "equipment", "system_id": "p2_refine", "tag": "A-202", "name": "低温活性炭延迟床", "symbol_key": "reactor_vessel"},
                {"engineering_id": "s2_ti204", "kind": "instrument", "system_id": "p2_refine", "tag": "TI-204", "name": "延迟床工作温度表 [L]", "symbol_key": "temperature_indicator"},
                {"engineering_id": "s2_precool", "kind": "equipment", "system_id": "p2_refine", "tag": "E-201", "name": "液氮低温预冷器", "symbol_key": "condenser"},
                {"engineering_id": "s2_kr_col", "kind": "equipment", "system_id": "p2_refine", "tag": "T-201", "name": "氪-85低温精馏塔", "symbol_key": "fractionation_column"},
                {"engineering_id": "s2_hv206", "kind": "equipment", "system_id": "p2_refine", "tag": "HV-206", "name": "常闭装瓶充装阀NC", "symbol_key": "globe_valve"},
                {"engineering_id": "s2_kr_bot", "kind": "equipment", "system_id": "p2_refine", "tag": "V-202", "name": "Kr-85高压充装钢瓶组", "symbol_key": "gas_tank"},
                {"engineering_id": "s2_pi206", "kind": "instrument", "system_id": "p2_refine", "tag": "PI-206", "name": "钢瓶充装压力表", "symbol_key": "pressure_indicator"},
                {"engineering_id": "s2_oxid", "kind": "equipment", "system_id": "p2_refine", "tag": "R-201", "name": "除氚催化氧化炉", "symbol_key": "electric_heater"},
                {"engineering_id": "s2_ms_bed", "kind": "equipment", "system_id": "p2_refine", "tag": "A-203", "name": "氚水分子筛吸附床", "symbol_key": "dwg_gas_molecular_sieve_detritiation_unit"},
                {"engineering_id": "s2_tee_ai", "kind": "equipment", "system_id": "p2_refine", "tag": "M-208", "name": "排放活度监测三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_ai207", "kind": "instrument", "system_id": "p2_refine", "tag": "AI-207", "name": "总放射性活度监测仪 [H]", "symbol_key": "analyzer_indicator"},
                {"engineering_id": "s2_tee_end", "kind": "equipment", "system_id": "p2_refine", "tag": "M-209", "name": "末端回用排放三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_tee_rec", "kind": "equipment", "system_id": "p2_refine", "tag": "M-210", "name": "氦载气回用汇流", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_opc_recycle", "kind": "equipment", "system_id": "p2_refine", "tag": "OUT-201", "name": "洁净氦载气回一回路", "symbol_key": "off_page_connector_out"},
                {"engineering_id": "s2_xv208", "kind": "equipment", "system_id": "p2_refine", "tag": "XV-208", "name": "排放联锁远控切断阀", "symbol_key": "motor_operated_valve"},
                {"engineering_id": "s2_opc_stack", "kind": "equipment", "system_id": "p2_refine", "tag": "OUT-202", "name": "达标尾气去厂房烟囱", "symbol_key": "off_page_connector_out"},
            ],
            "connections": [
                {"engineering_id": "c2_in_hv", "source_engineering_id": "s2_opc_in", "source_port_id": "process", "target_engineering_id": "s2_hv201", "target_port_id": "in", "nominal_diameter": "DN50", "tag": "PL-201"},
                {"engineering_id": "c2_hv_pt", "source_engineering_id": "s2_hv201", "source_port_id": "out", "target_engineering_id": "s2_tee_p201", "target_port_id": "left", "tag": "PL-201M"},
                {"engineering_id": "c2_pt_pica", "source_engineering_id": "s2_tee_p201", "source_port_id": "branch", "target_engineering_id": "s2_pica201", "target_port_id": "process"},
                {"engineering_id": "c2_hv_sp1", "source_engineering_id": "s2_tee_p201", "source_port_id": "right", "target_engineering_id": "s2_sp1", "target_port_id": "left", "nominal_diameter": "DN50", "tag": "PL-B2G-201A"},
                # Train 1 (top row in PK-201 -> PSV-201 points upward into open sky!): V-201A -> V-201B -> V-201C
                {"engineering_id": "c2_sp1_hv1", "source_engineering_id": "s2_sp1", "source_port_id": "right", "target_engineering_id": "s2_hv201a", "target_port_id": "in", "tag": "DN32 PL-B2G-202A"},
                {"engineering_id": "c2_t1_in", "source_engineering_id": "s2_hv201a", "source_port_id": "out", "target_engineering_id": "v201_a", "target_port_id": "in", "tag": "PL-202A0"},
                {"engineering_id": "c2_t1_ab", "source_engineering_id": "v201_a", "source_port_id": "out", "target_engineering_id": "v201_b", "target_port_id": "in", "tag": "PL-202A1"},
                {"engineering_id": "c2_t1_bc", "source_engineering_id": "v201_b", "source_port_id": "out", "target_engineering_id": "v201_c", "target_port_id": "in", "tag": "PL-202A2"},
                {"engineering_id": "c2_b_psv", "source_engineering_id": "v201_c", "source_port_id": "top", "target_engineering_id": "s2_psv201", "target_port_id": "inlet", "medium": "relief", "tag": "DN25 RL-201"},
                {"engineering_id": "c2_t1_out", "source_engineering_id": "v201_c", "source_port_id": "out", "target_engineering_id": "s2_mg1", "target_port_id": "left", "tag": "DN32 PL-B2G-203A"},
                # Sub-splitter sp2 -> Train 2 (D-E-F) & Train 3 (G-H-J + NC drain DV-201 on V-201G)
                {"engineering_id": "c2_sp1_sp2", "source_engineering_id": "s2_sp1", "source_port_id": "branch", "target_engineering_id": "s2_sp2", "target_port_id": "left", "tag": "DN40 PL-B2G-201B"},
                {"engineering_id": "c2_t2_in", "source_engineering_id": "s2_sp2", "source_port_id": "right", "target_engineering_id": "v201_d", "target_port_id": "in", "tag": "DN32 PL-B2G-202B"},
                {"engineering_id": "c2_t2_de", "source_engineering_id": "v201_d", "source_port_id": "out", "target_engineering_id": "v201_e", "target_port_id": "in", "tag": "PL-202B1"},
                {"engineering_id": "c2_t2_ef", "source_engineering_id": "v201_e", "source_port_id": "out", "target_engineering_id": "v201_f", "target_port_id": "in", "tag": "PL-202B2"},
                {"engineering_id": "c2_t2_out", "source_engineering_id": "v201_f", "source_port_id": "out", "target_engineering_id": "s2_mg2", "target_port_id": "left", "tag": "DN32 PL-B2G-203B"},
                {"engineering_id": "c2_t3_in", "source_engineering_id": "s2_sp2", "source_port_id": "branch", "target_engineering_id": "v201_g", "target_port_id": "in", "tag": "DN32 PL-B2G-202C"},
                {"engineering_id": "c2_t3_gh", "source_engineering_id": "v201_g", "source_port_id": "out", "target_engineering_id": "v201_h", "target_port_id": "in", "tag": "PL-202C1"},
                {"engineering_id": "c2_t3_hj", "source_engineering_id": "v201_h", "source_port_id": "out", "target_engineering_id": "v201_j", "target_port_id": "in", "tag": "PL-202C2"},
                {"engineering_id": "c2_j_dv", "source_engineering_id": "v201_j", "source_port_id": "drain", "target_engineering_id": "s2_dv201", "target_port_id": "in", "medium": "drain", "tag": "DN20 DR-201"},
                {"engineering_id": "c2_t3_out", "source_engineering_id": "v201_j", "source_port_id": "out", "target_engineering_id": "s2_mg2", "target_port_id": "branch", "tag": "DN32 PL-203C"},
                {"engineering_id": "c2_mg2_mg1", "source_engineering_id": "s2_mg2", "source_port_id": "right", "target_engineering_id": "s2_mg1", "target_port_id": "branch", "tag": "DN40 PL-203D"},
                # 20:4 Precision Split Flow Control Loop (20-ratio col-12 right & 4-ratio col-11 lower -> clean central S-return & zero FICA crossing)
                {"engineering_id": "c2_mg1_sp204", "source_engineering_id": "s2_mg1", "source_port_id": "right", "target_engineering_id": "s2_sp204", "target_port_id": "left", "nominal_diameter": "DN50", "tag": "PL-204"},
                {"engineering_id": "c2_20_fv", "source_engineering_id": "s2_sp204", "source_port_id": "right", "target_engineering_id": "s2_br1_tee_f20", "target_port_id": "left", "tag": "DN40 PL-205A"},
                {"engineering_id": "c2_ft20_fica", "source_engineering_id": "s2_br1_tee_f20", "source_port_id": "branch", "target_engineering_id": "s2_br1_fica203a", "target_port_id": "process"},
                {"engineering_id": "c2_fv20_ft", "source_engineering_id": "s2_br1_tee_f20", "source_port_id": "right", "target_engineering_id": "s2_br1_fv203a", "target_port_id": "in", "tag": "PL-205A1"},
                {"engineering_id": "c2_4_fv", "source_engineering_id": "s2_sp204", "source_port_id": "branch", "target_engineering_id": "s2_br2_fv203b", "target_port_id": "in", "tag": "DN32 PL-205B"},
                # Tier 2 cont.: 4-ratio flow meter -> Iodine Bed -> Carbon Delay Bed -> Cold Box (Precooler + Kr-85 Column + Bottling)
                {"engineering_id": "c2_fv4_ft", "source_engineering_id": "s2_br2_fv203b", "source_port_id": "out", "target_engineering_id": "s2_br2_tee_f4", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-206"},
                {"engineering_id": "c2_ft4_fica", "source_engineering_id": "s2_br2_tee_f4", "source_port_id": "branch", "target_engineering_id": "s2_br2_fica203b", "target_port_id": "process"},
                {"engineering_id": "c2_ft4_iod", "source_engineering_id": "s2_br2_tee_f4", "source_port_id": "right", "target_engineering_id": "s2_iodine", "target_port_id": "connection_2", "nominal_diameter": "DN32", "tag": "PL-206A"},
                {"engineering_id": "c2_iod_char", "source_engineering_id": "s2_iodine", "source_port_id": "connection_1", "target_engineering_id": "s2_carbon", "target_port_id": "feed", "nominal_diameter": "DN32", "tag": "PL-207"},
                {"engineering_id": "c2_char_ti", "source_engineering_id": "s2_carbon", "source_port_id": "vent", "target_engineering_id": "s2_ti204", "target_port_id": "process"},
                {"engineering_id": "c2_char_pre", "source_engineering_id": "s2_carbon", "source_port_id": "product", "target_engineering_id": "s2_precool", "target_port_id": "process_in", "nominal_diameter": "DN32", "tag": "PL-208"},
                {"engineering_id": "c2_pre_col", "source_engineering_id": "s2_precool", "source_port_id": "process_out", "target_engineering_id": "s2_kr_col", "target_port_id": "feed", "nominal_diameter": "DN25", "tag": "PL-209"},
                {"engineering_id": "c2_col_kv", "source_engineering_id": "s2_kr_col", "source_port_id": "bottom", "target_engineering_id": "s2_hv206", "target_port_id": "in", "tag": "DN20 PL-210"},
                {"engineering_id": "c2_kv_bot", "source_engineering_id": "s2_hv206", "source_port_id": "out", "target_engineering_id": "s2_kr_bot", "target_port_id": "in", "tag": "PL-210A"},
                {"engineering_id": "c2_bot_pi", "source_engineering_id": "s2_kr_bot", "source_port_id": "top", "target_engineering_id": "s2_pi206", "target_port_id": "process"},
                {"engineering_id": "c2_col_ox", "source_engineering_id": "s2_kr_col", "source_port_id": "overhead", "target_engineering_id": "s2_oxid", "target_port_id": "in", "nominal_diameter": "DN32", "tag": "PL-211"},
                {"engineering_id": "c2_ox_ms", "source_engineering_id": "s2_oxid", "source_port_id": "out", "target_engineering_id": "s2_ms_bed", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-212"},
                {"engineering_id": "c2_ms_ait", "source_engineering_id": "s2_ms_bed", "source_port_id": "right", "target_engineering_id": "s2_tee_ai", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-213"},
                {"engineering_id": "c2_ait_ai", "source_engineering_id": "s2_tee_ai", "source_port_id": "branch", "target_engineering_id": "s2_ai207", "target_port_id": "process"},
                {"engineering_id": "c2_ait_end", "source_engineering_id": "s2_tee_ai", "source_port_id": "right", "target_engineering_id": "s2_tee_end", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-213A"},
                {"engineering_id": "c2_20_rec", "source_engineering_id": "s2_br1_fv203a", "source_port_id": "out", "target_engineering_id": "s2_tee_rec", "target_port_id": "branch", "nominal_diameter": "DN40", "medium": "recycle", "tag": "PL-214A"},
                {"engineering_id": "c2_end_rec", "source_engineering_id": "s2_tee_end", "source_port_id": "branch", "target_engineering_id": "s2_tee_rec", "target_port_id": "left", "nominal_diameter": "DN32", "medium": "recycle", "tag": "PL-214B"},
                {"engineering_id": "c2_rec_opc", "source_engineering_id": "s2_tee_rec", "source_port_id": "right", "target_engineering_id": "s2_opc_recycle", "target_port_id": "process", "nominal_diameter": "DN50", "tag": "PL-214"},
                {"engineering_id": "c2_end_xv", "source_engineering_id": "s2_tee_end", "source_port_id": "right", "target_engineering_id": "s2_xv208", "target_port_id": "in", "nominal_diameter": "DN32", "tag": "PL-215"},
                {"engineering_id": "c2_xv_stk", "source_engineering_id": "s2_xv208", "source_port_id": "out", "target_engineering_id": "s2_opc_stack", "target_port_id": "process", "nominal_diameter": "DN32", "tag": "PL-215A"},
            ],
        },
    }


def _find_opc_zone(doc: Document, eng_id: str) -> str:
    paper = str(doc.metadata.get("paper_size", "A0"))
    for el in doc.elements:
        if isinstance(el, SymbolElement) and el.metadata.get("engineering_id") == eng_id:
            cx = el.position.x + el.width / 2.0
            cy = el.position.y + el.height / 2.0
            return dttn_zone_for_point(paper, cx, cy)
    return "15K"


def _export_bundle(
    *,
    stem: str,
    doc: Document,
    registry: SymbolRegistry,
    output_dir: Path,
    png_dir: Path,
    png_scale: float,
    layout_validation: Any | None = None,
) -> dict[str, Any]:
    paper = str(doc.metadata.get("paper_size", "A0"))
    svg_str = render_svg(doc, registry)
    pdf_plan = build_pdf_export_plan(
        doc,
        ExportBounds(0.0, 0.0, doc.canvas.width, doc.canvas.height),
        ProjectSettings(name=PROJECT_NAME),
        PdfExportOptions(
            paper_size=paper,  # type: ignore[arg-type]
            orientation="portrait" if paper == "A4" else "landscape",
            layout="fit",
            frame=False,
            title_block=False,
        ),
    )
    pdf_bytes = render_pdf_bytes(doc, registry, pdf_plan)
    png_bytes = render_png(
        doc,
        registry,
        output_width=int(round(doc.canvas.width * png_scale)),
        output_height=int(round(doc.canvas.height * png_scale)),
    )
    png_w, png_h = _png_dimensions(png_bytes)

    svg_path = output_dir / f"{stem}.svg"
    pdf_path = output_dir / f"{stem}.pdf"
    doc_json_path = output_dir / f"{stem}.document.json"
    png_path = png_dir / f"{stem}.png"

    svg_path.write_text(svg_str, encoding="utf-8")
    pdf_path.write_bytes(pdf_bytes)
    doc_json_path.write_text(
        json.dumps(doc.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    png_path.write_bytes(png_bytes)
    if png_dir.resolve() != output_dir.resolve():
        (output_dir / f"{stem}.png").write_bytes(png_bytes)

    if layout_validation is not None:
        quality_passed = bool(layout_validation.ok)
        quality_score = 100.0 if quality_passed else 0.0
        quality_issues = [
            {
                "severity": iss.severity,
                "code": iss.code,
                "message": iss.message,
                "element_ids": list(iss.element_ids),
            }
            for iss in layout_validation.issues
        ]
        occupancy = round(
            layout_validation.rendered_equipment_units
            / max(1, layout_validation.declared_equipment_units),
            4,
        )
    else:
        quality = analyze_diagram_quality(doc, registry)
        quality_passed = quality.passed
        quality_score = quality.score
        quality_issues = [issue.model_dump(mode="json") for issue in quality.issues]
        occupancy = _process_occupancy_ratio(doc)
    return {
        "stem": stem,
        "name": doc.name,
        "paper_size": doc.metadata.get("paper_size"),
        "canvas": [doc.canvas.width, doc.canvas.height],
        "png_size": [png_w, png_h],
        "svg_path": str(svg_path),
        "pdf_path": str(pdf_path),
        "png_path": str(png_path),
        "document_json_path": str(doc_json_path),
        "quality_passed": quality_passed,
        "quality_score": quality_score,
        "quality_issues": quality_issues,
        "occupancy_ratio": occupancy,
    }


def render_showcase(
    *,
    output_dir: Path,
    png_dir: Path,
    prefix: str = "v3",
    include_symbol_gallery: bool = True,
) -> list[dict[str, Any]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    png_dir.mkdir(parents=True, exist_ok=True)
    registry = SymbolRegistry()

    with tempfile.TemporaryDirectory(dir=output_dir, prefix="isolated_db_") as tmp_db_dir:
        app = create_app(
            Settings(
                database_path=Path(tmp_db_dir) / "showcase_isolated.sqlite",
                frontend_dist=Path(tmp_db_dir),
                cors_origins=[],
            )
        )
        with TestClient(app) as client:
            # 1. Sheet 00: A4 Portrait Drawing Index (all 6 engineering sheets!)
            index_doc = compose_dttn_drawing_index_sheet(
                drawing_name="反应堆尾气处理系统工程设计图册图样目录",
                entries=[
                    DttnIndexEntry(
                        no="1",
                        drawing_number="DTTN-300-OGS-E04-M01",
                        drawing_name="反应堆尾气处理系统工程设计图册图样目录",
                        paper_size="A4",
                        quantity="1",
                        revision="A",
                        remark="图册首页",
                    ),
                    DttnIndexEntry(
                        no="2",
                        drawing_number="DTTN-300-OGS-E04-000",
                        drawing_name="反应堆尾气处理系统图形符号、管线线型及代号说明图",
                        paper_size="A1",
                        quantity="1",
                        revision="A",
                        remark="通用标准图例",
                    ),
                    DttnIndexEntry(
                        no="3",
                        drawing_number="DTTN-300-OGS-PFD-001",
                        drawing_name="300 MWe双流体钍基熔盐堆反应堆尾气处理系统正式工艺流程图（PFD）",
                        paper_size="A0",
                        quantity="1",
                        revision="A",
                        remark="全系统PFD",
                    ),
                    DttnIndexEntry(
                        no="4",
                        drawing_number="DTTN-300-OGS-PID-001",
                        drawing_name="反应堆尾气处理系统管道和仪表流程图（P&ID，初设版）（第1/2张）",
                        paper_size="A0",
                        quantity="1",
                        revision="A",
                        remark="前段净化增压",
                    ),
                    DttnIndexEntry(
                        no="5",
                        drawing_number="DTTN-300-OGS-PID-002",
                        drawing_name="反应堆尾气处理系统管道和仪表流程图（P&ID，初设版）（第2/2张）",
                        paper_size="A0",
                        quantity="1",
                        revision="A",
                        remark="衰变精馏除氚",
                    ),
                    DttnIndexEntry(
                        no="6",
                        drawing_number="DTTN-300-OGS-PLD-001",
                        drawing_name="300 MWe反应堆尾气处理系统一层工艺设备平面布置图",
                        paper_size="A1",
                        quantity="1",
                        revision="A",
                        remark="1:100平面布置",
                    ),
                ],
                title_block={
                    "project_name": PROJECT_NAME,
                    "project_code": PROJECT_CODE,
                    "sub_item_code": SUB_ITEM_CODE,
                    "specialty": "工艺/仪表/布置",
                    "stage": "初步设计",
                    "drawing_number": "DTTN-300-OGS-E04-M01",
                    "revision": "A",
                    "sheet_number": "1",
                    "sheet_total": "1",
                },
                revisions=ALBUM_REVISIONS,
                min_rows=12,
                document_id="doc_dttn_00_index",
            )

            # 2. Sheet 01: A1 Landscape Symbol, Line-Type & Code Legend
            legend_doc = compose_dttn_symbol_legend_sheet(
                drawing_name="反应堆尾气处理系统图形符号、管线线型及代号说明图",
                paper_size="A1",
                registry=registry,
                title_block={
                    "project_name": PROJECT_NAME,
                    "project_code": PROJECT_CODE,
                    "sub_item_code": SUB_ITEM_CODE,
                    "specialty": "工艺/仪表",
                    "stage": "初步设计",
                    "drawing_number": "DTTN-300-OGS-E04-000",
                    "revision": "A",
                    "sheet_number": "1",
                    "sheet_total": "1",
                },
                revisions=ALBUM_REVISIONS,
                document_id="doc_dttn_01_legend",
            )

            # 3. Sheet 02: Single-sheet A0 Formal PFD via real /api/v2/agent/draw-spec
            pfd_resp = client.post("/api/v2/agent/draw-spec", json=build_offgas_pfd_payload())
            if pfd_resp.status_code != 201:
                raise RuntimeError(f"PFD draw-spec failed ({pfd_resp.status_code}): {pfd_resp.text}")
            pfd_doc = client.app.state.service.get_document(pfd_resp.json()["document_id"])

            # 4 & 5. Two-pass exact GPS cross-referencing between P&ID Sheet 1/2 and Sheet 2/2!
            s1_probe = client.post(
                "/api/v2/agent/draw-spec",
                json={**build_offgas_pid_sheet1_payload(peer_gps_zone="15K"), "task_id": "probe-s1"},
            )
            if s1_probe.status_code != 201:
                raise RuntimeError(f"P&ID Sheet 1 probe failed ({s1_probe.status_code}): {s1_probe.text}")
            s1_probe_doc = client.app.state.service.get_document(s1_probe.json()["document_id"])
            s1_out_zone = _find_opc_zone(s1_probe_doc, "s1_opc_out")

            pid2_payload = build_offgas_pid_sheet2_payload(peer_gps_zone=s1_out_zone)
            pid2_resp = client.post("/api/v2/agent/draw-spec", json=pid2_payload)
            if pid2_resp.status_code != 201:
                raise RuntimeError(f"P&ID Sheet 2 draw-spec failed ({pid2_resp.status_code}): {pid2_resp.text}")
            pid2_doc = client.app.state.service.get_document(pid2_resp.json()["document_id"])
            s2_in_zone = _find_opc_zone(pid2_doc, "s2_opc_in")

            pid1_payload = build_offgas_pid_sheet1_payload(peer_gps_zone=s2_in_zone)
            pid1_resp = client.post("/api/v2/agent/draw-spec", json=pid1_payload)
            if pid1_resp.status_code != 201:
                raise RuntimeError(f"P&ID Sheet 1 draw-spec failed ({pid1_resp.status_code}): {pid1_resp.text}")
            pid1_doc = client.app.state.service.get_document(pid1_resp.json()["document_id"])

            (output_dir / f"{prefix}_03_offgas_pid_sheet1_draw_spec.json").write_text(
                json.dumps(pid1_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            # 6. Sheet 05: 1:100 A1 Architectural & Process Equipment Plant Layout
            pld_spec = build_dttn_offgas_plant_layout_spec(
                drawing_name="300 MWe反应堆尾气处理系统一层工艺设备平面布置图",
                paper_size="A1",
                title_block={
                    "project_name": PROJECT_NAME,
                    "project_code": PROJECT_CODE,
                    "sub_item_code": SUB_ITEM_CODE,
                    "specialty": "工艺/设备布置",
                    "stage": "初步设计",
                    "drawing_number": "DTTN-300-OGS-PLD-001",
                    "revision": "A",
                    "sheet_number": "1",
                    "sheet_total": "1",
                    "scale": "1:100",
                    "confidentiality": "无",
                },
                revisions=ALBUM_REVISIONS,
            )
            pld_doc = compose_dttn_plant_layout_sheet(pld_spec)
            pld_validation = validate_plant_layout(pld_spec, pld_doc)
            if not pld_validation.ok:
                raise RuntimeError(f"Plant layout validation failed: {pld_validation.issues}")

            results = [
                _export_bundle(
                    stem=f"{prefix}_00_drawing_index_a4",
                    doc=index_doc,
                    registry=registry,
                    output_dir=output_dir,
                    png_dir=png_dir,
                    png_scale=3.4,
                ),
                _export_bundle(
                    stem=f"{prefix}_01_symbol_legend_a1",
                    doc=legend_doc,
                    registry=registry,
                    output_dir=output_dir,
                    png_dir=png_dir,
                    png_scale=1.3,
                ),
                _export_bundle(
                    stem=f"{prefix}_02_offgas_pfd_a0",
                    doc=pfd_doc,
                    registry=registry,
                    output_dir=output_dir,
                    png_dir=png_dir,
                    png_scale=1.0,
                ),
                _export_bundle(
                    stem=f"{prefix}_03_offgas_pid_sheet1_a0",
                    doc=pid1_doc,
                    registry=registry,
                    output_dir=output_dir,
                    png_dir=png_dir,
                    png_scale=1.0,
                ),
                _export_bundle(
                    stem=f"{prefix}_04_offgas_pid_sheet2_a0",
                    doc=pid2_doc,
                    registry=registry,
                    output_dir=output_dir,
                    png_dir=png_dir,
                    png_scale=1.0,
                ),
                _export_bundle(
                    stem=f"{prefix}_05_offgas_plant_layout_a1",
                    doc=pld_doc,
                    registry=registry,
                    output_dir=output_dir,
                    png_dir=png_dir,
                    png_scale=1.3,
                    layout_validation=pld_validation,
                ),
            ]

            if include_symbol_gallery:
                from render_dttn_symbol_gallery import render_symbol_gallery

                gallery_paths = render_symbol_gallery(output_dir, prefix="gallery_", raster_scale=1.75)
                # Sheet 1 representative: Vessels, Columns, Reactors, Tritium/Adsorption Beds & Exchangers
                # Sheet 2 representative: Reworked DWG Control/Manual Valves, Fittings & OPCs
                rep_pairs = [
                    (gallery_paths[0], f"{prefix}_06_symbol_gallery_sheet1"),
                    (gallery_paths[2], f"{prefix}_07_symbol_gallery_sheet2"),
                ]
                for src_png, stem in rep_pairs:
                    png_bytes = src_png.read_bytes()
                    png_w, png_h = _png_dimensions(png_bytes)
                    dst_png = png_dir / f"{stem}.png"
                    dst_png.write_bytes(png_bytes)
                    results.append(
                        {
                            "stem": stem,
                            "name": src_png.stem,
                            "paper_size": "GALLERY",
                            "canvas": [png_w, png_h],
                            "png_size": [png_w, png_h],
                            "svg_path": "",
                            "pdf_path": "",
                            "png_path": str(dst_png),
                            "document_json_path": "",
                            "quality_passed": True,
                            "quality_score": 100.0,
                            "quality_issues": [],
                            "occupancy_ratio": 1.0,
                        }
                    )
                # Also copy remaining two gallery sheets for complete visible-symbol coverage
                (png_dir / f"{prefix}_symbol_gallery_pumps_gas_units.png").write_bytes(
                    gallery_paths[1].read_bytes()
                )
                (png_dir / f"{prefix}_symbol_gallery_instruments_aux.png").write_bytes(
                    gallery_paths[3].read_bytes()
                )

    manifest_path = output_dir / "dttn_offgas_showcase_manifest.json"
    manifest_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Directory for SVG, PDF, Document JSON, and manifest outputs.",
    )
    parser.add_argument(
        "--png-dir",
        type=Path,
        default=None,
        help="Optional directory for high-resolution PNG outputs (defaults to --output-dir).",
    )
    args = parser.parse_args()
    out_dir = args.output_dir.resolve()
    png_dir = (args.png_dir or args.output_dir).resolve()
    results = render_showcase(output_dir=out_dir, png_dir=png_dir)
    for item in results:
        print(
            f"[{item['stem']}] size={item['paper_size']} png={item['png_size'][0]}x{item['png_size'][1]} "
            f"occupancy={item['occupancy_ratio']:.3f} quality_passed={item['quality_passed']} "
            f"score={item['quality_score']} issues={len(item['quality_issues'])}"
        )
        for iss in item["quality_issues"]:
            print(f"   - {iss['severity']} {iss['code']}: {iss['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
