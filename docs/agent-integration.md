# P&ID-Agent 的 Agent 接入

## 目标

P&ID-Agent 支持两类 Agent 使用方式：

1. Agent 自己决定何时调用 P&ID 工具：使用 MCP、REST 或 Python Client；
2. 用户在 P&ID-Agent 网页内输入自然语言：由内置 OpenAI-compatible 规划器生成事务。

两者最终都调用同一个 `DocumentService.apply_transaction`，因此人工编辑和 Agent 修改不会形成两份状态。

## 推荐调用顺序

修改已有图纸时，新 Agent 优先使用语义事务闭环：

1. `get_server_info()`，确认数据库实例和版本；
2. `list_documents()`；
3. `get_scene_summary(document_id)`；
4. 必要时 `get_document(document_id)`；
5. `list_symbols()`；
6. `get_agent_transaction_schema()`；
7. 生成 semantic transaction；
8. `compile_agent_transaction(document_id, transaction)`；
9. 检查 `assessment.valid`、issue code、可用 ID/端口和修复建议；
10. `start_agent_session(document_id)`；
11. `request_agent_tool_approval(...)`，以 `{"transaction": <canonical transaction JSON>}` 作为精确 intent；
12. 人工通过 `resolve_agent_tool_approval(...)` 审批；
13. `apply_agent_transaction(document_id, transaction, session_id, approval_id)`；
14. 再次读取 scene summary 和 history 确认结果。

语义事务提供以下高频工程动作：

- `connect_ports`：连接两个真实端口；
- `insert_inline_symbol`：在一条现有直线管段中插入双端口设备，并生成两段真实端口连接；
- `replace_symbol`：替换设备并显式映射原有连接端口；
- `reconnect_connector`：修改一个 connector endpoint；
- 带 `connection_policy` 的 `delete_element`。

### 在直线管段中插入设备

`insert_inline_symbol` 接收当前文档中的稳定 `connector_id`、图例、唯一位号和三个新对象 ID，不接收坐标。服务端根据真实端口位置居中、选择方向并检查碰撞，将原管段替换为“新设备 + 两段管线”，保留原管线的介质、流向、样式、系统、图层和 `main_route_id`。未涉及的设备、标注和人工修改不做整图重画。

```json
{
  "expected_revision": 1,
  "operations": [
    {
      "op": "insert_inline_symbol",
      "connector_id": "main_line",
      "symbol_key": "gate_valve",
      "tag": "GV-101",
      "element_id": "gate",
      "upstream_connector_id": "line_before",
      "downstream_connector_id": "line_after"
    }
  ]
}
```

首版只支持长度足够的单条水平或垂直管段，不支持斜线、多段折线或空间不足的目标。锁定目标返回 `inline_connector_locked`，不支持的线路返回 `inline_route_not_supported`，碰撞、端口进入方向错误或短管腿返回 `inline_no_clear_route`；重复 ID 和位号也会拒绝，失败时不写 revision。该操作走上述语义事务与精确审批链，不要用 `instrument_tap` 或整份 redraw 替代。

对于高级或已有低层 transaction 的客户端，原闭环仍然可用：

1. 生成低层 transaction；
2. `analyze_transaction(document_id, transaction)` 获取结构化分析；
3. 或调用 `validate_transaction(document_id, transaction)`；
4. `apply_transaction_v2(document_id, transaction)`；
5. 再次读取 scene summary。

旧的 `apply_transaction(document_id, transaction_json)` 字符串接口仍保留兼容。

不要在未读取 revision 的情况下根据旧上下文持续修改。transaction 应传 `expected_revision`；revision 冲突时重新读取文档并重新规划。

## 连接语义

Agent 绘制管线时应优先使用语义操作 `connect_ports`。它只接收真实 element/port ID，并由服务端计算端口坐标和基础路径。

使用低层 connector 时：

