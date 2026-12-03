from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any, Literal

from pydantic import Field

from .agent_semantic_models import (
    AgentOperationIssue,
    AgentTransactionAssessment,
    SemanticAgentReplanRequest,
)
from .annotation_layout import measure_annotation_quality
from .diagram_quality import analyze_diagram_quality
from .dxf_export import render_dxf
from .engineering_ir import build_engineering_graph
from .exporting import ExportBounds
from .llm import OpenAICompatiblePlanner, PlannerError
from .models import (
    AddElementOperation,
    AgentGenerateRequest,
    ConnectorElement,
    ConnectorEndpoint,
    CreateDocumentRequest,
    Point,
    ProviderConfig,
    StrictModel,
    SymbolElement,
    TransactionRequest,
)
from .pdf_export import (
    PdfExportOptions,
    ProjectSettings,
    build_pdf_export_plan,
    render_pdf_bytes,
)
from .pidqa_verifier import generate_pidqa_quiz
from .readback_verifier import verify_rendered_readback
from .semantic_compiler_engine import SemanticTransactionCompiler
from .semantic_planner import SemanticAgentPlanner
from .service import DocumentService
from .store import SQLiteDocumentStore
from .svg import render_svg
from .symbols import SymbolRegistry

MINIMUM_ACCEPTANCE_REPETITIONS = 3


class ModelMatrixRequest(StrictModel):
    provider: ProviderConfig
    provider_backend: Literal["openai_compatible", "kimi_cli"] = "openai_compatible"
    repetitions: int = Field(default=3, ge=1, le=5)
    max_replans: int = Field(default=3, ge=0, le=5)
    provider_retries: int = Field(default=1, ge=0, le=3)
    include_complex_diagram: bool = False


class ModelMatrixCaseResult(StrictModel):
    scenario: str
    repetition: int
    status: Literal["passed", "failed", "blocked"]
    attempts: int = 0
    duration_ms: float = 0
    issue_codes: list[str] = Field(default_factory=list)
    quality_score: float | None = Field(default=None, ge=0, le=100)
    quality_issue_codes: list[str] = Field(default_factory=list)
    zero_touch_passed: bool = False
    readback_qa_accuracy: float = 0.0
    readback_question_count: int = 0
    readback_correct_questions: int = 0
    manual_adjustment_ops: int = 0
    message: str = ""


class MinimumCompletionCheck(StrictModel):
    ok: bool
    method: Literal["chat_completion"]
    model_available: bool | None = None
    available_model_count: int | None = Field(default=None, ge=0)
    latency_ms: float | None = Field(default=None, ge=0)
    message: str = ""


class ModelMatrixReport(StrictModel):
    minimum_completion: MinimumCompletionCheck
    provider_base_url: str
    provider_model: str
    provider_backend: Literal["openai_compatible", "kimi_cli"] = "openai_compatible"
    thinking_level: Literal["low", "high", "max"] | None = None
    repetitions: int
    minimum_acceptance_repetitions: int = MINIMUM_ACCEPTANCE_REPETITIONS
    max_replans: int
    total_cases: int
    passed_cases: int
    failed_cases: int
    blocked_cases: int
    pass_rate: float
    convergence_rate: float
    accepted: bool
    zero_touch_pass_rate: float = 0.0
    readback_qa_accuracy: float = 0.0
    readback_question_count: int = 0
    readback_correct_questions: int = 0
    manual_adjustment_ops: int = 0
    cases: list[ModelMatrixCaseResult]


def _readback_metrics(document, symbols: SymbolRegistry) -> dict[str, Any]:
    graph = build_engineering_graph(document, symbols)
    quiz = generate_pidqa_quiz(document, graph)
    bounds = ExportBounds(0, 0, document.canvas.width, document.canvas.height)
    plan = build_pdf_export_plan(
        document,
        bounds,
        ProjectSettings(name="Model acceptance readback"),
        PdfExportOptions(),
    )
    report = verify_rendered_readback(
        quiz=quiz,
        svg_bytes=render_svg(document, symbols).encode("utf-8"),
        pdf_bytes=render_pdf_bytes(document, symbols, plan),
        dxf_bytes=render_dxf(document, symbols, bounds).payload.encode("utf-8"),
        raster_check=False,
    )
    engineering_errors = sum(finding.severity == "error" for finding in graph.findings)
    quality = analyze_diagram_quality(document, symbols)
    zero_touch = bool(
        quality.score >= 97
        and engineering_errors == 0
        and report.readback_qa_accuracy == 1.0
        and not report.issues
        and not report.findings
    )
    manual_ops = len(report.issues) + len(report.findings)
    if report.readback_qa_accuracy < 1.0 and not manual_ops:
        manual_ops = 1
    return {
        "zero_touch_passed": zero_touch,
        "readback_qa_accuracy": report.readback_qa_accuracy,
        "readback_question_count": report.total_questions,
        "readback_correct_questions": report.correct_questions,
        "manual_adjustment_ops": 0 if zero_touch else manual_ops,
    }


