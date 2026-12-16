# HANDOFF — E001-流程图引擎（P&ID-Agent）

> 渐进式交接入口（严格 `≤4 KB`）：延续任务开工仅读本文件与 `REUSE_AND_PITFALL_LOG.md` 前 50 行速查表。2026-12-12 及更早全部历史轮次已无损原样归档至 [`docs/archive/HANDOFF-history-through-2026-12-12.md`](docs/archive/HANDOFF-history-through-2026-12-12.md)。

## 当前状态（2026-12-16 —— DTTN V3 + `1:100` 厂房设备平面布置图 Agent HTTP API 上线 `8000`）

- **`1:100` 厂房设备平面布置图官方 Agent HTTP API（`agent_plant_layout.py` / `api_semantic_agent.py` / `tool_registry.py` / `surface_contract.py`）**：
  1. `GET /api/v2/agent/plant-layout-guide`：发布 `e001-plant-layout/1` 契约、`PlantLayoutSpec` JSON Schema、`A1/A0` 图幅、19 项院标标题栏槽位、零 OPC/防伪规则与 `offgas_default` 预设。
  2. `POST /api/v2/agent/draw-plant-layout`（`AgentPlantLayoutRequest` `StrictModel`，`tool_name="agent_draw_plant_layout"`）：支持自定义 `spec` 或 `preset="offgas_default"`、`paper_size` / `title_block` / `general_notes` / `revisions` 覆盖，复用 19 槽位防伪校验并强制置空未绑定真实 `ToolApproval` 的 `revisions[].approved_by`；`dry_run=true` 返回 `200 OK` 零写库，`dry_run=false` 经 fail-closed `validate_plant_layout` 通过后单事务落库（`201 Created`），碰撞/越界/OPC/伪造签审均 `422` 拒写。
  3. `GET /api/v2/documents/{document_id}/agent/verified.svg?revision={revision}`：扩展支持 `agent_draw_plant_layout` 审计回放、规格重算一致性比对、确定性 `1:100` DTTN SVG 渲染与同款 `X-PID-Drawing-*` 校验响应头。
- **DTTN 院标 V3 核心基线**：
  1. **144 可见图例精修与缓存（`data/*.json` / `symbols.py`）**：重绘 59 项 DWG 粗糙图例、补齐白底遮罩与 `1.32/0.76 px` 双层线宽，引入 `SymbolRegistry` `blake2b` 缓存。
  2. **`1:100` 厂房设备平面布置图合成器（`plant_layout_composer.py`）**：`A1/A0` 闭合轴网、三道 `45°` 尺寸链、28 根 `600×600` 柱、双线辐射屏蔽墙/迷宫门、`3×3=9` 衰变箱物理投影、双线管廊穿墙套管与三合一附表（物理房间禁入 `OPC` fail-closed）。
  3. **PFD/P&ID 微构件与亚 80 ms 加速（`engineering_sheet_composer.py` / `diagram_quality.py` / `svg.py`）**：跨层分区接续窄旗标、白腔位号、法兰/大小头/`FO/FC`/联锁微表与空间桶预筛，双跑 SVG SHA-256 100% 一致。
  4. **顶层文档治理**：精炼 `AGENTS.md`、`GEMINI.md`、`.agents/skills/dttn-cad-drawing/SKILL.md` 与 `REUSE_AND_PITFALL_LOG.md` 速查表。
- **验证与部署**：全仓 0 旧院名禁词；`ruff check backend scripts` 全绿；隔离库后端全量 **`2958 passed / 0 failed`**（含新增 `test_api_plant_layout.py` 13 项）；隔离库 `verified.svg` 实渲白底 PNG 肉眼核验通过（轴网/墙柱/3×3 衰变箱/空白签审栏/零 `□` 乱码）。重启前备份 `data/backups/pid-agent-pre-plant-layout-api-20261216.db`（`PRAGMA integrity_check = ok`），平滑重启 `8000` 服务并只读核验全绿，现场库保持 **173 图 / integrity ok / 零写入**。

## 近期背景与下一步

- **近期基线**：2026-12-16 `main@e22d8bb` 上线 DTTN V3；2026-12-15 `main@76ba4d9` 完成 `cad_profile="dttn"` 五级纯黑线宽、`2.5 mm` 跳空与 `Heiti SC` 零乱码。
- **下一步**：支撑上游 `ai-design-harness` 通过 `/api/v2/agent/plant-layout-guide`、`draw-plant-layout` 与 `verified.svg` 端到端交付 `1:100` 院标厂房设备平面布置图。