- 连接设备时，source/target 使用设备 `element_id` 和符号定义中的 `port_id`；
- 分支或汇合时，先创建 `junction`，其端口固定为 `node`；
- 多条管线应连接到同一 junction，而不是仅让线段视觉交叉；
- `routing: orthogonal` 由服务端生成基础正交路径；
- `routing: manual` 用于保存人工调整后的正交折线路径；
- 手工路径中的每一段仍必须水平或垂直。

连接节点低层示例：

```json
{
  "expected_revision": 4,
  "label": "Add a semantic process branch",
  "operations": [
    {
      "op": "add_element",
      "element": {
        "id": "junction_feed_1",
        "type": "junction",
        "position": {"x": 420, "y": 260}
      }
    },
    {
      "op": "add_element",
      "element": {
        "type": "connector",
        "points": [{"x": 420, "y": 260}, {"x": 620, "y": 260}],
        "source": {
          "element_id": "junction_feed_1",
          "port_id": "node",
          "point": {"x": 420, "y": 260}
        },
        "target": {"point": {"x": 620, "y": 260}},
        "routing": "manual",
        "process_tag": "L-101-BR"
      }
    }
  ]
}
```

设备替换语义示例：

```json
{
  "expected_revision": 8,
  "label": "Replace V-101 while preserving connections",
  "operations": [
    {
      "op": "replace_symbol",
      "element_id": "valve_101",
      "symbol_key": "control_valve",
      "port_mapping": {
        "in": "in",
        "out": "out"
      }
    }
  ]
}
```

删除已连接设备默认使用 `reject_if_connected`。只有用户明确要求保留悬空管线或一起删除管线时，才使用 `detach` 或 `delete_connectors`。

## 网页与 MCP 自动同步

网页使用轻量状态接口检查当前文档 revision：

```http
GET /api/v2/documents/{document_id}/status
```

MCP、REST 或其他客户端提交新 revision 后，已打开的网页会自动重新读取文档。默认检查周期为约 1.5 秒，并保留画布缩放、平移以及仍然存在的选中元素。

用户正在拖拽或绘制时，网页不会直接覆盖当前预览，而是显示“检测到外部更新”，由用户点击载入或在操作结束后自动载入。

页面顶部的同步状态包括：

- `已同步至 rN`；
- `正在检查外部修改`；
- `检测到外部更新 rN`；
- `已载入外部更新 rN`；
- 自动同步失败。

## 网页内语义规划

网页初次规划：

```http
POST /api/v2/documents/{document_id}/agent/plan-v2
Content-Type: application/json
```

```json
{
  "prompt": "把选中的阀门替换成调节阀，并保持原有入口和出口管线。",
  "context": "阀门位号和工艺管线标签保持不变。",
  "expected_revision": 3,
  "provider": {
    "base_url": "http://localhost:11434/v1",
    "model": "your-model",
    "timeout_seconds": 600,
    "thinking_enabled": true,
    "thinking_level": "high"
  }
}
```

响应包含：

- 模型生成的 semantic plan 和 plan ID；
- 编译后的低层事务，仅在有效时返回；
- compile/validate assessment；
- issue code、字段路径、真实可用值和修复建议；
- 受影响元素。

无效计划不会写入文档。网页可调用：

```http
POST /api/v2/documents/{document_id}/agent/replan
```

重规划请求携带原指令、当前文档、失败计划和结构化 assessment。模型必须返回完整替代计划，不是文本补丁。网页最多允许显式重规划 5 次。

有效计划由用户确认后调用：

```http
POST /api/v2/documents/{document_id}/agent/apply-v2
```

确认请求携带 `plan_id`、`parent_plan_id`、`attempt` 和编译后的低层 transaction，使诊断日志能够串联初始计划、失败、重规划和最终 revision。

旧网页接口 `/agent/generate` 和 `/agent/apply` 继续保留兼容。

## OpenAI-compatible 供应商

规划器调用：

```text
{base_url}/chat/completions
```

并支持无 `response_format` 的回退请求，以兼容实现程度不同的本地服务。

```bash
export PID_AGENT_LLM_BASE_URL=http://localhost:11434/v1
export PID_AGENT_LLM_MODEL=your-model
export PID_AGENT_LLM_API_KEY=optional
```

