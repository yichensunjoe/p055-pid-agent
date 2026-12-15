"""Performance (<120ms target / <250ms hard gate), SHA-256 determinism, and boundary stability tests."""

from __future__ import annotations

import hashlib
import statistics
import time
from typing import Any

from agentcad.agent_drawing import AgentDrawingRequest, check_drawing_intent
from agentcad.api_semantic_agent import _finalize_spec_layout
from agentcad.auto_layout_semantic import place_semantic_layout, plan_semantic_layout
from agentcad.diagram_quality import analyze_diagram_quality
from agentcad.engineering_sheet_composer import (
    build_agent_drawing_sheet,
    dttn_frame_geometry,
)
from agentcad.exporting import ExportBounds
from agentcad.layout_bands import apply_layout_bands
from agentcad.m7_diagram_adapter import adapt
from agentcad.m7_diagram_spec import load_diagram_spec
from agentcad.m7_layout_materialization import materialize_canonical_layout
from agentcad.models import ConnectorElement, Document, Point, Style, TextElement
from agentcad.pdf_export import PdfExportOptions, build_pdf_export_plan, render_pdf_bytes
from agentcad.project_io import ProjectSettings
from agentcad.svg import prepare_svg_for_cairo, render_svg
from agentcad.symbols import SymbolRegistry


