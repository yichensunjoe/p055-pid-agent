"""Wire contract for external agents submitting drawing intent to E001."""

import re
from collections import defaultdict
from typing import Any, Literal

from pydantic import Field

from .m7_diagram_spec import DiagramSpec, load_diagram_spec
from .models import StrictModel

LEGACY_DRAWING_GUIDE_VERSION = "e001-flow-drawing/1"
DRAWING_GUIDE_VERSION = "e001-flow-drawing/2"
DRAWING_TOOL = "draw_diagram_spec"
DRAWING_AUDIT_KEY = "external_agent_drawing"
DRAWING_EXPORT_SCALE = 1.5
OPC_SYMBOLS = {"in": "off_page_connector_in", "out": "off_page_connector_out"}
PROBE_TITLE = re.compile(r"丢弃|试画|测试图|^探测[A-Z][0-9A-Z]*[-— ]", re.IGNORECASE)
MISSING_CAPTIONS = {"", "待补", "待定", "未填", "暂无", "todo", "n/a"}


class DrawingInterface(StrictModel):
    entity_id: str = Field(min_length=1, max_length=160)
    direction: Literal["in", "out"]
    destination: str = Field(default="", max_length=160)


class AgentDrawingRequest(StrictModel):
    name: str = Field(min_length=1, max_length=240)
    task_id: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9._~-]+$")
    spec: dict[str, Any]
    interfaces: list[DrawingInterface]
    pipe_notes: dict[str, str] = Field(default_factory=dict)
    dry_run: bool = False
    #: Optional DTTN engineering frame (A0..A4); legacy DSH output is unchanged when omitted.
    paper_size: Literal["A0", "A1", "A2", "A3", "A4"] | None = None
    #: Real title-block values only. Approval slots stay empty unless a human supplied them.
    title_block: dict[str, str] = Field(default_factory=dict)
    #: Optional system-level technical notes anchored above the DTTN revision table.
    general_notes: list[str] = Field(default_factory=list)
    #: Optional upward-growing revision history rows for DTTN framed sheets.
    revisions: list[dict[str, str]] = Field(default_factory=list)
    #: Optional dash-dot skid / package / shielded-cell envelopes for DTTN framed sheets.
    skid_groups: list[dict[str, Any]] = Field(default_factory=list)


def drawing_guide() -> dict[str, Any]:
    return {
        "version": DRAWING_GUIDE_VERSION,
        "symbol_catalog": "/api/v2/symbols",
        "spec_schema": DiagramSpec.model_json_schema(),
        "recommended_paper_sizes": {
            "A0": "首选主工艺 PFD / P&ID 横版大图幅（1189×841 mm，单张可从容承载 10~18 台主设备及配套阀门仪表回路）",
            "A1": "中型工艺子系统流程图或图形符号与线型说明图（841×594 mm，单张承载 6~12 台主设备）",
            "A2": "局部辅助流程或图例说明图（594×420 mm）",
            "A3": "小型局部详图（420×297 mm）",
            "A4": "竖版《图样目录》首页（210×297 mm）",
        },
        "instructions": (
            "先按任务资料列出设备、仪表、跨页接口和应有连接，再查 E001 符号库核对符号键及端口。\n"
            "正式工程交付图优先指定 paper_size 为 \"A0\" 或 \"A1\"（启用国家电投 SPIC · 电投钍能 DTTN 标准图框、"
            "逆序坐标分区、五层标题栏、五级纯黑线宽、贴管平行管线号与窄旗标分区 GPS 跨页符）。"
            "能在一张 A0（10~18 台主设备）或 A1（6~12 台主设备）完整呈现的主回路绝不切碎；"
            "确需分幅时须按完整工艺功能子系统均衡切分，严禁产出 ≤2 台主设备或纯 OPC→OPC 过路空页。\n"
            "给每个设备、管件、接口和仪表填写易懂的 name 和唯一短编号 tag。"
            "connections 写清实际起止对象、端口、nominal_diameter（如 DN50）与简洁工程管线号 tag（双层套管注明 E-1/双层套管，伴热注明 H1/伴热）。"
            "pipe_notes 逐条按连接编号填写用途或介质说明。"
            "图名使用整幅设计图的名称。符号排布、文字、线号、图例和走线由 E001 生成。"
            "主流程能直连时，E001 按真实端口对齐。\n"
            "在 interfaces 逐项登记跨页进出口。进图用 OPC（off_page_connector_in），"
            "出图用 OPC（off_page_connector_out）。将管线接到 OPC 的 process 端口，"
            "并用 destination 写明来处或去向的简短介质/子系统及对端图号（如 尾气后段 /002）。"
            "一张图确无跨页接口时传空列表。\n"
            "仪表按已确认关系接实际端口。接在管线上的测点可用 pipe_tee 表达，"
            "主管分别接 left、right，测点接 branch，再接仪表实际过程口。"
            "缺少依据时如实登记并补齐，不猜测管路或把孤立仪表当成已完成连接。"
            "试画用 dry_run，获得检查结果但不生成工程图档或送审文件。"
            "提交同一版经过核验的 SVG，并保留上游文件版次。"
        ),
        "example": {
            "name": "合成接口示例",
            "interfaces": [
                {"entity_id": "feed", "direction": "in", "destination": "样例上游供料图"}
            ],
            "pipe_notes": {"connection-1": "样例进料主管"},
            "spec": {
                "systems": [{"system_id": "demo"}],
                "entities": [
                    {
                        "engineering_id": "feed",
                        "kind": "equipment",
                        "system_id": "demo",
                        "tag": "IN-1",
                        "name": "样例来料接口",
                        "symbol_key": OPC_SYMBOLS["in"],
                    },
                    {
                        "engineering_id": "vessel",
                        "kind": "equipment",
                        "system_id": "demo",
                        "tag": "V-1",
                        "name": "样例缓冲罐",
                        "symbol_key": "buffer_tank",
                    },
                ],
                "connections": [
                    {
                        "engineering_id": "connection-1",
                        "source_engineering_id": "feed",
                        "source_port_id": "process",
                        "target_engineering_id": "vessel",
                        "target_port_id": "in",
                    }
                ],
            },
        },
    }