API key 只用于当前请求或环境变量，不写入数据库。旧 `AGENTCAD_LLM_*` 变量暂时兼容。

模型连接失败、读取超时、非法 JSON 和事务 schema 校验失败会返回结构化错误。典型超时响应为 HTTP 504：

```json
{
  "detail": {
    "error": "provider_timeout",
    "message": "model did not finish within 120 seconds",
    "retryable": true,
    "provider": {
      "base_url": "http://127.0.0.1:11434/v1",
      "model": "qwen3.6:35b"
    },
    "timeout_seconds": 120
  }
}
```

超时发生在 transaction 应用之前，因此不会留下部分图纸修改。
服务端超时上限为 600 秒，网页会读取该上限并限制输入框。思考模式使用 OpenAI 兼容的 `thinking` 和 `reasoning_effort` 字段；不支持这些字段的服务会自动回退到普通请求。

## MCP

```bash
pid-agent-mcp
```

数据库路径和网页服务应指向同一 SQLite 文件：

```bash
export PID_AGENT_DATABASE_PATH=/absolute/path/pid-agent.db
```

当前 MCP 工具包括：

- `get_server_info`：返回版本、transport、数据库和诊断实例信息；
- `get_diagnostics`：读取脱敏诊断事件；
- `list_documents`；
- `create_document`：与 REST 共用 `CreateDocumentRequest` schema，支持名称、画布尺寸与 metadata；
- `draw_text_plan` / `edit_text_plan`：通过自然语言准备、预览、审批后出图或改图；
- `get_nl_source`：只读获取当前可编辑语义源的 revision/digest，供重连后的下一句改图使用；
- `export_document`：导出带 revision、SHA-256 与 renderer 元数据的真实 PDF/DXF 字节；
- `export_project_package`：按显式成员 pins 和 evaluation 时间导出经过独立校验的项目 ZIP；
- `preview_repair_finding` / `repair_finding`：预览或修复单个 finding；apply 必须携带 `session_id / approval_id`，审批消费与修复提交原子完成；
- `preview_auto_layout` / `apply_auto_layout`：预览或应用拓扑布局；apply 输入含可选 `session_id`，返回 typed preview 与真实事务结果；
- `preview_deterministic_drafting` / `apply_deterministic_drafting`：预览或应用确定性整理；apply 输入含可选 `session_id`，返回 typed preview 与真实事务结果；
- `get_scene_summary`；
- `get_document`；
- `get_document_history`；
- `list_symbols`；
- `get_agent_transaction_schema`；
- `compile_agent_transaction`；
- `apply_agent_transaction`：输入显式包含必需的 `session_id / approval_id`，返回 typed assessment 与真实事务结果；精确 intent 审批后才可提交；
- `get_transaction_schema`；
- `analyze_transaction`；
- `validate_transaction`；
- `apply_transaction_v2`：输入显式包含必需的 `session_id / approval_id`，返回真实 `TransactionResult`；精确 intent 审批后才可提交；
- `apply_transaction`：旧字符串接口。

### 自然语言高层出图与改图

外部 Agent 不需要先构造低层事务。`draw_text_plan` 与 `edit_text_plan` 使用和 REST 相同的请求、响应模型与 governed writer，输入外层为 `document_id`，内层 `request` 携带句子、provider 配置与 `dry_run`：

```json
{
  "document_id": "doc_xxx",
  "request": {
    "sentence": "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，把 V-101 接到 P-101",
    "dry_run": true
  }
}
```

1. `dry_run=true` 返回 DiagramSpec、需求账本、semantic diff 与布局身份，不写工程 revision；部分内容、端口歧义与不支持语义会明确标记，不能当成完成。
2. 正式准备时设置 `dry_run=false`。返回 `approval_id` 与精确 `approval_intent`，此时尚未写图；由人工审查后通过既有 approval 工作流决定是否批准。
3. 批准后再次调用同一工具，原样传回 `approval_id` 和 `approval_intent`。提交只重建并应用已批准事务，不重新规划；重放、篡改、stale revision 或语义源漂移会被拒绝。
4. `edit_text_plan` 还必须携带调用方已读版本的 `expected_revision` 与 `base_spec_digest`；这两个值可取自上一次提交结果。重连或新建 MCP 进程后先调用 `get_nl_source`，从同一当前源读取它们；`available=false` 时不能拿历史行或猜测值冒充当前源。