def _build_complex_a0_pid_payload() -> dict[str, Any]:
    """Build a ~460-element multi-tier A0 P&ID payload with 9-tank skid, control loops, and micro-primitives."""

    payload: dict[str, Any] = {
        "name": "300MWe双流体钍基熔盐堆尾气处理系统管道和仪表流程图（性能与确定性基准图）",
        "task_id": "dttn-perf-determinism-a0",
        "paper_size": "A0",
        "title_block": {
            "project_name": "300 MWe 双流体钍基熔盐堆核能示范工程",
            "project_code": "DTTN-300",
            "sub_item_code": "OGS",
            "specialty": "工艺/仪表",
            "stage": "初步设计",
            "drawing_number": "DTTN-300-OGS-PID-902",
            "revision": "A",
            "sheet_number": "2",
            "sheet_total": "2",
            "scale": "N/A",
            "confidentiality": "无",
        },
        "revisions": [
            {
                "rev": "0",
                "date": "2026.09",
                "status": "CFC",
                "qc": "—",
                "description": "方案设计首次发布",
                "approved_by": "—",
            },
            {
                "rev": "A",
                "date": "2026.12",
                "status": "PRE",
                "qc": "—",
                "description": "初设版院标化重构及联锁控制完善",
                "approved_by": "—",
            },
        ],
        "general_notes": [
            "本图用于验证 ~400+ 图元复杂 A0 P&ID 图幅合成、质量门全检与 SVG 导出的毫秒级吞吐与 SHA-256 字节级确定性。",
            "9台加压衰变箱组（V-201A~J，跳字母I）成套布置于屏蔽撬块 PK-201 内，设高压安全泄放阀 PSV-201 与联锁表。",
        ],
        "interfaces": [
            {"entity_id": "s2_opc_in", "direction": "in", "destination": "来自膜压机组排气 /001.2F"},
            {"entity_id": "s2_opc_recycle", "direction": "out", "destination": "洁净氦载气回一回路 /004.1E"},
            {"entity_id": "s2_opc_stack", "direction": "out", "destination": "达标尾气去厂房烟囱 /005.1C"},
        ],
        "pipe_notes": {
            "c2_in_hv": "高压来气总管",
            "c2_char_pre": "DN65×50 低温精馏冷箱进气变径管",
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
                {"system_id": "p2_decay", "name": "9台加压衰变箱组与20:4精密分流段", "order": 0},
                {"system_id": "p2_refine", "name": "碘炭延迟、氪-85低温精馏与除氚回用段", "order": 1},
            ],
            "layout_intent": {
                "primary_flow_direction": "left_to_right",
                "grouping": "grouped_by_system",
                "density": "comfortable",
            },
            "entities": [
                {"engineering_id": "s2_opc_in", "kind": "equipment", "system_id": "p2_decay", "tag": "IN-201", "name": "来自膜压机组排气", "symbol_key": "off_page_connector_in"},
                {"engineering_id": "s2_hv201", "kind": "equipment", "system_id": "p2_decay", "tag": "HV-201", "name": "常开进罐总隔离阀", "symbol_key": "globe_valve"},
                {"engineering_id": "s2_tee_p201", "kind": "equipment", "system_id": "p2_decay", "tag": "M-200", "name": "母管压力测点三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_sp1", "kind": "equipment", "system_id": "p2_decay", "tag": "M-201", "name": "一级分配三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_hv201a", "kind": "equipment", "system_id": "p2_decay", "tag": "HV-201A", "name": "第一列进气隔离阀", "symbol_key": "globe_valve"},
                {"engineering_id": "s2_sp2", "kind": "equipment", "system_id": "p2_decay", "tag": "M-202", "name": "二级分配三通", "symbol_key": "pipe_tee"},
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
                {"engineering_id": "s2_br2_tee_f4", "kind": "equipment", "system_id": "p2_refine", "tag": "M-207", "name": "4比例测点三通", "symbol_key": "pipe_tee"},
                {"engineering_id": "s2_br2_fica203b", "kind": "instrument", "system_id": "p2_refine", "tag": "FICA-203B", "name": "4比例流量DCS调节", "symbol_key": "flow_indicator"},
                {"engineering_id": "s2_iodine", "kind": "equipment", "system_id": "p2_refine", "tag": "A-201", "name": "银沸石碘吸附床", "symbol_key": "dwg_gas_iodine_adsorption_bed"},
                {"engineering_id": "s2_carbon", "kind": "equipment", "system_id": "p2_refine", "tag": "A-202", "name": "低温活性炭延迟床", "symbol_key": "reactor_vessel"},
                {"engineering_id": "s2_ti204", "kind": "instrument", "system_id": "p2_refine", "tag": "TI-204", "name": "延迟床工作温度表", "symbol_key": "temperature_indicator"},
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
                {"engineering_id": "c2_sp1_hv1", "source_engineering_id": "s2_sp1", "source_port_id": "right", "target_engineering_id": "s2_hv201a", "target_port_id": "in", "tag": "DN32 PL-B2G-202A"},
                {"engineering_id": "c2_t1_in", "source_engineering_id": "s2_hv201a", "source_port_id": "out", "target_engineering_id": "v201_a", "target_port_id": "in", "tag": "PL-202A0"},
                {"engineering_id": "c2_t1_ab", "source_engineering_id": "v201_a", "source_port_id": "out", "target_engineering_id": "v201_b", "target_port_id": "in", "tag": "PL-202A1"},
                {"engineering_id": "c2_t1_bc", "source_engineering_id": "v201_b", "source_port_id": "out", "target_engineering_id": "v201_c", "target_port_id": "in", "tag": "PL-202A2"},
                {"engineering_id": "c2_b_psv", "source_engineering_id": "v201_c", "source_port_id": "top", "target_engineering_id": "s2_psv201", "target_port_id": "inlet", "medium": "relief", "tag": "DN25 RL-201"},
                {"engineering_id": "c2_t1_out", "source_engineering_id": "v201_c", "source_port_id": "out", "target_engineering_id": "s2_mg1", "target_port_id": "left", "tag": "DN32 PL-B2G-203A"},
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
                {"engineering_id": "c2_mg1_sp204", "source_engineering_id": "s2_mg1", "source_port_id": "right", "target_engineering_id": "s2_sp204", "target_port_id": "left", "nominal_diameter": "DN50", "tag": "PL-204"},
                {"engineering_id": "c2_20_fv", "source_engineering_id": "s2_sp204", "source_port_id": "right", "target_engineering_id": "s2_br1_tee_f20", "target_port_id": "left", "tag": "DN40 PL-205A"},
                {"engineering_id": "c2_ft20_fica", "source_engineering_id": "s2_br1_tee_f20", "source_port_id": "branch", "target_engineering_id": "s2_br1_fica203a", "target_port_id": "process"},
                {"engineering_id": "c2_fv20_ft", "source_engineering_id": "s2_br1_tee_f20", "source_port_id": "right", "target_engineering_id": "s2_br1_fv203a", "target_port_id": "in", "tag": "PL-205A1"},
                {"engineering_id": "c2_4_fv", "source_engineering_id": "s2_sp204", "source_port_id": "branch", "target_engineering_id": "s2_br2_fv203b", "target_port_id": "in", "tag": "DN32 PL-205B"},
                {"engineering_id": "c2_fv4_ft", "source_engineering_id": "s2_br2_fv203b", "source_port_id": "out", "target_engineering_id": "s2_br2_tee_f4", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-206"},
                {"engineering_id": "c2_ft4_fica", "source_engineering_id": "s2_br2_tee_f4", "source_port_id": "branch", "target_engineering_id": "s2_br2_fica203b", "target_port_id": "process"},
                {"engineering_id": "c2_ft4_iod", "source_engineering_id": "s2_br2_tee_f4", "source_port_id": "right", "target_engineering_id": "s2_iodine", "target_port_id": "connection_2", "nominal_diameter": "DN32", "tag": "PL-206A"},
                {"engineering_id": "c2_iod_char", "source_engineering_id": "s2_iodine", "source_port_id": "connection_1", "target_engineering_id": "s2_carbon", "target_port_id": "feed", "nominal_diameter": "DN32", "tag": "PL-207"},
                {"engineering_id": "c2_char_ti", "source_engineering_id": "s2_carbon", "source_port_id": "vent", "target_engineering_id": "s2_ti204", "target_port_id": "process"},
                {"engineering_id": "c2_char_pre", "source_engineering_id": "s2_carbon", "source_port_id": "product", "target_engineering_id": "s2_precool", "target_port_id": "process_in", "nominal_diameter": "DN32", "tag": "DN65×50 PL-208"},
                {"engineering_id": "c2_pre_col", "source_engineering_id": "s2_precool", "source_port_id": "process_out", "target_engineering_id": "s2_kr_col", "target_port_id": "feed", "nominal_diameter": "DN25", "tag": "PL-209"},
                {"engineering_id": "c2_col_kv", "source_engineering_id": "s2_kr_col", "source_port_id": "bottom", "target_engineering_id": "s2_hv206", "target_port_id": "in", "tag": "DN20 PL-210"},
                {"engineering_id": "c2_kv_bot", "source_engineering_id": "s2_hv206", "source_port_id": "out", "target_engineering_id": "s2_kr_bot", "target_port_id": "in", "tag": "PL-210A"},
                {"engineering_id": "c2_bot_pi", "source_engineering_id": "s2_kr_bot", "source_port_id": "top", "target_engineering_id": "s2_pi206", "target_port_id": "process"},
                {"engineering_id": "c2_col_ox", "source_engineering_id": "s2_kr_col", "source_port_id": "overhead", "target_engineering_id": "s2_oxid", "target_port_id": "in", "nominal_diameter": "DN32", "tag": "PL-211"},
                {"engineering_id": "c2_ox_ms", "source_engineering_id": "s2_oxid", "source_port_id": "out", "target_engineering_id": "s2_ms_bed", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-212"},
                {"engineering_id": "c2_ms_ait", "source_engineering_id": "s2_ms_bed", "source_port_id": "right", "target_engineering_id": "s2_tee_ai", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-213"},
                {"engineering_id": "c2_ait_ai", "source_engineering_id": "s2_tee_ai", "source_port_id": "branch", "target_engineering_id": "s2_ai207", "target_port_id": "process"},
                {"engineering_id": "c2_ait_end", "source_engineering_id": "s2_tee_ai", "source_port_id": "right", "target_engineering_id": "s2_tee_end", "target_port_id": "left", "nominal_diameter": "DN32", "tag": "PL-213A"},
                {"engineering_id": "c2_20_rec", "source_engineering_id": "s2_br1_fv203a", "source_port_id": "out", "target_engineering_id": "s2_tee_rec", "target_port_id": "left", "nominal_diameter": "DN40", "tag": "PL-214A"},
                {"engineering_id": "c2_end_rec", "source_engineering_id": "s2_tee_end", "source_port_id": "right", "target_engineering_id": "s2_tee_rec", "target_port_id": "branch", "tag": "DN32 PL-214B"},
                {"engineering_id": "c2_rec_opc", "source_engineering_id": "s2_tee_rec", "source_port_id": "right", "target_engineering_id": "s2_opc_recycle", "target_port_id": "process", "nominal_diameter": "DN50", "tag": "PL-214"},
                {"engineering_id": "c2_end_xv", "source_engineering_id": "s2_tee_end", "source_port_id": "branch", "target_engineering_id": "s2_xv208", "target_port_id": "in", "tag": "DN32 PL-215"},
                {"engineering_id": "c2_xv_stk", "source_engineering_id": "s2_xv208", "source_port_id": "out", "target_engineering_id": "s2_opc_stack", "target_port_id": "process", "nominal_diameter": "DN32", "tag": "PL-215A"},
            ],
        },
    }
    for conn in payload["spec"]["connections"]:
        cid = conn["engineering_id"]
        payload["pipe_notes"].setdefault(cid, f"{conn.get('tag', cid)} 尾气处理工艺及仪表连接管")
    return payload


def _materialize(spec_dict: dict[str, Any]):
    spec = load_diagram_spec(spec_dict)
    finalized = _finalize_spec_layout(spec, align_inline_flow=True)
    layout = materialize_canonical_layout(finalized, document_id="doc_dttn_perf_test")
    return spec, layout


def test_complex_380_plus_element_a0_pid_pipeline_under_250ms_and_sha256_deterministic() -> None:
    payload = _build_complex_a0_pid_payload()
    req = AgentDrawingRequest.model_validate(payload)
    checked_spec = check_drawing_intent(req)
    _, layout = _materialize(checked_spec.model_dump(mode="json"))
    registry = SymbolRegistry()

    def run_pipeline() -> tuple[Document, float, str]:
        t0 = time.perf_counter()
        sheet = build_agent_drawing_sheet(layout, checked_spec, req)
        doc = sheet.to_document(name=req.name)
        doc.id = "doc_dttn_perf_benchmark"
        report = analyze_diagram_quality(doc, registry)
        svg = render_svg(doc, registry)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert report.passed is True, report.issues
        assert report.score >= 95.0
        return doc, elapsed_ms, svg

    # Warm-up run + deterministic consecutive double-run SHA-256 verification
    doc_a, _, svg_a = run_pipeline()
    doc_b, _, svg_b = run_pipeline()
    assert len(doc_a.elements) >= 380
    assert len(doc_a.elements) == len(doc_b.elements)

    sha_a = hashlib.sha256(svg_a.encode("utf-8")).hexdigest()
    sha_b = hashlib.sha256(svg_b.encode("utf-8")).hexdigest()
    assert sha_a == sha_b, f"SVG byte non-determinism detected: {sha_a} != {sha_b}"

    cairo_a = hashlib.sha256(prepare_svg_for_cairo(svg_a)).hexdigest()
    cairo_b = hashlib.sha256(prepare_svg_for_cairo(svg_b)).hexdigest()
    assert cairo_a == cairo_b

    # Measure steady-state median latency over 5 runs (< 250 ms hard gate; steady-state ~70 ms)
    samples_ms = [run_pipeline()[1] for _ in range(5)]
    median_ms = statistics.median(samples_ms)
    assert median_ms < 250.0, f"A0 P&ID pipeline too slow: median={median_ms:.1f}ms samples={samples_ms}"


def test_degenerate_zero_length_segments_and_extreme_long_text_boundary_safety() -> None:
    registry = SymbolRegistry()

    # 1. Zero-length degenerate segments on double-walled, heat-traced, and crossing connectors
    deg_main = ConnectorElement(
        id="deg_main",
        points=[
            Point(x=30.0, y=90.0),
            Point(x=30.0, y=90.0),
            Point(x=180.0, y=90.0),
            Point(x=180.0, y=90.0),
        ],
        flow_direction="forward",
        style=Style(stroke="#000000", stroke_width=2.08),
        metadata={"double_walled": True, "heat_traced": True, "line_service_tier": "primary"},
    )
    deg_cross = ConnectorElement(
        id="deg_cross",
        points=[
            Point(x=105.0, y=30.0),
            Point(x=105.0, y=30.0),
            Point(x=105.0, y=150.0),
        ],
        flow_direction="none",
        style=Style(stroke="#000000", stroke_width=1.32),
        metadata={"crossing_mode": "gap", "line_service_tier": "secondary"},
    )
    deg_zero_only = ConnectorElement(
        id="deg_zero",
        points=[Point(x=50.0, y=50.0), Point(x=50.0, y=50.0)],
        flow_direction="forward",
        style=Style(stroke="#000000", stroke_width=1.32),
        metadata={"double_walled": True, "heat_traced": True},
    )
    extreme_text = TextElement(
        id="extreme_txt",
        position=Point(x=20.0, y=170.0),
        text="电投钍能DTTN超长边界稳定性压测文本" * 120,
        font_size=10.0,
        style=Style(stroke="#000000"),
    )
    doc_deg = Document(
        id="doc_degenerate_safety",
        name="电投钍能边界退化防护测试" * 40,
        canvas={"width": 320, "height": 220},
        metadata={"cad_profile": "dttn", "drawing_number": "DTTN-SAFE-" + ("9" * 300)},
        elements=[deg_main, deg_cross, deg_zero_only, extreme_text],
    )
    svg = render_svg(doc_deg, registry, ExportBounds(0, 0, 320, 220))
    assert "<svg" in svg
    assert 'data-crossing-bridge="gap"' in svg

    # PDF export _fit_text must handle multi-thousand-character strings in O(L) without crash
    plan = build_pdf_export_plan(
        doc_deg,
        ExportBounds(0, 0, 320, 220),
        ProjectSettings(name="国家电投 SPIC · 电投钍能 DTTN " + ("工程超长名称" * 180)),
        PdfExportOptions(paper_size="A4", orientation="landscape"),
    )
    pdf_bytes = render_pdf_bytes(doc_deg, registry, plan)
    assert pdf_bytes.startswith(b"%PDF-")

    # 2. Framed sheet composition with max-length unpunctuated strings in notes/interfaces/title
    payload = _build_complex_a0_pid_payload()
    payload["title_block"]["project_name"] = "300MWe钍基熔盐堆示范工程" + ("超长工程名称稳定性验证" * 20)
    payload["general_notes"] = ["技术说明极端长文本防崩溃与防越界截断验证" * 25]
    payload["interfaces"][0]["destination"] = ("超长跨页接口去向名称安全拟合边界压测" * 7) + " /001.2F"
    req = AgentDrawingRequest.model_validate(payload)
    checked = check_drawing_intent(req)
    _, layout = _materialize(checked.model_dump(mode="json"))
    sheet = build_agent_drawing_sheet(layout, checked, req)
    framed_doc = sheet.to_document(name=req.name)
    geom = dttn_frame_geometry("A0")
    assert framed_doc.canvas.width == geom.width
    assert framed_doc.canvas.height == geom.height
    q_report = analyze_diagram_quality(framed_doc, registry)
    assert q_report.passed is True, q_report.issues


def test_serpentine_fold_mode_eliminates_wide_return_jump_and_is_deterministic() -> None:
    entities = []
    connections = []
    for idx in range(1, 15):
        eid = f"eq_{idx:02d}"
        entities.append(
            {
                "engineering_id": eid,
                "kind": "equipment",
                "system_id": "s_main",
                "tag": f"V-{idx:02d}",
                "name": f"缓冲罐{idx}",
                "symbol_key": "gas_tank",
            }
        )
        if idx > 1:
            connections.append(
                {
                    "engineering_id": f"c_{idx - 1:02d}_{idx:02d}",
                    "source_engineering_id": f"eq_{idx - 1:02d}",
                    "source_port_id": "out",
                    "target_engineering_id": eid,
                    "target_port_id": "in",
                    "tag": f"PL-{idx:02d}",
                }
            )
    spec = load_diagram_spec(
        {
            "systems": [{"system_id": "s_main", "name": "串联多台折行段", "order": 0}],
            "entities": entities,
            "connections": connections,
        }
    )
    plan = place_semantic_layout(plan_semantic_layout(adapt(spec)))

    wrap_plan = apply_layout_bands(plan, fold_mode="tier_wrap")
    serp_a = apply_layout_bands(plan, fold_mode="serpentine")
    serp_b = apply_layout_bands(plan, fold_mode="serpentine")
    assert serp_a.placement == serp_b.placement

    wrap_pos = {str(row["engineering_id"]): row["x"] for row in wrap_plan.placement}
    serp_pos = {str(row["engineering_id"]): row["x"] for row in serp_a.placement}
    wrap_max_jump = max(
        abs(wrap_pos[f"eq_{i:02d}"] - wrap_pos[f"eq_{i + 1:02d}"]) for i in range(1, 14)
    )
    serp_max_jump = max(
        abs(serp_pos[f"eq_{i:02d}"] - serp_pos[f"eq_{i + 1:02d}"]) for i in range(1, 14)
    )
    assert serp_max_jump < wrap_max_jump * 0.55