def check_drawing_intent(
    request: AgentDrawingRequest, *, full_sheet: bool = True
) -> DiagramSpec:
    spec = load_diagram_spec(request.spec)
    if not spec.connections:
        raise ValueError("流程图至少需要一条明确的设备端口连接。")
    nodes = {entity.engineering_id: entity for entity in spec.entities}
    interfaces = {item.entity_id: item.direction for item in request.interfaces}
    if len(interfaces) != len(request.interfaces):
        raise ValueError("同一个跨页接口重复登记。")
    sources = {line.source_engineering_id for line in spec.connections}
    targets = {line.target_engineering_id for line in spec.connections}
    for entity_id, direction in interfaces.items():
        node = nodes.get(entity_id)
        if node is None or node.symbol_key != OPC_SYMBOLS[direction]:
            raise ValueError(f"{entity_id} 须使用 {OPC_SYMBOLS[direction]} 作为跨页接口。")
        connected = sources if direction == "in" else targets
        if entity_id not in connected:
            raise ValueError(f"跨页接口 {entity_id} 尚未接入管线。")
    for node in spec.entities:
        if node.symbol_key in OPC_SYMBOLS.values() and node.engineering_id not in interfaces:
            raise ValueError(f"请在 interfaces 登记 OPC {node.engineering_id} 的进出方向。")
    if full_sheet:
        _check_sheet_details(request, spec)
    return spec


def _check_sheet_details(request: AgentDrawingRequest, spec: DiagramSpec) -> None:
    if not request.dry_run and PROBE_TITLE.search(request.name.strip()):
        raise ValueError("试画图请使用预检，不能登记为送审图纸。")

    tags = set()
    for node in spec.entities:
        name, tag = node.name.strip(), node.tag.strip()
        if name.casefold() in MISSING_CAPTIONS or len(name) > 96 or name.casefold() == tag.casefold():
            raise ValueError(f"{node.engineering_id} 须填写设备或仪表的实际名称。")
        if not tag or len(tag) > 32 or tag.casefold() in tags:
            raise ValueError(f"{node.engineering_id} 须填写图内唯一的短编号。")
        tags.add(tag.casefold())
    for item in request.interfaces:
        if item.destination.strip().casefold() in MISSING_CAPTIONS:
            raise ValueError(f"请填写接口 {item.entity_id} 对应的图号、系统或边界去向。")

    node_kinds = {node.engineering_id: node.kind for node in spec.entities}
    edges: dict[str, set[str]] = defaultdict(set)
    process_nodes: set[str] = set()
    for line in spec.connections:
        if not line.source_port_id.strip() or not line.target_port_id.strip():
            raise ValueError(f"管线 {line.engineering_id} 须填写实际起止端口。")
        note = request.pipe_notes.get(line.engineering_id, "").strip()
        if note.casefold() in MISSING_CAPTIONS or len(note) > 120:
            raise ValueError(f"管线 {line.engineering_id} 须填写用途或介质说明（最多 120 字）。")
        start, end = line.source_engineering_id, line.target_engineering_id
        edges[start].add(end)
        edges[end].add(start)
        if node_kinds[start] != "instrument" and node_kinds[end] != "instrument":
            process_nodes.update((start, end))
    if request.pipe_notes.keys() - {line.engineering_id for line in spec.connections}:
        raise ValueError("管线说明引用了图上不存在的连接。")

    reachable = set(process_nodes)
    pending = list(process_nodes)
    while pending:
        for next_node in edges[pending.pop()] - reachable:
            reachable.add(next_node)
            pending.append(next_node)
    for node in spec.entities:
        if not edges[node.engineering_id]:
            raise ValueError(f"「{node.tag} {node.name}」还没有登记实际端口连接。")
        if node.kind == "instrument" and node.engineering_id not in reachable:
            raise ValueError(f"仪表「{node.tag}」尚未接到实际设备或管线。")