需求账本中的 `kind="loop"` 对账 `DiagramSpec.required_loops`：按声明顺序检查相邻连接及最后一个节点回到第一个节点的闭合边。全部真实存在时为 `fulfilled / loop_closed`，缺边时为 `undelivered / loop_not_closed`，定义无效时为 `loop_definition_invalid`；`object_ids` 和 `evidence.connection_ids` 给出实际匹配的连接，`missing_edges` 明确指出缺少的回路。仅有前向链不构成闭环，部分结果不能提交。

`kind="utility"` 对账已声明的双向 utility 服务：只有设备图例同时具有 in/out utility 端口且 spec 至少使用其中一个时才生成要求，不为无关设备强加公用工程连接。完整链路是 `off_page_connector_in → utility_in → 设备 → utility_out → off_page_connector_out`。回执列出 required/connected/missing port IDs、真实连接与边界、介质及错误明细；`utility_incomplete`、`utility_boundary_invalid`、`utility_medium_missing`、`utility_medium_invalid` 均为非完成状态，全部满足才是 `fulfilled / utility_connected`。

`compile_agent_transaction` 和 `apply_agent_transaction` 的 `assessment.requirements` 使用同一 typed `RequirementLedgerEntry`。对每个 `instrument_tap`，编译器在最终内存文档上生成 `kind="connection_degree"` 回执，要求 junction 恰好有三条真实 `node` 端点连接；`object_ids` 和 `evidence.connection_ids` 只包含实际碰到该 junction 的连接，不包含根阀到仪表的后段。满足时为 `connection_degree_satisfied`，减少或其他数量时为 `connection_degree_mismatch`，assessment 无效且事务不能提交。`instrument_tap` 输出本地指示仪（PI/TI/FI）且只有 `process` 连接；模型显式传入的 pressure/temperature/flow transmitter 图例会按测量类型归一化为对应指示仪，不能产生右侧信号线或悬空 signal 端口。

`kind="system_boundary"` 在最终文档上按 flow direction 遍历 process-compatible、非仪表连接。每个 OPC IN 必须能到达某个 OPC OUT，每个 OPC OUT 也必须能从某个 OPC IN 到达；独立单边 IN/OUT 只核验其真实进出连接。直接边界缺失返回 `system_boundary_invalid`，两端各接在互不连通的工艺链上返回 `system_boundary_incomplete`，路径完整才是 `system_boundary_connected`。utility-only OPC 不会被误报为主工艺断链。`paths` 给出每个 IN 实际到达的 OUT 和连接证据，失败时 assessment 无效且不写 revision。

语义编译还会对最终内存文档运行 canonical validation，将选定的 critical endpoint、图例与 IR identity、`TAG_DUPLICATE` 等问题转换为 `operation="validation"` 的 `AgentOperationIssue`。`available_values.element_ids` 给出相关对象；assessment 无效且不能提交，MCP compile 返回相同 stable code。该检查与 canonical read-only validation 共用规则，不另写一套重复位号或端点判定。显式 `SafeDeleteElementOperation(connection_policy="detach")` 仍是既有操作契约；普通 validation 继续报告悬空端点，但不把它擅自改成另一项写路径禁令。