def _symbol_choices(symbols: SymbolRegistry):
    candidates = []
    for definition in symbols.list():
        ids = {port.id for port in definition.ports}
        if {"in", "out"}.issubset(ids):
            candidates.append(definition)
    if not candidates:
        raise RuntimeError("symbol catalog requires at least one symbol with in/out ports")
    primary = next((item for item in candidates if item.key == "ball_valve"), candidates[0])
    replacement = next((item for item in candidates if item.key != primary.key), primary)
    return primary, replacement


def _symbol(element_id: str, definition, x: float, y: float) -> SymbolElement:
    return SymbolElement(
        id=element_id,
        symbol_key=definition.key,
        position=Point(x=x, y=y),
        width=definition.width,
        height=definition.height,
        label=element_id.upper(),
    )


def _port_point(symbol: SymbolElement, definition, port_id: str) -> Point:
    port = next(port for port in definition.ports if port.id == port_id)
    return Point(
        x=symbol.position.x + (port.x / definition.width) * symbol.width,
        y=symbol.position.y + (port.y / definition.height) * symbol.height,
    )


def _seed(service: DocumentService, symbols: SymbolRegistry):
    primary, replacement = _symbol_choices(symbols)
    document = service.create_document(CreateDocumentRequest(name="Model acceptance"), source="system")
    source = _symbol("source", primary, 100, 120)
    target = _symbol("target", primary, 360, 120)
    spare = _symbol("spare", primary, 620, 260)
    source_point = _port_point(source, primary, "out")
    target_point = _port_point(target, primary, "in")
    connector = ConnectorElement(
        id="pipe_main",
        points=[source_point, target_point],
        source=ConnectorEndpoint(element_id="source", port_id="out", point=source_point),
        target=ConnectorEndpoint(element_id="target", port_id="in", point=target_point),
        routing="manual",
        process_tag="P-100",
    )
    result = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=document.revision,
            label="Seed model acceptance",
            source="system",
            operations=[
                AddElementOperation(element=source),
                AddElementOperation(element=target),
                AddElementOperation(element=spare),
                AddElementOperation(element=connector),
            ],
        ),
        source="system",
    )
    return result.document, primary, replacement


