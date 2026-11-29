# 原生 P&ID 出图规则修复实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 在原生出图链路中保留设备名称、源图拓扑和简洁工程管线，不再依赖提示词补全。

**Architecture:** 以现有 `DiagramSpec → layout/materialization → governed transaction` 为唯一主链。`name+tag` 在材料化阶段生成；参考拓扑是带来源证据的只读数据，在 spec 完成后展开；路由在冻结几何上选最短合法正交路径，管线属性随连接进入文档与标注。

**Tech Stack:** Python、Pydantic、现有 SymbolRegistry、语义布局与事务、真实 TypeSafe 验收、SVG/DXF/浏览器。

**Spec:** `docs/superpowers/specs/2026-11-15-native-pid-drawing-design.md`

## Global Constraints

- 禁止 reset/覆盖既有未提交改动，禁止 commit/merge/push/deploy；后端使用 `PYTHONPATH=backend`。
- 不改冻结 benchmark/历史证据，不创建隐式别名或猜测迁移，不绕过审批、审计、revision 或人工正式批准边界。
- 不从坐标推断介质/流向/管线号。参考拓扑只使用源 SHA 已确认的设备、端口和源实体。
- 所有生产实现先写失败回归；不得为了让测试通过而删除负例、隐藏错误或伪造完成证据。
- 计划中的检查不执行 git commit；本任务由当前会话原生实现。

## Review Focus

- 只有 `name` 或 `name+tag` 时必须仍能标注，不得回到空 label；由 Task 1 的回归覆盖。
- 氧捕集床到粒子过滤器必须包含滞留盘管及源图中的调节阀，不得直连；由 Task 2 的参考拓扑回归覆盖。
- 缓冲罐 PT 必须通过真实 `tap_pt` 与 `process` 连接，不能仅画一个圆圈；由 Task 2 的附件/材料化回归覆盖。
- 高度不同的左右端口应优先单次正交转折，路径不得穿过其他设备；由 Task 3 的候选路径和实际画布回归覆盖。
- DN50 是直径，不是管线号；由 Task 2 的字段、SVG 和文档回归覆盖。未知属性仍须报告，不得编造。

---

### Task 1: 默认设备名称和位号

**Files:**
- Modify: `backend/agentcad/m7_layout_materialization.py`
- Test: `backend/tests/test_dwg_symbol_library.py`

**Interfaces:**
- Consumes: `SemanticLayoutPlan.engineering_entities` 和 `plan.node_symbols`，已有 `PlanEngineeringFact.name/tag`。
- Produces: `label_text_for(plan, node_id) -> str`，优先返回 `name + "\n" + tag`；只有名称时返回名称，名称缺省时使用图例名称，不能静默返回空字符串。

- [x] **Step 1: Write failing tests**

用真实 `dwg_gas_molecular_sieve_adsorption_bed_split` 验证完整中文名和 `MS-101` 都出现在标签，覆盖名称缺省回退与显式换行后实际文字包围盒。

- [x] **Step 2: Run tests to verify RED**

Run: `PYTHONPATH=backend python -m pytest -q backend/tests/test_dwg_symbol_library.py -k label`
Expected: 当前实现只返回 `MS-101`，失败。

- [x] **Step 3: Implement derived full-name labeling**

修改 `label_text_for`，保持现有 `wrap_annotation_lines` 与 `_label_box_matches_text` 共用测量规则；同步更新材料化/契约中“只取 tag”的说明，避免注释与新行为不一致。

- [x] **Step 4: Run tests to verify GREEN**

Run: `PYTHONPATH=backend python -m pytest -q backend/tests/test_dwg_symbol_library.py backend/tests/test_m7_layout_materialization.py`
Expected: 全部通过。

### Task 2: 源图参考拓扑、PT 与 DN 信息

**Files:**
- Create: `backend/agentcad/m7_reference_topology.py`
- Create: `backend/agentcad/data/gas_system_topology.json`
- Modify: `backend/agentcad/m7_text_planner.py`
- Modify: `backend/agentcad/m7_diagram_spec.py`
- Modify: `backend/agentcad/auto_layout_semantic.py`
- Modify: `backend/agentcad/m7_layout_materialization.py`
- Modify: `backend/agentcad/data/gas_system_symbols.json`
- Test: `backend/tests/test_reference_topology.py`

**Interfaces:**
- Consumes: 已完成 spec 中的实体 `symbol_key/name/system_id/tag`、连接源/目标 ID 与源图 SHA。
- Produces: `expand_reference_diagram(spec) -> tuple[DiagramSpec, list[str]]`，只读展开并返回证据说明；连接新增可选 `nominal_diameter`，PT 使用 `tap_pt/process` 附件。