跨图 OPC 复用 `project_index` 的配对规则，基于候选文档和直接引用的实时对端文档计算，不读取陈旧缓存，也不让无关图纸的既有问题阻塞本图。空 target 返回 `IR_OPC_TARGET_MISSING`；目标图纸不存在返回 `IR_CROSS_DOC_TARGET_MISSING`；缺少反向对端或方向不符返回 `IR_CROSS_DOC_UNRESOLVED`；无法唯一配对返回 `IR_CROSS_DOC_AMBIGUOUS`。这些结果均带 `object_ids / element_ids / target_document_ids / connection_ids`，assessment 无效且不写 revision。合法配对使用相反方向及双向 `target_document_id`；同向多个候选无法靠空标签区分时，为对应两端声明相同且唯一的 `properties.connection_id`，不能用猜测或伪造位号代替显式身份。既有 service-convention 匹配仍按项目规则单独标记。

设备表、管线表和仪表索引继续由 `GET /api/v2/documents/{document_id}/engineering-report` 及其 CSV 投影提供。每行的 `engineering_id / identity_basis` 与工程图谱、项目对象查询使用同一身份，按真实 element ID 映射而不是从 tag 反推；因此重复位号不会错链，改名不会改变声明身份。管线 `element_id` 是单段图元，`engineering_id` 可对应多段聚合管线。报表仍绑定源文档 revision，且生成过程不写工程状态。

图例升级使用目录中显式声明的 `metadata.migrations`：`list_symbols` 返回旧 key（`from`）与端口映射，`SymbolRegistry.migration_for(old_key)` 可查询对应的 `to_key / port_mapping`，Agent 提示目录也包含这些信息。迁移不是旧 key 的隐式别名；应把声明传入既有 `replace_symbol`，由语义编译核验已连接端口、保留连接 ID 和属性，再走原有审批与提交。来源冲突、无效声明或未知目标端口在目录加载时拒绝；没有声明的历史 key 不得按相似名称或外形猜测替换。

工程图与 `ProjectIndexEntry` 均携带 `symbol_registry_fingerprint`。项目索引的 cheap freshness 同时比较 revision 与已存目录指纹，verified freshness 再核验文档 content hash 和 builder；目录变化即使 revision 不变也返回 `symbol_registry_changed`，`graph()` 或显式 rebuild 会重建。缺少该指纹的旧索引只能判 stale，不能冒充 verified_fresh；升级写入现有 `graph_json`，不需要数据库 schema 迁移，也不改变工程 revision。

项目规则通过 MCP `inspect_validation_profile` 查询：返回 `profile_id / profile_version / source / fingerprint / release_policy` 以及每条生效规则的 `enabled / severity / threshold / rule_source`。该工具无参数，不能从调用方关闭规则、修改阈值或发放 waiver；profile 仍由服务端文件解析。`validate_document` 的结果另外绑定文档 revision、规则包和图例目录指纹及评估时刻，供生成前后的证据对账使用。

语义 + 图面双检查复用两个既有只读入口，不新建检查器：`get_drafting_report` 返回 `pid-agent.drafting-report` 及 typed gate/findings/ports/crossings/junctions/locks，覆盖 `DRAFT_TEXT_TEXT_OVERLAP`、`DRAFT_PIPE_THROUGH_EQUIPMENT`、`DRAFT_CROSSING_UNBRIDGED` 等问题；`validate_document` 同时运行 diagram-quality、EngineeringGraph 和工程报表，返回 `ANNOTATION_OVERLAP / ANNOTATION_OUT_OF_BOUNDS / PIPE_THROUGH_EQUIPMENT / UNBRIDGED_CROSSING` 及语义、端点、位号问题。Agent 应消费具体 issue code 和 element IDs，而不是只看总分或 SVG 外观。两个入口都不改变 revision；真实正例可达 `gate=100`、validation errors=0 和 drafting findings=0，缺陷负例会保留可定位问题供局部修复。

`resolve_agent_tool_approval` 是审批动作，接入方必须把它连接到真实人工审查，不应让 Agent 自行批准工程变更。测试或本地 mock 中的审批不构成正式工程批准。

### PDF / DXF 交付文件

`export_document` 的 `request.format` 选择 `pdf` 或 `dxf`，其余选项与既有 REST 导出一致。例如：

```json
{
  "document_id": "doc_xxx",
  "request": {
    "format": "dxf",
    "export_range": "content",
    "units": "mm",
    "scale": 1
  }
}
```