def _seed_complex_opc_peer(service: DocumentService, symbols: SymbolRegistry, document_id: str):
    peer = service.create_document(CreateDocumentRequest(name="Complex OPC peer"), source="system")
    operations = []
    for index, element_id in enumerate(("waste_in", "waste_out", "air_in", "air_out")):
        direction = "out" if element_id in {"waste_in", "air_in"} else "in"
        definition = symbols.get(f"off_page_connector_{direction}")
        peer_symbol = _symbol(
            f"peer_{element_id}",
            definition,
            100 + (index % 2) * 200,
            100 + (index // 2) * 160,
        )
        peer_symbol.label = ""
        peer_symbol.properties["target_document_id"] = document_id
        peer_symbol.properties["connection_id"] = f"OPC-{element_id}"
        operations.append(AddElementOperation(element=peer_symbol))
    service.apply_transaction(
        peer.id,
        TransactionRequest(
            expected_revision=peer.revision,
            label="Seed complex OPC peer",
            source="system",
            operations=operations,
        ),
        source="system",
    )
    return peer


def _complex_diagram_check(document, symbols: SymbolRegistry) -> bool:
    elements = {element.id: element for element in document.elements}
    required = {
        "waste_in",
        "v101",
        "e101",
        "v102",
        "waste_out",
        "air_in",
        "air_out",
        "j_pt101",
        "j_te101",
        "j_pt102",
        "j_te102",
        "pt101",
        "te101",
        "pt102",
        "te102",
    }
    if not required.issubset(elements):
        return False
    expected_interfaces = {
        "waste_in": ("off_page_connector_in", 0),
        "waste_out": ("off_page_connector_out", 0),
        "air_in": ("off_page_connector_in", 180),
        "air_out": ("off_page_connector_out", 180),
    }
    for element_id, (symbol_key, rotation) in expected_interfaces.items():
        element = elements[element_id]
        if (
            element.type != "symbol"
            or element.symbol_key != symbol_key
            or round(element.rotation) % 360 != rotation
        ):
            return False
    if not 30 <= len(document.elements) <= 50:
        return False
    for instrument_id, label in {
        "pt101": "PT-101",
        "te101": "TE-101",
        "pt102": "PT-102",
        "te102": "TE-102",
    }.items():
        element = elements[instrument_id]
        if element.type != "symbol" or element.label:
            return False
        labels = [
            item
            for item in document.elements
            if item.type == "text"
            and item.metadata.get("parent_element_id") == instrument_id
            and item.text == label
        ]
        if len(labels) != 1:
            return False

    connectors = [element for element in document.elements if element.type == "connector"]
    junction_ids = {"j_pt101", "j_te101", "j_pt102", "j_te102"}
    for junction_id in junction_ids:
        bound = sum(
            1
            for connector in connectors
            for endpoint in (connector.source, connector.target)
            if endpoint
            and endpoint.element_id == junction_id
            and endpoint.port_id == "node"
        )
        if bound < 3:
            return False

    actual_pairs = {
        (
            connector.source.element_id,
            connector.source.port_id,
            connector.target.element_id,
            connector.target.port_id,
        )
        for connector in connectors
        if connector.source
        and connector.target
        and connector.source.element_id
        and connector.target.element_id
    }
    utility_pairs = {
        ("air_in", "process", "e101", "shell_in"),
        ("e101", "shell_out", "air_out", "process"),
    }
    if not utility_pairs.issubset(actual_pairs):
        return False

    directed: dict[str, set[str]] = {}
    for source_id, _, target_id, _ in actual_pairs:
        directed.setdefault(source_id, set()).add(target_id)
    required_order = ["v101", "e101", "v102", "waste_out"]
    stack = [("waste_in", 0, frozenset())]
    main_path_valid = False
    while stack:
        node, matched, visited = stack.pop()
        state = (node, matched)
        if state in visited:
            continue
        next_visited = visited | {state}
        next_matched = matched
        if matched < len(required_order) and node == required_order[matched]:
            next_matched += 1
        if next_matched == len(required_order):
            main_path_valid = True
            break
        for target_id in directed.get(node, set()):
            stack.append((target_id, next_matched, next_visited))
    if not main_path_valid:
        return False

    quality = measure_annotation_quality(document, symbols)
    return not any(
        (
            quality.duplicate_label_count,
            quality.text_text_overlaps,
            quality.text_symbol_overlaps,
            quality.text_connector_intersections,
        )
    )


def _scenario(
    name: str,
    primary,
    replacement,
    symbols: SymbolRegistry,
    opc_peer_id: str = "",
) -> tuple[str, Any]:
    if name == "complex_full_diagram":
        if not opc_peer_id:
            raise ValueError("complex_full_diagram requires a seeded OPC peer")
        prompt = (
            "生成复杂冷凝流程图：上游废气接口经 V-101、E-101、V-102 到尾气处理接口；"
            "E-101 上下游分别建立 PT 和 TE instrument_tap，共四个真实 junction；"
            "E-101 使用 heat_exchanger_horizontal_shell；waste_in 必须使用 "
            "off_page_connector_in，waste_out 必须使用 off_page_connector_out；"
            "增加从 air_in 到 shell_in、再从 shell_out 到 air_out 的右向左冷却空气线路，"
            "air_in 使用旋转 180 度的 off_page_connector_in，air_out 使用旋转 180 度的 "
            "off_page_connector_out；所有 OPC 都连接 process 端口；设备名称文字只写气体冷凝器，"
            "不要在名称中重复 E-101；添加工艺说明文字。"
            "保持正交连接并避免重复标签。固定 element id 为 `waste_in`、`v101`、`e101`、"
            "`v102`、`waste_out`、`air_in`、`air_out`；V-101、E-101、V-102 分别对应 "
            "`v101`、`e101`、`v102`。四个 instrument_tap 的 junction_id/instrument_id 固定为 "
            "`j_pt101`/`pt101`、`j_te101`/`te101`、`j_pt102`/`pt102`、`j_te102`/`te102`。"
            f"目标图纸已存在，document id 为 {opc_peer_id}。当前图四个 OPC 的 "
            "properties.target_document_id 必须全部设为该 id；properties.connection_id 必须分别使用 "
            "OPC-waste_in、OPC-waste_out、OPC-air_in、OPC-air_out，与目标图纸中的 "
            "peer_waste_in、peer_waste_out、peer_air_in、peer_air_out 一一配对，不得复用连接身份。"
        )
        return prompt, lambda document: _complex_diagram_check(document, symbols)
    if name == "add_connect":
        prompt = (
            f"新增一个 {primary.key}，element id 必须为 added_valve，放在 (850,120)，"
            "并新增 connector id added_pipe，从 target.out 连接到 added_valve.in。不要修改其他元素。"
        )

        def check(document):
            added = next((item for item in document.elements if item.id == "added_valve"), None)
            pipe = next((item for item in document.elements if item.id == "added_pipe"), None)
            return bool(
                added
                and added.type == "symbol"
                and pipe
                and pipe.type == "connector"
                and pipe.source
                and pipe.target
                and pipe.source.element_id == "target"
                and pipe.source.port_id == "out"
                and pipe.target.element_id == "added_valve"
                and pipe.target.port_id == "in"
            )

        return prompt, check
    if name == "move":
        prompt = "把 target 设备向右移动 40 个单位，只修改 target 以及保持其相连管线端口绑定所需的内容。"
        return prompt, lambda document: (
            next(item for item in document.elements if item.id == "target").position.x >= 399
        )
    if name == "replace":
        prompt = (
            f"把 target 替换为 {replacement.key}，保持 element id、位号和 pipe_main 的 "
            "connector id 与端口连接。"
        )
        return prompt, lambda document: (
            next(item for item in document.elements if item.id == "target").symbol_key
            == replacement.key
        )
    if name == "reconnect":
        prompt = "把 pipe_main 的 target 端从 target.in 重新连接到 spare.in，保持 connector id 不变。"

        def check(document):
            pipe = next(item for item in document.elements if item.id == "pipe_main")
            return bool(
                pipe.type == "connector"
                and pipe.target
                and pipe.target.element_id == "spare"
                and pipe.target.port_id == "in"
            )

        return prompt, check
    prompt = "删除 target，并级联删除与 target 连接的管线。不要删除 source 或 spare。"

    def check_delete(document):
        ids = {item.id for item in document.elements}
        return "target" not in ids and "pipe_main" not in ids and {"source", "spare"}.issubset(ids)

    return prompt, check_delete


def _run_case(
    provider: ProviderConfig,
    scenario: str,
    repetition: int,
    max_replans: int,
    provider_retries: int,
    symbols: SymbolRegistry,
    planner_factory: Callable[[DocumentService, SymbolRegistry], SemanticAgentPlanner],
) -> ModelMatrixCaseResult:
    started = perf_counter()
    try:
        with TemporaryDirectory(prefix="pid-agent-matrix-") as directory:
            service = DocumentService(SQLiteDocumentStore(Path(directory) / "matrix.db"), symbols)
            opc_peer_id = ""
            if scenario == "complex_full_diagram":
                primary, replacement = _symbol_choices(symbols)
                document = service.create_document(
                    CreateDocumentRequest(name="Complex full diagram acceptance"),
                    source="system",
                )
                opc_peer_id = _seed_complex_opc_peer(service, symbols, document.id).id
            else:
                document, primary, replacement = _seed(service, symbols)
            planner = planner_factory(service, symbols)
            compiler = SemanticTransactionCompiler(service)
            prompt, check = _scenario(
                scenario,
                primary,
                replacement,
                symbols,
                opc_peer_id=opc_peer_id,
            )
            request = AgentGenerateRequest(
                prompt=prompt,
                context="Model acceptance matrix. Preserve unrelated elements.",
                provider=provider,
                expected_revision=document.revision,
            )
            def with_provider_retry(call: Callable[[], Any]) -> Any:
                retries_left = provider_retries
                while True:
                    try:
                        return call()
                    except PlannerError as exc:
                        if not exc.retryable or retries_left == 0:
                            raise
                        retries_left -= 1

            plan = with_provider_retry(lambda: planner.plan(document.id, request))
            compiled = compiler.compile(document.id, plan.transaction)
            attempts = 0
            issue_codes: list[str] = []

            def queue_replan(failure: AgentTransactionAssessment) -> None:
                nonlocal plan, compiled, attempts
                issue_codes.extend(issue.code for issue in failure.issues)
                attempts += 1
                replan_request = SemanticAgentReplanRequest(
                    prompt=prompt,
                    context=request.context,
                    provider=provider,
                    expected_revision=service.get_document(document.id).revision,
                    failed_plan=plan,
                    attempt=attempts,
                )
                plan = with_provider_retry(
                    lambda: planner.replan(document.id, replan_request, failure)
                )
                compiled = compiler.compile(document.id, plan.transaction)

            while not compiled.assessment.valid and attempts < max_replans:
                queue_replan(compiled.assessment)
            issue_codes.extend(issue.code for issue in compiled.assessment.issues)
            if not compiled.assessment.valid or compiled.transaction is None:
                return ModelMatrixCaseResult(
                    scenario=scenario,
                    repetition=repetition,
                    status="failed",
                    attempts=attempts,
                    duration_ms=round((perf_counter() - started) * 1000, 2),
                    issue_codes=issue_codes,
                    message="semantic plan did not converge to a valid transaction",
                )
            structural_codes = {
                "NON_ORTHOGONAL_SEGMENT",
                "MICRO_SEGMENT",
                "UNNECESSARY_BEND",
                "NODE_OVERLAP",
                "PIPE_THROUGH_EQUIPMENT",
                "UNBRIDGED_CROSSING",
                "PORT_DIRECTION_MISMATCH",
                "PORT_EXIT_MISMATCH",
                "PORT_FACING_MISMATCH",
                "CONNECTOR_OUT_OF_BOUNDS",
            }
            while True:
                staged = service._stage_mutation(  # noqa: SLF001
                    service.get_document(document.id),
                    compiled.transaction.operations,
                )
                topology_passed = bool(check(staged))
                quality = analyze_diagram_quality(staged, symbols)
                quality_issue_codes = [issue.code for issue in quality.issues]
                structural_quality_passed = not any(
                    issue.severity == "error" and issue.code in structural_codes
                    for issue in quality.issues
                )
                quality_passed = (
                    quality.passed
                    if scenario == "complex_full_diagram"
                    else structural_quality_passed
                )
                passed = topology_passed and quality_passed
                if passed:
                    break
                assertion_code = (
                    "topology_assertion_failed"
                    if not topology_passed
                    else "drafting_quality_assertion_failed"
                )
                if attempts >= max_replans:
                    issue_codes.append(assertion_code)
                    return ModelMatrixCaseResult(
                        scenario=scenario,
                        repetition=repetition,
                        status="failed",
                        attempts=attempts,
                        duration_ms=round((perf_counter() - started) * 1000, 2),
                        issue_codes=issue_codes,
                        quality_score=quality.score,
                        quality_issue_codes=quality_issue_codes,
                        message="staged transaction failed final topology or drafting-quality assertion",
                    )
                assertion_failure = AgentTransactionAssessment(
                    valid=False,
                    stage="validate",
                    document_id=document.id,
                    current_revision=service.get_document(document.id).revision,
                    next_revision=staged.revision,
                    semantic_operation_count=len(plan.transaction.operations),
                    compiled_operation_count=len(compiled.transaction.operations),
                    resulting_element_count=len(staged.elements),
                    issues=[
                        AgentOperationIssue(
                            operation="matrix_assertion",
                            code=assertion_code,
                            message="The staged result applied legally but failed the scenario assertion.",
                            field_path="transaction.result",
                            suggestions=[
                                "Return a complete replacement plan that satisfies the scenario topology and drafting assertions."
                            ],
                        )
                    ],
                    operation_accounting="not_evaluated",
                    global_failure_reason="matrix result assertion failed",
                )
                queue_replan(assertion_failure)
                while not compiled.assessment.valid and attempts < max_replans:
                    queue_replan(compiled.assessment)
                issue_codes.extend(issue.code for issue in compiled.assessment.issues)
                if not compiled.assessment.valid or compiled.transaction is None:
                    return ModelMatrixCaseResult(
                        scenario=scenario,
                        repetition=repetition,
                        status="failed",
                        attempts=attempts,
                        duration_ms=round((perf_counter() - started) * 1000, 2),
                        issue_codes=issue_codes,
                        message="semantic plan did not converge to a valid transaction",
                    )
            service.apply_transaction(document.id, compiled.transaction, source="llm")
            readback = _readback_metrics(service.get_document(document.id), symbols)
            return ModelMatrixCaseResult(
                scenario=scenario,
                repetition=repetition,
                status="passed",
                attempts=attempts,
                duration_ms=round((perf_counter() - started) * 1000, 2),
                issue_codes=issue_codes,
                quality_score=quality.score,
                quality_issue_codes=quality_issue_codes,
                **readback,
                message="topology assertion passed",
            )
    except PlannerError as exc:
        return ModelMatrixCaseResult(
            scenario=scenario,
            repetition=repetition,
            status="blocked" if exc.retryable else "failed",
            duration_ms=round((perf_counter() - started) * 1000, 2),
            message=exc.code,
        )
    except Exception as exc:
        return ModelMatrixCaseResult(
            scenario=scenario,
            repetition=repetition,
            status="failed",
            duration_ms=round((perf_counter() - started) * 1000, 2),
            message=f"{type(exc).__name__}: {exc}",
        )


def run_model_matrix(
    request: ModelMatrixRequest,
    symbols: SymbolRegistry,
    *,
    planner_factory: Callable[[DocumentService, SymbolRegistry], SemanticAgentPlanner] = SemanticAgentPlanner,
    probe_factory: Callable[[DocumentService, SymbolRegistry], OpenAICompatiblePlanner] = OpenAICompatiblePlanner,
) -> ModelMatrixReport:
    provider = request.provider
    with TemporaryDirectory(prefix="pid-agent-provider-check-") as directory:
        probe = probe_factory(
            service=DocumentService(SQLiteDocumentStore(Path(directory) / "check.db"), symbols),
            symbols=symbols,
        ).test_provider(provider)
    minimum_completion = MinimumCompletionCheck(
        ok=bool(probe.get("ok")),
        method=probe["method"],
        model_available=probe.get("model_available"),
        available_model_count=probe.get("available_model_count"),
        latency_ms=probe.get("latency_ms"),
        message=str(probe.get("message", "")),
    )
    scenarios = ["add_connect", "move", "replace", "reconnect", "delete"]
    if request.include_complex_diagram:
        scenarios.append("complex_full_diagram")
    cases = [
        _run_case(
            provider,
            scenario,
            repetition,
            request.max_replans,
            request.provider_retries,
            symbols,
            planner_factory,
        )
        for repetition in range(1, request.repetitions + 1)
        for scenario in scenarios
    ]
    passed = sum(case.status == "passed" for case in cases)
    failed = sum(case.status == "failed" for case in cases)
    blocked = sum(case.status == "blocked" for case in cases)
    completed = passed + failed
    repaired_passes = sum(case.status == "passed" and case.attempts > 0 for case in cases)
    repair_candidates = sum(case.attempts > 0 for case in cases)
    pass_rate = passed / completed if completed else 0.0
    convergence_rate = repaired_passes / repair_candidates if repair_candidates else 1.0
    accepted = (
        minimum_completion.ok
        and request.repetitions >= MINIMUM_ACCEPTANCE_REPETITIONS
        and blocked == 0
        and failed == 0
        and passed == len(cases)
    )
    readback_total = sum(case.readback_question_count for case in cases)
    readback_correct = sum(case.readback_correct_questions for case in cases)
    return ModelMatrixReport(
        minimum_completion=minimum_completion,
        provider_base_url=provider.base_url or "",
        provider_model=provider.model or "",
        provider_backend=request.provider_backend,
        thinking_level=provider.thinking_level,
        repetitions=request.repetitions,
        max_replans=request.max_replans,
        total_cases=len(cases),
        passed_cases=passed,
        failed_cases=failed,
        blocked_cases=blocked,
        pass_rate=round(pass_rate, 4),
        convergence_rate=round(convergence_rate, 4),
        accepted=accepted,
        zero_touch_pass_rate=round(
            sum(case.zero_touch_passed for case in cases) / len(cases), 4
        ) if cases else 0.0,
        readback_qa_accuracy=round(readback_correct / readback_total, 4) if readback_total else 0.0,
        readback_question_count=readback_total,
        readback_correct_questions=readback_correct,
        manual_adjustment_ops=sum(case.manual_adjustment_ops for case in cases),
        cases=cases,
    )