- [x] **Step 1: Write failing tests**

构造局部 spec，要求原生展开包含滞留盘管、4 个 6Q1C15 阀、缓冲罐 PT 和 DN50；断言源 SHA、真实端口、附件、介质/管线号缺省不被伪造。

- [x] **Step 2: Run tests to verify RED**

Run: `PYTHONPATH=backend python -m pytest -q backend/tests/test_reference_topology.py`
Expected: 参考拓扑/字段不存在，失败。

- [x] **Step 3: Implement source-evidence expansion**

在 spec 完成后按只读源图边表展开；只为已知源图 key 展开，其他 key 不猜。新节点复用源名称与真实端口，生成标签标为本次生成而非原始位号。缓冲罐补真实 `tap_pt`，PT 用带 pressure 语义的现有圆形图例，不引入隐式别名。

- [x] **Step 4: Run tests to verify GREEN**

Run: `PYTHONPATH=backend python -m pytest -q backend/tests/test_reference_topology.py backend/tests/test_m7_layout_materialization.py backend/tests/test_m7_text_planner.py`
Expected: 全部通过。

### Task 3: 简洁正交路径与可见管线信息

**Files:**
- Modify: `backend/agentcad/auto_layout_geometry.py`
- Modify: `backend/agentcad/m7_layout_materialization.py`
- Modify: `backend/agentcad/m7_layout_contract.py`
- Modify: `backend/agentcad/auto_layout_semantic.py`
- Test: `backend/tests/test_reference_topology.py`

**Interfaces:**
- Consumes: Task 2 的连接和真实端口。
- Produces: 优先单次正交转折的合法候选，保留原有多折回退；DN 标签参与同一碰撞测量和 SVG/文档输出。

- [x] **Step 1: Write failing tests**

以 `MS-101.right -> OX-101.connection_2` 的真实高度差和节点边界验证：无穿越时采用一次正交转折，不是 Z 形；不可达时仍回退而不是穿设备。

- [x] **Step 2: Run tests to verify RED**

Run: `PYTHONPATH=backend python -m pytest -q backend/tests/test_reference_topology.py -k route`
Expected: 旧候选产生两次转折，失败。

- [x] **Step 3: Implement guarded direct-L candidate and diameter annotation**

只在源/目标端口为相对水平方向时优先尝试 direct-L。第一/末段仍遵守现有 served-node 进出规则，中途不穿其他节点。DN 标签按真实连接路径放置并纳入注释碰撞检查，更新布局/材料化版本和旧注释。

- [x] **Step 4: Run tests to verify GREEN**

Run: `PYTHONPATH=backend python -m pytest -q backend/tests/test_reference_topology.py backend/tests/test_m7_layout_materialization.py backend/tests/test_m7_step3_geometry.py backend/tests/test_m7_canvas_bounds.py`
Expected: 全部通过。

### Task 4: 真实场景验收、回归与交接

**Files:**
- Modify: `docs/m7-2-deterministic-layout.md`
- Modify: `docs/standard-symbol-library.md`
- Modify: `docs/symbol-schema.md`
- Modify: `HANDOFF.md`
- Modify: `REUSE_AND_PITFALL_LOG.md`

**Interfaces:**
- Consumes: Tasks 1-3 的全部结构化输出。
- Produces: 同一场景的可复核真实生成结果、验证报告、SVG、工程复核结论。

- [x] **Step 1: 原生场景复跑**

使用隔离数据库、真实 TypeSafe 和原自然语言，完成预览与本地测试审批。记录原生展开的设备、连接、附件和 DN 标签；不得手工补 spec 或修改句子的拓扑来制造通过。

- [x] **Step 2: 检查图元与工程证据**

核对完整设备名称/位号、滞留盘管、4 个阀、缓冲罐 PT、真实端口、单次正交路径、DN50 和无文字重叠；失败项必须保留，不得将 gate 分数当工程正确性。

- [x] **Step 3: 完整回归**

Run: `PYTHONPATH=backend python -m pytest -q`、`npm test && npm run build`、真实浏览器 E2E、shared 与图例 quality harness。若失败先分类修复，不用更新截图或阈值掩盖。

- [x] **Step 4: 更新交接与复用日志**

记录原生规则、真实结果、剩余工程属性/边界限制，以及本次“图面分数不能替代工程正确性”的验证结论。未调用真实 provider 的完整矩阵和正式工程批准仍不伪造。