返回的 `content_base64` 是真实文件字节，调用方解码后自行决定是否保存；工具不接收输出路径，也不会写工程 revision。`revision`、`size_bytes`、`sha256` 和文件名用于核验身份，PDF 还携带页数/纸张/排版信息，DXF 携带实体数/图层数/单位/比例。REST 对应响应同时提供 `X-PID-Agent-Revision`，确保导出字节与源版本可共同核对。

### 项目 ZIP 包

`export_project_package` 用于多文档项目交付。调用方必须提供带时区的 `evaluation_as_of`，以及从当前项目状态读取的完整 `member_pins`（`document_id -> revision`）：

```json
{
  "project_id": "proj_xxx",
  "request": {
    "evaluation_as_of": "2026-11-13T12:00:00+08:00",
    "member_pins": {
      "doc_pid": 3,
      "doc_cable": 2
    }
  }
}
```

pins 必须恰好覆盖项目成员并等于当前 revision；成员、连接或 revision 在打包期间变化会稳定拒绝，不会生成半成品。MCP 在返回前还调用项目包的独立 verifier，结果携带 `content_base64`、pins、成员数、ZIP 字节数与 SHA-256。包内 readiness 是审查证据，不代表正式批准。

### Readback 验收

交付不能停在 HTTP 200 或文件下载：PDF 用 `pypdf` 或 `lit parse --no-ocr` 核对页数、可见文字、图号和隐藏内容过滤，再用 `pdftoppm` 光栅化检查图框、标题栏、文字和工程几何；DXF 用独立 `ezdxf` 读取并执行 audit，逐项核对实体、图层、线型、Unicode、坐标和 `PID_AGENT` XDATA；项目 ZIP 用 `verify_project_package` 核对成员、顺序、pins、readiness 和包内证据，另比对导出 revision/SHA-256。页数/实体超限、stale pins 或状态漂移必须拒绝，不能生成部分文件。临时 PDF/PNG/readback 文本只用于验收，完成后删除。

修改 MCP Server 配置或升级版本后，应重新连接 Agent 客户端，使客户端重新发现工具 schema。

### 模型可替换验收

`run_model_matrix` / `POST /api/v2/acceptance/model-matrix` 对每个候选模型先调用既有 `test_provider`，通过真实最小 completion 后才执行同一 corpus；若 preflight 失败，场景不会运行，也不会把模型列表响应冒充可生成。报告的 typed `minimum_completion` 记录生成方式、模型可用性、发现数量、耗时与消息，`accepted` 还要求至少 3 次重复、零失败、零 blocked 且所有场景通过。

同一矩阵覆盖新增连接、局部移动、替换、重连、删除和 replan，能附加 30～50 元素复杂整图及文字碰撞检查；既有 500 元素浏览器性能用例覆盖大图。报告不输出 API Key。本地替身可以证明候选间契约和 corpus 一致，但外部真实模型的正式资格必须在目标 provider 上另行验证，不能用 mock 通过代替真实模型能力结论。

## 诊断与最终体验反馈

语义规划日志记录：

- plan ID 和 parent plan ID；
- repair attempt；
- semantic 和 compiled operation 类型；
- compile/validate stage；
- issue code；
- 受影响元素；
- 模型、Base URL、超时和阶段耗时；
- 最终 apply revision。

API Key、Authorization、完整 Prompt、完整 context 和原始异常正文不会写入日志。

最终体验反馈建议包含：

- 页面显示的 request ID；
- 历史面板下载的诊断日志包；
- 使用的模型名称、任务说明和主观结果；
- 失败时看到的 issue code；
- 是否通过重规划收敛以及使用了几次 attempt。

## 后续知识库

设计理念、工艺说明和单位标准文件不应直接无限拼接进 prompt。后续将加入：

- 项目文件上传；
- 文本和表格提取；
- 分段与元数据；
- 基于当前任务的检索；
- 对引用段落的可追溯记录；
- 单位规则与图纸元素的关联检查。
