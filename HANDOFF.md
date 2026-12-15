# HANDOFF — E001-流程图引擎（P&ID-Agent）

> 渐进式交接入口（目标 `≤4 KB`）：每次延续本单元工作仅读本文件与 `REUSE_AND_PITFALL_LOG.md` 前 50 行速查表。2026-12-12 及更早全部历史轮次已一字不漏归档至 [`docs/archive/HANDOFF-history-through-2026-12-12.md`](docs/archive/HANDOFF-history-through-2026-12-12.md)。

## 当前状态（2026-12-16 —— DTTN 院标 V3 精修、1:100 厂房平面布置图与 Gemini 4 Carbon 顶层文档升级）

- **顶层规则与技能渐进式重构（已完成）**：对齐园区根章程与 `PROJECT_CHARTER.md`（P0-1..P0-10 零削弱），重写高信噪比 `AGENTS.md`（首轮最小加载、只读并行批处理、强制 PNG `read_file` 视觉闭环、现场隔离），新增规范指针 `GEMINI.md` 与工作区技能 `.agents/skills/dttn-cad-drawing/SKILL.md`，为 `REUSE_AND_PITFALL_LOG.md` 增设顶部高频红线速查表，并将 `HANDOFF.md` 从 `112 KB` 无损归档瘦身至 `≤4 KB`。
- **DTTN 院标 V3 四路并行演进（集成分支 `feat/dttn-v3-excellence`）**：在 `main@76ba4d9` 基线之上同步推进全库 144+ 图例精细重绘（双层线宽+白底遮罩）、`1:100` 闭合建筑轴网厂房设备平面布置图合成器（`plant_layout_composer.py`）、以及 PFD/P&ID 本图跨层窄旗标/腔内位号/法兰变径联锁微构件与毫秒级空间索引加速。
- **在线现场保护**：主仓 `data/pid-agent.db` 保持 **173 图 / schema v17 / integrity ok / 零写入**，本机 `8000` 服务未重启，远端未推送。

## 近期关键背景（2026-12-14 ~ 2026-12-15）

- **2026-12-15（`main@76ba4d9` 院标制图重构）**：落地 `cad_profile="dttn"` 物理毫米体系（集团名 **国家电投 SPIC**、单位名 **电投钍能**、英文标志 **DTTN**，全仓 0 旧院名禁词）；纯黑五级线宽（`0.75~0.20 mm`）、`2.5 mm` 主连次断跳空、`E-1` 双层套管、`H1` 伴热虚线、`Heiti SC` 字形探测根治 `□` 乱码；扩充 `A0–A4` 图框族、贴管旋转线号、`51×10 mm` 窄旗标分区 GPS（`/002.15L`）OPC 与 `78.9%~81.9%` 黄金占幅；增量登记 `CONNECTOR_COLLINEAR_OVERLAP`、`ANNOTATION_FOREIGN_HOST_PROXIMITY`、`SYMBOL_TEXT_OVERFLOW` 三项质量门禁。
- **2026-12-14（归档 SVG 视觉审查基线）**：查明正交跨线器漏检同轴正长度共段叠线及远移 OPC 标注错贴邻居宿主两类根因，确立“拓扑连通与图面共线分验 + 强制实渲目检”硬红线。

## 验证门禁与下一步

- **必过门禁**：① 全仓旧院名禁词与凭据扫描 0 命中；② `ruff check backend scripts`；③ 隔离库 `PID_AGENT_DATABASE_PATH=<tmp_db> pytest backend/tests -q --tb=short` 全绿（基线 **2874 passed / 0 failed**，M4/M5/M6/M7 冻结契约零回退）；④ 前端 `npm test`（**185 passed**）+ `npm run build` + 隔离端口 Web 画布 Playwright E2E；⑤ 全套实渲高清白底 PNG 逐张 `read_file` 肉眼终审。
- **下一步**：合流 V3 图例精修、`1:100` 厂房设备平面布置图与 PFD/P&ID 性能微雕分支，实渲尾气系统 V3 全套 6 幅院标工程图 + 图例总览 + Web 画布 E2E 并交独立终审；待 Owner 审阅确认后再决定是否合入 `main`、推送或重启 `8000` 服务。
