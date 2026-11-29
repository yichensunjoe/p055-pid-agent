# E001-流程图引擎（P&ID-Agent / AgentCAD）项目区彻底治理与「读图理解 → 工程级 CAD Harness 零微调出图」总实施方案

> **文档性质**：可执行总实施方案（供 Kimi Code 按阶段顺序执行与逐项验收）  
> **制定日期**：2026-11-29  
> **基准对话**：Kimi Code 会话 `session_169d75fc-9694-49c0-983a-44d98bd42927` + `reports/external-pid-corpus-cad-ai-landscape.md`  
> **最高约束**：`PROJECT_CHARTER.md`（P0-1 ~ P0-10 不可变核心）与 `AGENTS.md`（双写踩坑日志、双写 HANDOFF、验收门禁）  
> **目标路径**：`/Users/joe/ai/Astra/引擎区/E001-流程图引擎`（治理完成后成为唯一 `main` 工作树）

---

## 0. 背景复盘、Charter §56 对齐与对 Kimi Code 原方案的架构评审

### 0.1 Owner 真实目标拆解

基于 `session_169d75fc-9694-49c0-983a-44d98bd42927` 对话与本轮要求，Owner 的目标由两个强耦合部分组成：

1. **先治本（Phase 0 · 项目区治理）**：把混乱的 4 个本地 worktree、4 个失效 `astra-paperclip-*` prunable worktree、46 个遗留分支、分散在不同目录的未提交高价值改动、2.2GB 未忽略语料全部治理干净；**所有能合并的有价值成果全部安全并入 `main`，该提交的提交，该 `git push origin main` 的推送**，保证单一真相源、不丢现场 147 张图纸数据、不断 DSH 启动入口。
2. **再攻坚（Phase 1–5 · 引擎能力跃升）**：围绕「**让引擎学会看懂/理解大量 P&ID 图纸 → 反哺底层 Harness，使 AI 在尽量少人工微调的前提下，直接输出可审查、可校验、可互操作、可进入真实交付流的工程级 CAD 图纸**」，打造闭环能力。

### 0.2 重大现状发现（Kimi Code 上一轮未看到的全局真相）

上一轮 Kimi Code 运行在主目录 `/Users/joe/ai/Astra/引擎区/E001-流程图引擎`，而该目录长期停留在**已严重分叉的旧分支 `m7-semantic-first-synthesis@e9e2966`**（相对 `main` **落后 55 个提交 / 分叉 106 个提交**）。因此 Kimi Code 没有看到另外三个同级 worktree 的真实资产：

| 工作树路径 | 当前分支 & HEAD | 真实状态与资产盘点 |
|---|---|---|
| `/Users/joe/ai/Astra/引擎区/E001-流程图引擎` | `m7-semantic-first-synthesis` (`e9e2966`) | **DSH 现场入口 + 147 张现场图纸库（`data/pid-agent.db`, `user_version=11`, 132MB）+ `.venv` + 2.2GB 外部语料**。缺少 M8–M13、M6-2B、DI-1 及 A0–D5！但有 **2 个必须移植的 DSH 线上生产提交**（`13a73ab` + `e9e2966`：`agent_drawing.py` / `agent_drawing_sheet.py` / `e001-flow-drawing/2`）、2026-10-24 AI-first 文档更新、2026-11-29 调研报告与 `SOURCES.md`，以及已退出的 OpenCAD WASM 代码（不应进 `main`）。当前还有 `pid-agent` 进程（8000 端口）挂载运行中。 |
| `/Users/joe/ai/Astra/引擎区/E001-流程图引擎-main` | `main` (`e7c001b`，超前 `origin/main@c469c0f` 2 笔) | 工作区干净。已包含完整的 **M8、M9、M10、M11、M12、M13、M6-2B（schema v17 治理化语义摄取全链）、DI-1**，外加 2 笔本地园区更名提交（`0510490`、`e7c001b`）。**本身从未包含 OpenCAD**（天生满足 D0）。 |
| `/Users/joe/ai/Astra/引擎区/E001-流程图引擎-m7-nl-remediation` | `m7-nl-remediation` (`8429ab0`，基于 `origin/main` 超前 8 笔) | **全项目真正最先进的核心代码宝库！** 除已提交的 8 笔（A0–A5 原子性/拒绝假完成/undo 语义源/selector remap/精确审批）外，**工作区还有 129 个已改文件（+10,715/-899 行）+ 25+ 新增文件未提交**，实际已完整闭环 `docs/tasks.md` 的 **A0–A6、B1–B5、C1–C6、D0–D5**（含 `m7_requirement_ledger.py`、`a6_completion.py`、59 类气路专用图例与源拓扑 `gas_system_symbols.json`/`gas_system_topology.json`、紧凑阀体比例、MCP 全量高层工具、`insert_inline_symbol`、双检查、Kimi K2.8 Preview `18/18` 三轮 `accepted=true` 矩阵、`kimi_cli_provider.py`；**后端 2156 passed、前端 185 passed、浏览器 88+1、shared 9/9 全绿**），但从未提交合并进 `main`！ |
| `/Users/joe/ai/Astra/引擎区/E001-流程图引擎-q1r` | `r51-handoff` (`5fa0cb4`) | 历史 docs 记账树（与 `m7-semantic-first-synthesis` 同源），内含 26 份 `reports/m8-* ~ m11-*` 历史 Gate 设计/证据文档未合入 `main`。 |
| `/private/var/folders/.../astra-paperclip-*`（4 个） | `astra-paperclip*` | 已失效的 `prunable` 临时 worktree，直接 `git worktree prune` + 删分支即可。 |

### 0.3 对 Kimi Code 原方案（`reports/external-pid-corpus-cad-ai-landscape.md` §4）的逐项评审与修正

| Kimi Code 原建议 | 架构评审结论 | 本方案的升级与修正 |
|---|---|---|
| **① 用 `digitize-pid-yolo`（500 图）微调符号检测器挂 `import-cad`（原排第 1）** | **优先级错位 + 存在严重域差陷阱**。实查 `digitize-pid-yolo/data.yaml`，其 32 类 **100% 是阀门/管件/小仪表**，**完全没有泵、容器、罐、换热器、塔、压缩机、管线拓扑与 OCR 文字**；且仅做框检测不能直接提升“少人工微调画工程图”。 | **降级到 Phase 5（与自研全品类语料混合训练）**；先用 `main` 已有的 **M6-2B 治理链（v17）** 优先打通 **DEXPI XML（Phase 2）** 与 **矢量 SVG（Phase 4）** 读图，再以 ArchCAD DPSS 双路架构接入光栅/扫描图（视觉检测 + 管线追踪/OCR）！ |
| **② 学 PIDQA 对引擎自产图纸自动出题，做“生成→读回→问答校验”闭环 judge（原排第 2）** | **高价值，但必须加上 Charter P0-5 / P0-10 防护墙**。不能把 VLM 问答置信度当成写入/放行权限，也不能代替确定性校验。 | **升级为 Phase 3 核心闭环**：从 `EngineeringGraph` 确定性生成四类 PIDQA 校验题，先跑 **100% 确定性 SVG/PDF/DXF 结构读回**，再跑 **可选 VLM 盲读探针**；将视觉读图歧义转化为 typed `VisualClarityFinding`，驱动 **只调排版不改语义** 的有界局部修复！ |
| **③ 与 `openpidl` 的 ISA 5.1 规则集对拍补全 validator（原排第 3）** | **事实核查发现夸大 + 存在许可证红线**。实读 `openpidl/openpid/dsl/validator.py`（仅 158 行），其实只有 **4 条基础规则**，而我们 `main` 的 `validation_rules.py` 已有 **38 条内置规则**；且 `openpidl` 为 **LGPL-3.0**（含 `LICENSE.GPL`），严禁复制代码！ | **保留方向、大幅抬升工程深度（Phase 1A）**：基于公开 ISA-5.1 / ISO-10628 / 工艺设计常识做 **100% Clean-Room 实现**，补齐真正缺失的工艺完整性/安全/仪表回路/流向一致/管线号格式规则，并以 `m4_invariance` 显式增量声明登记、由 project profile 可控。 |
| **④ 参考 `openpidl` 增加 DEXPI/Proteus XML 导出（原排第 4）** | **极高价值，且应升级为「双向（导出 + M6 治理摄取）」！** `openpidl/examples/pidl_repo_xmls/` 自带真实化工 DEXPI 参考图（XML+PDF 成对），双向打通后引擎立刻能“读真化工图 + 交付工业标准包”。 | **提前至 Phase 2（Clean-Room 实现）**：严禁抄 `openpidl` LGPL 代码，按公开 Proteus 4.1 / DEXPI 1.3 规范手写确定性导出器 + M6 受控导入适配器。 |
| **⑤ 学 ArchCAD 自建五模态矢量语料（原排第 5）** | **极其正确的长期护城河**。我们引擎天生产语义 IR + 矢量 SVG/DXF/DEXPI，零人工标注成本即可批量合成覆盖全部 130+ 符号的五模态对齐数据。 | **落地为 Phase 4C 语料工厂**，并新增 **Phase 4A「工程先验与标准接管模板蒸馏层」**（把 `gas_system_topology.json` 的成功范式泛化为可审查、模型无关的通用工艺 Hookup Prior 库）——这才是“引擎学会看图并反哺少人工微调画图”的最高杠杆！ |
| **（原方案完全遗漏）工作区收口 + 确定性制图“最后一公里”** | **最关键缺口**。不先把 `m7-nl-remediation` 合进 `main`、不把 `m7_layout_materialization` 与 `agent_drawing_sheet` 统一、不解决并行机组/顶部泄放/多段插阀/自动分幅/标注重叠，再多外部语料也无法让图纸“不用人调”。 | **作为 Phase 0（治理收口）+ Phase 1B（确定性制图最后一公里）最先落地！** |

### 0.4 Charter §56 强制七问回答

| Charter §56 核查项 | 本总方案回答 |
|---|---|
| **1. 当前距离 M9 最近的最大瓶颈是什么？** | ① 仓库真相源分裂（A0–D5 在未提交的 `m7-nl-remediation`，DSH 在落后的 `m7-semantic-first-synthesis`，`main` 缺这两块）；② 确定性制图与工程图幅“最后一公里”（标注重叠尾项、并行设备对称排布、泄放/回流支路、多段插阀、工程图幅/附表统一、自动分幅）；③ 缺少面向真实工业图纸（DEXPI/SVG/光栅）的 M6 读图反哺与“渲染读回问答”闭环，以及最终 C7 真实工程师试点。 |
| **2. 本次任务属于哪个 milestone？** | Phase 0 = **A0/仓库治理收口**；Phase 1 = **M3/M4/M8 确定性制图与工程校验增强**；Phase 2 = **M6-2C（DEXPI 治理摄取）+ M9 工业交付互操作**；Phase 3 = **M5/C3/C4/C6 Readback QA 闭环与基准升级**；Phase 4–5 = **M6-2C（SVG/光栅双路读图）与工程先验知识沉淀**。全部直指 **M9（Construction-grade Delivery Candidate）**。 |
| **3. 是否强化或削弱 P0？** | **全面强化 P0-1 ~ P0-10**：不新增绕过 `DocumentService.apply_transaction`（apply-v2）的写入通道；全部读图结果严格走 M6 八层链与人工确认；VLM 读回只产诊断 finding 不获写入/审批权；模型保持完全可替换；人工正式审批边界（IFC/AFC）零妥协。 |
| **4. 如何验证？** | 每阶段必须提供：**精确 git SHA + `ruff` + 后端全量 `pytest`（含正反例与故障注入）+ 前端单测/构建 + 真实后端 Playwright E2E + 真实导出件（SVG/PDF/DXF/DEXPI）独立 readback 检查 + 基准对比报告**。禁止以 API 200 或测试数代替场景验收。 |
| **5. 是否需要 migration？** | Phase 0 会将现场 `data/pid-agent.db` 从 **schema v11 平滑迁移至 `main` 既有 schema v17**（必须先全量备份并在副本上离线演练迁移校验！）。Phase 1–5 **默认不新增数据库 schema 版本**（复用既有 v17 M6 表、JSON metadata、versioned profile/catalog 文件）；若 Phase 5 确需新列，须单独过迁移设计与可回滚验证。 |
| **6. 是否影响 engineering data？** | Phase 0 保护全部 147 张现场图纸数据零丢失；Phase 1–5 任何对工程数据的写入都必须经过既有受控工具与原子事务，可完整 undo/rollback 且审计哈希链连续有效。 |
| **7. 是否增加或降低 release risk？** | **显著降低 release risk**：消除多分支漂移与误验旧代码风险，补齐工程规则、工业标准 DEXPI 互操作与可视化读回闭环，直接压缩人工返工与漏检风险。 |

---

## 1. Phase 0（P0 · 必须最先完成）：项目区彻底治理与单一真相源收口到 `main`

> **硬性前提**：在 Phase 0 全部验收通过并完成 `git push origin main` 之前，**严禁开始 Phase 1–5 任何优化开发**。

### 1.1 分支与工作树处置总账

| 对象 | 处置动作 | 理由与安全保障 |
|---|---|---|
| `m7-nl-remediation`（`E001-流程图引擎-m7-nl-remediation` 工作树） | **全量提交 → 合并 `main` → 快进/合入 `main`** | 含 8 笔已提交 + 129 个已改文件 + 25+ 新文件（A0–D5 完整成果，2156 测试通过）。排除 `.DS_Store`、`.learnings/`、`.freebuff/` 后按主题提交并入 `main`。 |
| `main`（`E001-流程图引擎-main` 工作树） | **接收 `m7-nl-remediation` + 移植 DSH 2 笔 + 调研/历史文档 → 推送 `origin/main` → 移回主目录 `E001-流程图引擎`** | `main` 仅超前 `origin/main` 2 笔园区更名文档提交（`0510490`、`e7c001b`），全链向后兼容，可干净快进推远端。 |
| `m7-semantic-first-synthesis`（主目录 `E001-流程图引擎`） | **精选移植 2 笔 DSH 生产代码（`13a73ab`、`e9e2966`）+ 26 份历史 `reports/` + AI-first 文档 + 调研报告 → 打本地归档标签 `archive/m7-semantic-first-synthesis-20261129` → 切到 `main` 后删除该本地分支** | **严禁把 `b8d0a4b..e3cf31d`（已退役的 OpenCAD WASM 实验与 `ocx_core.mjs` 548KB 二进制）和 `.workbuddy-ai/` 混入 `main`！** 归档 tag 保证零历史丢失。 |
| `r51-handoff`（`E001-流程图引擎-q1r` 工作树） | **确认其独有的 26 份 `reports/` 已随上项并入 `main` → 打本地标签 `archive/r51-handoff-20261129` → 删除 worktree 与本地分支** | 纯历史 docs 记账树，无代码改动。 |
| 4 个失效 `/private/var/folders/.../astra-paperclip-*` worktree 与 4 个 `astra-paperclip*` 分支 | `git worktree prune` + `git branch -D` 清理 | 均为临时已失效副本。 |
| 6 个已为 `main` 祖先的本地分支（`m5-coverage-replay`, `review/dxf-q1-repair`, `review/m7-nl-edit`, `review/m7-nl-surface`, `review/m7-q2-port-selectors`, `ui-polish-2026-08-19`） | `git branch -d` 删除 | 100% 已合入 `main`。 |
| 25 个已通过 GitHub PR #56–#90 squash 合入 `main` 的里程碑分支（`m8-*`, `m9-*`, `m10-*`, `m11-*`, `m12-*`, `m13-*`, `m6-2b-*`） | 核对 `git log main --grep='#<PR>'` 确认后 `git branch -D` 清理本地分支 | 远端及 `main` squash 历史已完整保留。 |
| 6 个历史备份/超旧实验分支（`agent/pid-standard-library-safety`, `agent/provider-canvas-upgrades`, `local-backup/sync-20260723-1530`, `backup-pre-m5-replay`, `backup/m7-pre-stitch-20260924`, `ws2-design-go`） | 均早于 2026-09-29 且已被后续 M5–M13 全面取代；仅在确认无唯一近期改动后 `git branch -D` 清理（其中 `backup*` 如保守可先打轻量本地 tag 或直接删，避免分支表污染） | 清理后本地 `git branch` 只留唯一 `* main`。 |
| **远端旧分支（`origin/*`）** | **默认仅执行 `git push origin main`，不未经 Owner 确认批量删除远端历史分支**；可在收口报告中列出可安全清理的远端已合并分支清单供 Owner 一键批准。 | 安全第一，防止误删远端审计引用。 |

### 1.2 Phase 0 精确分步执行清单（严格按顺序，不可跳步）

#### Step 0.1 — 停服务、全量备份现场数据库与创建安全锚点

1. 检查并优雅停止当前 8000 端口 `pid-agent` 进程（避免 SQLite WAL 未落盘或切换分支期间惰性 import 污染）：
   ```bash
   ps aux | grep pid-agent | grep -v grep
   # kill <PID> 后确认端口 8000 已释放
   lsof -i :8000 || true
   ```
2. 使用 SQLite 在线备份命令对现场 147 张图纸库做**不可变快照备份**（`data/` 已被 `.gitignore` 忽略），并记录指纹与计数：
   ```bash
   cd /Users/joe/ai/Astra/引擎区/E001-流程图引擎
   mkdir -p data/backups
   sqlite3 data/pid-agent.db ".backup 'data/backups/pid-agent-pre-main-v11-20261129.db'"
   shasum -a 256 data/pid-agent.db data/backups/pid-agent-pre-main-v11-20261129.db
   sqlite3 data/backups/pid-agent-pre-main-v11-20261129.db "PRAGMA user_version; PRAGMA integrity_check; SELECT COUNT(*) FROM documents;"
   ```
   - 预期输出：`user_version = 11`、`integrity_check = ok`、`documents = 147`。
3. 暂存主目录中需跨分支保留的未跟踪/改动文档到工作区外安全临时目录（避免任何切换误覆盖）：
   ```bash
   mkdir -p /tmp/e001-stage-20261129
   cp reports/external-pid-corpus-cad-ai-landscape.md /tmp/e001-stage-20261129/
   cp research_examples/external-pid-corpus/SOURCES.md /tmp/e001-stage-20261129/
   cp docs/superpowers/plans/2026-10-24-ai-first-opencad-retirement.md /tmp/e001-stage-20261129/
   cp docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md /tmp/e001-stage-20261129/
   cp README.md /tmp/e001-stage-20261129/README.m7.md
   cp docs/product-vision.md /tmp/e001-stage-20261129/product-vision.m7.md
   cp docs/architecture.md /tmp/e001-stage-20261129/architecture.m7.md
   cp HANDOFF.md /tmp/e001-stage-20261129/HANDOFF.m7.md
   cp REUSE_AND_PITFALL_LOG.md /tmp/e001-stage-20261129/REUSE.m7.md
   ```
4. 创建本地安全归档 tag（仅本地，不推远端）：
   ```bash
   git tag -f archive/m7-semantic-first-synthesis-20261129 e9e2966
   git tag -f archive/r51-handoff-20261129 5fa0cb4
   ```

#### Step 0.2 — 在 `E001-流程图引擎-m7-nl-remediation` 干净提交全部 A2–D5 成果并对齐 `main`

进入 `/Users/joe/ai/Astra/引擎区/E001-流程图引擎-m7-nl-remediation`：

1. 检查并清理杂项：确认**绝不** `git add` 任何 `.DS_Store`、`.learnings/`、`.freebuff/`。
2. 更新 `.gitignore`（一步到位把未来所有非入库资产隔离干净）：
   - 追加：
     ```gitignore
     # External research corpora (large binaries & nested git clones; keep SOURCES.md tracked)
     research_examples/external-pid-corpus/*
     !research_examples/external-pid-corpus/SOURCES.md

     # Local agent scratch / learning state
     .learnings/
     .superpowers/
     ```
3. 运行验证检查：`git diff --check`，`PYTHONPATH=backend /Users/joe/ai/Astra/引擎区/E001-流程图引擎/.venv/bin/python -m ruff check backend`。
4. 将未提交的 129 修改文件 + 25+ 新增文件分为 **3 个清晰语义提交**（便于日后 bisect 与审计）：
   - Commit 1：`feat(ai-first): land requirement ledger, A6 benchmark, MCP high-level tools, inline insertion & B1-B5/C1-C5`（核心后端 `backend/agentcad/`、`backend/tests/`、不含气路大 JSON 与模型矩阵报告）
   - Commit 2：`feat(symbols,c6): add 59-class gas-system symbol library, compact proportions & Kimi K2.8 C6 acceptance matrix`（`backend/agentcad/data/gas_system_*.json`、`kimi_cli_provider.py`、`test_dwg_symbol_library.py`、`test_kimi_cli_provider.py`、`reports/a6*`、`reports/kimi-k28-*`、`reports/model-matrix-kimi-k28-*`）
   - Commit 3：`feat(ui,docs): land D1-D5 review workspace, NL diff/checkpoint/recovery & Wave 1-3 docs`（`frontend/`、`docs/`、`HANDOFF.md`、`REUSE_AND_PITFALL_LOG.md`、`.gitignore`）
5. 在 `m7-nl-remediation` 上执行 `git merge main`（吸收 `main` 上 2 笔 Astra 园区更名提交 `0510490` & `e7c001b`），若 `AGENTS.md` 或 `REUSE_AND_PITFALL_LOG.md` 有 2 行冲突，保留最新「外包公司」路径与全部日志条目。
6. 确认 `git status --short` 完全干净！

#### Step 0.3 — 将 `m7-nl-remediation` 并入 `main`，并精确移植 DSH 外部制图与历史/调研文档

进入 `/Users/joe/ai/Astra/引擎区/E001-流程图引擎-main`（当前在 `main`）：

1. 快进合并 `m7-nl-remediation`：
   ```bash
   git merge --ff-only m7-nl-remediation
   ```
   （若非严格 FF，则使用 `git merge --no-ff m7-nl-remediation -m "merge: consolidate AI-first Wave 1-3 (A0-D5, gas symbols, Kimi C6) into main"`。）
2. **精确移植 DSH 外部结构化制图能力（`13a73ab` + `e9e2966`）**：
   - 目标：让 `main` 完整提供 `GET /api/v2/agent/drawing-guide`（`e001-flow-drawing/2`）、`POST /api/v2/agent/draw-spec`、`GET /api/v2/documents/{id}/agent/verified.svg?revision=N`。
   - 移植清单：
     - 新增：`backend/agentcad/agent_drawing.py`、`backend/agentcad/agent_drawing_sheet.py`、`backend/tests/test_agent_drawing.py`、`docs/agent-drawing-guide.md`（从 `archive/m7-semantic-first-synthesis-20261129` 取最终版本）。
     - 合并接线：`backend/agentcad/api_semantic_agent.py`、`backend/agentcad/service.py`、`backend/agentcad/surface_contract.py`、`backend/agentcad/tool_registry.py`、`backend/agentcad/svg.py`（`viewport_scale` 关键字参数）。
   - **必须规避的 3 个坑（写死检查）**：
     1. **`auto_layout_geometry.py` 切勿回退覆盖！** `m7-nl-remediation` 已经拥有升级后的 `deterministic-layout-rules/5`（水平相向端口对齐 + 碰撞守卫 + 仪表走廊）。先直接用 `main` 当前的 `auto_layout_geometry.py` 跑 `test_agent_drawing.py`；仅当单链水平直连断言未完全覆盖某个边界时，才在保留现有规则版本与 2156 测试全绿的前提下做最小增补！
     2. **五处同步闸门**：核验 `surface_contract.HTTP_SURFACE_BINDINGS`、`tool_registry.py`、`test_every_mutating_route_is_declared`、`test_harness_permissions.py`、`test_m7_layout_contract.py` 全通过。
     3. **`agent_drawing_sheet.py` 与新文本宽度/MaterializedLayout 兼容**：优先复用 `annotation_layout` 既有宽度测量函数（Unicode 15.0.0 W/F），避免再留第二套独立字符宽度公式。
   - 单独提交：`feat(agent-drawing): port DSH external structured drawing guide, sheet composer & verified SVG export`。
3. **补齐 26 份历史 Gate 报告 + 调研报告 + 统一文档**：
   - 从 `archive/m7-semantic-first-synthesis-20261129` 提取 26 份 `reports/m8-*`、`reports/m9-*`、`reports/m10-*`、`reports/m11-*`、`reports/q1-evidence/*`、`reports/gate-report-2026-09-24-nl-surface.txt` 和 `ws3b-rehearsal/*`（仅 24KB，保留审计证据链）。
   - 拷入 `/tmp/e001-stage-20261129/` 的：
     - `reports/external-pid-corpus-cad-ai-landscape.md`
     - `research_examples/external-pid-corpus/SOURCES.md`（**确认仅跟踪 `SOURCES.md`，`git status` 绝不能出现 2.2GB 的 `digitize-pid-yolo/`、`PIDQA/`、`wikimedia-commons/`、`openpidl/`、`Programmatic_PID/`！**）
     - `docs/superpowers/plans/2026-10-24-ai-first-opencad-retirement.md`
     - `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md`
   - 合并更新 `README.md`、`docs/product-vision.md`、`docs/architecture.md`（**特别注意**：`docs/architecture.md` 顶部必须**保留** `main` 已有的「现状对账（M6-2B/M10–M13）」声明块，只合并 AI-first 架构表述，切勿覆盖丢失！）。
   - 整合 `HANDOFF.md` 与 `REUSE_AND_PITFALL_LOG.md`：按时间倒序保留 `m7-nl-remediation` 的 2026-11-11~20 条目与 `m7-semantic-first-synthesis` 的 2026-11-19/20/21/29 条目，顶部补一条「2026-11-29 · Phase 0 项目区治理与单一 `main` 收口」。
   - 单独提交：`docs(governance): consolidate historical Gate reports, AI-first docs, external corpus survey & master plan`。

#### Step 0.4 — 清理冗余 Worktree 与分支，将主目录切回唯一 `main`

1. 清理失效 prunable worktree：
   ```bash
   cd /Users/joe/ai/Astra/引擎区/E001-流程图引擎
   git worktree prune -v
   ```
2. 移除 3 个多余同级 worktree 目录（移除前确认其内无未提交有用改动，且所有内容已提交进 `main`）：
   ```bash
   # 先确认三个目录 git status 干净（m7-nl-remediation 若有未跟踪的 .freebuff/.learnings 可按需删或保留备份）
   git worktree remove /Users/joe/ai/Astra/引擎区/E001-流程图引擎-main
   git worktree remove /Users/joe/ai/Astra/引擎区/E001-流程图引擎-q1r
   # m7-nl-remediation 如因未跟踪 .freebuff/.DS_Store 拒绝 remove，先确认 .freebuff 证据已不需要或转存 data/backups/ 后加 --force
   git worktree remove --force /Users/joe/ai/Astra/引擎区/E001-流程图引擎-m7-nl-remediation
   ```
3. 将主目录 `/Users/joe/ai/Astra/引擎区/E001-流程图引擎` 原地切到 `main`：
   ```bash
   cd /Users/joe/ai/Astra/引擎区/E001-流程图引擎
   # 清理旧分支工作树残留改动（所有有价值内容已在 Step 0.1/0.3 提交进 main 且打了 archive tag）
   git reset --hard HEAD
   rm -f out.dxf .coverage
   git checkout main
   ```
   - 检查确认：
     - `data/pid-agent.db`（132MB）与 `data/backups/pid-agent-pre-main-v11-20261129.db` 完好存在；
     - `research_examples/external-pid-corpus/`（2.2GB 语料）完好存在且被 `.gitignore` 忽略（仅 `SOURCES.md` 被 git 跟踪）；
     - `.venv/` 与 `frontend/node_modules/` 完好存在！
4. 清理全部已合并/失效本地分支，只保留唯一 `main`：
   ```bash
   # 先删 astra-paperclip* 4 个分支
   git branch -D astra-paperclip astra-paperclip-E001-流程图引擎-m7-nl-remediation astra-paperclip-E001-流程图引擎-main astra-paperclip-E001-流程图引擎-q1r
   # 删已合并/已收口的本地分支（逐一核对非 main 后清理）
   git for-each-ref --format='%(refname:short)' refs/heads | grep -v '^main$' | xargs -n 1 git branch -D
   ```
5. 核验 `.venv` 可编辑包映射：
   ```bash
   .venv/bin/python -c "import agentcad; print(agentcad.__file__)"
   # 必须精确指向 /Users/joe/ai/Astra/引擎区/E001-流程图引擎/backend/agentcad/__init__.py
   # 若不匹配则执行：.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
   ```

#### Step 0.5 — 现场数据库 v11 → v17 离线演练、全量验收门禁与推送 `origin/main`

1. **强制离线迁移演练（先演练、绝不直接拿原库赌）**：
   ```bash
   cp data/backups/pid-agent-pre-main-v11-20261129.db /tmp/test-e001-migrate-v17.db
   PYTHONPATH=backend .venv/bin/python - <<'PY'
   import sqlite3
   from pathlib import Path
   from agentcad.store import SQLiteDocumentStore
   from agentcad.audit import verify_audit_records

   db_path = Path("/tmp/test-e001-migrate-v17.db")
   store = SQLiteDocumentStore(db_path)
   docs = store.list_documents()
   print("Migrated docs:", len(docs))
   assert len(docs) == 147, f"Expected 147 docs, got {len(docs)}"
   conn = sqlite3.connect(db_path)
   uv = conn.execute("PRAGMA user_version").fetchone()[0]
   ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
   fk = conn.execute("PRAGMA foreign_key_check").fetchall()
   reg = conn.execute("SELECT COUNT(*) FROM documents_registry").fetchone()[0]
   print(f"user_version={uv}, integrity={ic}, fk_errors={len(fk)}, registry={reg}")
   assert uv == 17 and ic == "ok" and len(fk) == 0 and reg >= 147
   conn.close()
   print("OFFLINE v11->v17 MIGRATION DRY-RUN PASSED!")
   PY
   rm -f /tmp/test-e001-migrate-v17.db
   ```
   - **阻断条件**：如果离线演练出现任何迁移报错、外键失败或文档数不等于 147，**立即停止排查修复迁移逻辑，禁止动原库 `data/pid-agent.db`！**
2. **全量回归验收门禁**（记录精确 `git rev-parse HEAD`）：
   ```bash
   PYTHONPATH=backend .venv/bin/python -m ruff check backend
   PYTHONPATH=backend .venv/bin/python -m pytest backend/tests
   cd frontend && npm test && npm run build && npm run build:e2e && cd ..
   # 真实浏览器 E2E（使用隔离临时端口与临时数据库，绝不污染现场 147 图库）
   cd frontend && PID_AGENT_E2E_API_PORT=8011 PID_AGENT_E2E_WEB_PORT=4174 npx playwright test && cd ..
   ```
   - 预期门槛：ruff 0 error；后端 `~2160+ passed, 0 failed`（含 `test_agent_drawing.py`）；前端 `185 passed`；production + E2E build 全绿；Playwright E2E 全绿（允许既有 1 conditional skip）；`git diff --check` 干净。
3. **重启现场服务并验证 147 图库与 DSH 接口**：
   - 备份确认完好后，重启 `.venv/bin/pid-agent serve --host 127.0.0.1 --port 8000`（自动将 `data/pid-agent.db` 从 v11 升级至 v17）。
   - 验证：`curl -s http://127.0.0.1:8000/api/v2/documents | jq 'length'` == 147；`curl -s http://127.0.0.1:8000/api/v2/agent/drawing-guide | jq '.version'` == `"e001-flow-drawing/2"`；随机抽 1 张历史图导出 SVG 非空有效。
4. **推送 `origin/main` 并同步园区双账**：
   ```bash
   git status --short --branch   # 必须完全干净，且无 2.2GB 大文件在 git 历史中（检查 git count-objects -vH）
   git push origin main
   ```
   - 同步更新 `/Users/joe/ai/Astra/HANDOFF.md` 中 `E001-流程图引擎` 一行与 `/Users/joe/ai/Astra/踩坑日志.md`（记录多 worktree 漂移收口与 v11→v17 迁移演练经验）。

**Phase 0 完成定义（DoD）**：
- `ls /Users/joe/ai/Astra/引擎区/` 仅存在唯一的 `E001-流程图引擎`（无 `-main`、`-m7-nl-remediation`、`-q1r`）；
- `git worktree list` 仅 1 条（`E001-流程图引擎 [main]`）；
- `git branch` 仅 1 条（`* main`），`git status` 干净，且已同步至 `origin/main`；
- 全量测试绿，现场 147 张图 v17 运行正常，DSH 制图入口正常，2.2GB 语料留在本地研究目录且被 `.gitignore` 严格隔离。

---

## 2. 总体优化架构蓝图（Phase 1–5）：从“会画图”到“读图反哺 + 底层 Harness 零微调出工程级 CAD”

完成 Phase 0 收口后，系统已经具备极其坚实的底座（M0–M13 + M6-2B + DI-1 + A0–D5 + DSH 外部制图）。接下来要打穿「**看懂真实图纸 → 沉淀工程知识 → 确定性制图零微调 → 视觉/结构双读回闭环 → 工业标准交付**」五段闭环：

```text
                ┌──────────────────────────────────────────────────────────┐
                │   外部图纸资产（只读研究原料 / 客户交付输入）              │
                │  DEXPI XML (P2) · 矢量 SVG/DXF (P4B) · 扫描图/PDF (P5)    │
                └───────────────────────────┬──────────────────────────────┘
                                            ▼
                   [ M6 治理化语义摄取（8 层链 · 人工确认 · 绝不直写）]
                                            │
                       ┌────────────────────┴────────────────────┐
                       ▼                                         ▼
        进入本系统可编辑语义图纸                    离线知识蒸馏（Phase 4A）
        (apply_v2_transaction)                 → 版本化 Hookup 先验与比例模板
                                                  （模型无关，全模型共享！）
                                                                 │
┌────────────────────────────────────────────────────────────────┘
▼
[ 工艺输入 / 自然语言 / 设备表 / 外部 Agent Spec ]
   │
   ▼  Phase 1A/1B + 4A：工程先验增强规划 + 统一 Engineering Sheet Composer
      （并行机组对称排布 · 泄放/回流支路 · 多段插阀 · 自动分幅 · A3/A2 标准图幅与附表）
   │
   ▼  Phase 1A：扩展确定性工程校验（38 条既有 + ISA-5.1/工艺安全/流向/管线号规则包）
   │
   ▼  Phase 3：PIDQA 式「生成 → 双层 Readback 问答核验 → 定向局部修复」闭环
      ├─ Layer 1（100% 确定性）：SVG/PDF/DXF 独立解析回答 Counting/Spatial/Connection/Value 题
      └─ Layer 2（可选 VLM 盲读）：仅看 PNG 回答同题 → 找“画对但看不清”的视觉歧义
            │ 仅生成诊断 finding，绝无写权限
            ▼
      有界局部排版修复（调间距/避让/桥接/分幅，绝不改工程语义、绝不整图重画）
   │
   ▼  Phase 2 & C5：工业级交付包导出 + Readback 自检
      PDF（可打印 A3/A2）+ DXF（ezdxf audit）+ DEXPI/Proteus 4.1 XML（AVEVA/Hexagon 互通）+ 设备/管线/仪表清单
```

---

## 3. Phase 1（P0 · 确定性制图“最后一公里”与工程规则补强 — 直接消灭人工微调）

> **核心目标**：让 AI 产出的图纸在进入人工审查前，**不需要工程师手工挪设备、修文字压线、补图框附表、修明显工艺漏项**。  
> **对应轨道**：Charter M3/M4/M8 · Tasks B3/B4/C2/C3。  
> **许可证红线**：**严禁复制 `openpidl`（LGPL-3.0）任何源码**，全部 Clean-Room 原创编写。

### 3.1 Phase 1A — Clean-Room ISA-5.1 & 工艺工程校验规则包

**现状**：`backend/agentcad/validation_rules.py` 已有 38 条规则（`diagram-quality` 16 + `engineering-graph` 10 + `engineering-report` 12），但对**工艺工程常识与 ISA-5.1 仪表标准**覆盖尚浅。

**具体改动**：
1. 在 `backend/agentcad/validation_rules.py` 新增规则族 `PROCESS_ENGINEERING_RULES`（validator_id = `"process-engineering"`），严格遵循 `m4_invariance.py` 显式增量声明机制，**不改动任何既有 38 条规则的默认 severity 与历史冻结基线**：
   - `process-engineering.ISA_INSTRUMENT_TAG_FORMAT`（默认 `warning`，支持项目 profile 自定义正则或升为 `error`）：校核仪表位号符合 ISA-5.1 首字母（测量变量 `P/T/F/L/A/S/V/X/Z/H/E/I/K`）+ 功能字母（`I/T/C/R/S/A/E/V/Y/G/H/L`）+ 回路号格式。
   - `process-engineering.INSTRUMENT_LOOP_INCONSISTENT`（默认 `warning`）：同一 `loop_id` 或共享数字回路号的变送器/控制器/控制阀，其测量变量首字母不一致（如 `PT-101` 连到 `FCV-101`）则报错。
   - `process-engineering.VESSEL_MISSING_PRESSURE_INSTRUMENT`（默认 `info`，严格项目 profile 可升 `warning`）：承压容器/分离罐/缓冲罐（`vessel`/`separator_vessel`/`drum`/`tank` 类）若既无直连也无相邻支管压力测点（`PI/PT/PG/PS`），输出工程建议。
   - `process-engineering.VESSEL_MISSING_RELIEF_PROTECTION`（默认 `info`，strict profile 升 `warning`）：承压容器无安全阀/泄压阀/爆破片（`PSV/PRV/PSE/RD`）保护路径时提示。
   - `process-engineering.PUMP_DISCHARGE_MISSING_CHECK_VALVE`（默认 `info`，strict profile 升 `warning`）：泵出口工艺管线上无止回阀（`check_valve`）时提示倒流风险。
   - `process-engineering.CHECK_VALVE_FLOW_CONFLICT`（默认 `error`）：止回阀/单向阀端口朝向与所在线路 `flow_direction` 相反时直接硬报错（三层联合校验：端口 direction + connector flow_direction + 图形尖端方向）。
   - `process-engineering.LINE_NUMBER_FORMAT_INVALID`（默认 `info`，项目 profile 配置 pattern 时升 `warning`/`error`）：校核非空 `line_number` 符合项目管线号规范（如 `DN50-PG-1001-CS` 或项目自定义格式）。
2. 新增 `backend/agentcad/process_validation.py` 实现上述纯函数校验器，接入 `validation_engine.py` 适配器链，确保 REST / MCP / CLI / UI 四面返回**同一 canonical payload**，且 `inspect_validation_profile` 自动展示新规则与更新后的规则包指纹。
3. **测试验收**：`backend/tests/test_process_validation.py` 覆盖每条规则的正例、负例、profile severity 覆盖、waiver 标注（不删 finding）、以及既有 `test_m4_invariance.py` 全部通过。

### 3.2 Phase 1B — 确定性版面、走线与统一工程图幅（零微调核心攻坚）

**现状痛点**：
1. 局部 `replace` 场景仍偶发 `ANNOTATION_OVERLAP`（Kimi C6 第 3 轮 94 分非阻断警告）；
2. `m7_layout_materialization.py`（主 NL 出图）与 `agent_drawing_sheet.py`（DSH 外部出图）分属两套图幅/标注编排逻辑；
3. 尚未闭合的制图几何硬骨头：并行机组对称排布（如 `P-101A/B` 备用泵 + 公共吸入/排出汇管）、顶部泄放/回流支路走线（历史遗留 G4）、`insert_inline_symbol` 仅限单段直线（B4 限制）、超密图纸缺乏自动分幅建议。

**具体改动**：
1. **消灭局部 `replace` 标注重叠尾项**：
   - 检查 `backend/agentcad/annotation_layout.py` 与 `backend/agentcad/drafting_engine.py` 在 `replace_symbol` 后标注边界重算：当替换后符号尺寸变化或标签变长时，局部重选无碰撞候选位（优先上下左右 8 方位 + 短引线，确保零重叠、不越界、不影响未触及元素）。
   - 在 `backend/tests/test_model_acceptance.py` 与 `test_annotation_layout.py` 补 RED→GREEN 回归，要求 Kimi C6 `replace` 场景零 `ANNOTATION_OVERLAP`（质量分 ≥ 98）。
2. **统一 Engineering Sheet Composer（`backend/agentcad/engineering_sheet_composer.py`）**：
   - 将 `agent_drawing_sheet.py` 的「标题、图例、OPC 接口去向表、L01/L02 管线说明」与标准工程制图图幅（A3/A2 图框、分区分格 A-D/1-6、右下角标准化标题栏：项目名/图名/图号/版次/编制-校核-审核-批准签审槽位 [签审槽位留空或绑定真实审批记录，AI 严禁伪造签字！]）统一封装为确定性渲染/组合模块。
   - **同时支持两种消费模式**：
     - 画布内编辑层（保持元素可独立点选、撤销、重排）；
     - 导出/外部交付图幅层（`export_svg` / `pdf_export` / `dxf_export` / `verified.svg` 共用同一布局规则与 Unicode 15.0.0 宽度测量，彻底消除画布、SVG、PDF、DXF 四处文字偏差）。
   - `agent_drawing_sheet.py` 重构为调用 `engineering_sheet_composer.py` 的薄封装，保证 `test_agent_drawing.py` 与 DSH `e001-flow-drawing/2` 契约 100% 兼容。
3. **升级确定性宏观布局与走线（`LAYOUT_RULES_VERSION` 按契约升版至 `deterministic-layout-rules/7`，同步更新版本声明测试）**：
   - **分层走廊（Lane-Based Macro Layout）**：将画布明确划分为 4 条确定性功能带：顶部泄放/火炬与回流带（Relief/Recycle Band）→ 上侧仪表与控制带（Instrument Band）→ 中部主工艺设备脊柱带（Main Process Spine，严格左→右对齐端口中心线）→ 底部公用工程与排液带（Utility/Drain Band）。
   - **并行机组对称识别**：在 `auto_layout_semantic.py` / `auto_layout_geometry.py` 识别共享同源汇管与同目标汇管的并联同类设备（如 `P-101A` / `P-101B`、`F-101A/B`），自动做垂直等距对称排布与正交汇管对齐，杜绝并联支路互相缠绕。
   - **闭合 G4（顶部竖直泄放支路与回流回路走线）**：给承压容器顶部 `relief` / `vent` 端口与回流边（目标 rank ≤ 源 rank 的回环边）提供专用顶部正交走廊，保证不穿越设备本体、清晰区分桥接跨线与真实 T-junction。
   - **升级 B4 `insert_inline_symbol`**：在 `backend/agentcad/semantic_compiler_engine.py` 扩展支持多段正交折线——自动挑选长度充足且无障碍的主水平/竖直段居中插入，拆分为两段合法正交连接，仍保证过短/斜线/锁定/有碰撞时 fail-closed 且零写入。
   - **自动密度评估与多幅分幅规划器（`backend/agentcad/sheet_pagination.py`）**：当单张 `DiagramSpec` 节点数、连接密度或无碰撞标注可行性超过可读阈值时，提供确定性的子系统/割边分幅建议（自动配对生成对称的 `OPC OUT` ↔ `OPC IN` 编号与跨页去向），既可供 Agent 调用，也可在 preview 回执中提示。
4. **全量图例原生比例规范核查**：
   - 审核 `backend/agentcad/data/standard_symbols.json` 中阀门/管件与主设备尺寸比例（借鉴 `gas_system_symbols.json` 成功的「主设备最长边 120 / 阀体最长边 60 / 仪表圆直径 44」规范），在不破坏已有历史文档几何兼容性的前提下，为新出图建立统一比例规范（旧图例通过 `metadata.migrations` 治理，绝不静默破坏旧图）。

**Phase 1 验收门禁**：
- `ruff` + 后端全量 `pytest` 全绿；
- 新增并行泵组、顶部泄放支路（G4）、多段折线插阀、复杂 30+ 元素自动分幅、统一 A3 工程图幅 5 个端到端场景测试；
- 所有场景 `diagram-quality` ≥ 97、`NODE_OVERLAP=0`、`PIPE_THROUGH_EQUIPMENT=0`、`ANNOTATION_OVERLAP=0`、`ANNOTATION_OUT_OF_BOUNDS=0`，导出 PDF/DXF/SVG 肉眼核验与自动化 readback 均无裁切/压字。

---

## 4. Phase 2（P0/P1 · 行业标准双向互操作：Clean-Room DEXPI / Proteus XML 导出与 M6 受控摄取）

> **核心目标**：① 让引擎输出进入真实化工工程生态（AVEVA / Hexagon Smart P&ID / AutoCAD Plant 3D），成为真正的工业级交付物；② 让引擎通过 M6 治理链直接“读懂”真实化工 DEXPI P&ID 参考图纸，形成真工程语义语料与重绘对照基准。  
> **合规红线**：`research_examples/external-pid-corpus/openpidl/` 为 **LGPL-3.0**，仅允许查阅其公开测试样例格式与领域术语映射概念，**严禁复制或改写其任何 Python 源码**；本阶段全部代码基于公开 DEXPI 1.3 / Proteus Schema 4.1 规范 **100% Clean-Room 实现**。

### 4.1 Phase 2A — Clean-Room DEXPI / Proteus 4.1 XML 确定性导出

1. **新建模块**：
   - `backend/agentcad/dexpi_mapping.py`：定义 `agentcad` `EngineeringGraph` / `SymbolRegistry` 类别与 DEXPI 1.3 RDL 类的确定性双向静态映射表（`Equipment` / `Nozzle` / `PipingNetworkSystem` / `PipingNetworkSegment` / `PipingComponent` / `ProcessInstrumentationFunction` / `SignalConveyingFunction` / `OffPageConnector`，未匹配类别显式落为 `CustomEquipment` / `CustomPipingComponent` 并带 `GenericAttributes` provenance，绝不静默丢弃）。
   - `backend/agentcad/dexpi_export.py`：确定性 XML 生成器（使用 Python 标准库 `xml.etree.ElementTree` 或 `lxml`，固定属性顺序、稳定 ID、规范化浮点精度、含 `PlantInformation` provenance：`OriginatingSystem="P&ID-Agent"`、`SchemaVersion="4.1.0"`、source `document_id`、`revision`、`content_hash`；同文档双新进程导出必须 **byte-for-byte 完全一致**）。
2. **接入受控只读导出面**：
   - `backend/agentcad/api_export.py`：新增只读端点 `GET /api/v2/documents/{document_id}/export.dexpi.xml`（返回 `application/xml` + `X-PID-Agent-Revision` + `X-PID-Agent-Export-Sha256`，只读零审计）。
   - `backend/agentcad/export_surface_models.py` & `mcp_server.py`：`export_document` 的 `format` 枚举扩展支持 `"dexpi_xml"`（复用同一导出函数，返回 base64、revision、SHA-256 与对象计数摘要）。
   - `backend/agentcad/project_package.py`（可选参数，默认向后兼容不破坏 M12 冻结字节契约！）：支持可选导出 DEXPI 附件或独立 CLI 命令 `pid-agent export-dexpi`。
3. **Readback 验证器**：`verify_dexpi_xml(xml_bytes, source_graph)` 独立重新解析导出的 XML，核对设备集合、位号、管线连接拓扑、仪表归属与源 `EngineeringGraph` 100% 无损一致。

### 4.2 Phase 2B — DEXPI / Proteus XML 的 M6 治理化语义摄取适配器

1. **新建模块**：`backend/agentcad/m6_dexpi_adapter.py`
   - **严格遵守 M6 八层契约（`m6_ingestion_contract.py`）**：
     - Layer 1 `imported_artifact`：解析 Proteus XML（XML 实体安全防护：禁用外部实体 XXE！），记录文件 SHA-256、schema version 与原始几何投影为只读导入文档。
     - Layer 2 `source_region`：为每个 XML `Equipment` / `PipingComponent` / `ProcessInstrumentationFunction` / `PipingNetworkSegment` 生成稳定 `m6reg_` 区域（含 `geometry_selector` + XML element ID 引用 + `text_spans`）。
     - Layer 3 `semantic_candidate`：由 `producer="deterministic_rule_engine"` 产出 `symbol_class`、`equipment_tag`、`connection_relationship`、`annotation_role` 或 `unresolved`（遇到未知 DEXPI 类或缺失连接点时 fail-closed 记为 `unresolved` 并说明原因，绝不猜测！），通过既有 `store.file_semantic_candidates(...)` 原子入库，状态恒为 `proposed`（`AUTO_ACCEPT_WHITELIST` 保持空，**人工确认前绝不能越界写入工程模型**）。
     - Layer 4–8：完全复用既有 M6-2B `m6_review_service.py` + `m6_apply_runtime.py` + `apply_v2_transaction`（含冲突检测与补偿回滚）！
2. **用真实化工 DEXPI 参考图跑通“读图 → 确认 → 重建语义图 → 自动出图 → 导出”全链**：
   - 使用 `research_examples/external-pid-corpus/openpidl/examples/pidl_repo_xmls/` 中的真实化工 DEXPI XML（如 `C01V01-HEX.EX02.xml`、`C02V01-AVV.EX01.xml`、`C03V01-SAG.EX01.xml`——仅在离线评测脚本中使用，绝不混入 golden corpus）验证：
     - 解析覆盖率（已识别设备/阀门/管线/仪表占比 + `unresolved` 显式清单）；
     - 经人工/测试审核确认后通过 `apply_v2_transaction` 重建结构化图纸；
     - 再经我们的确定性引擎重新布局并导出 SVG / PDF / DXF / DEXPI XML，与原 DEXPI 拓扑做图同构/边覆盖率对拍！

**Phase 2 验收门禁**：
- `backend/tests/test_dexpi_export.py`（双进程 byte parity + XML schema 结构 + 往返一致性 + REST/MCP 一致性 + XXE 拒绝）；
- `backend/tests/test_m6_dexpi_adapter.py`（M6 合同守卫全绿、零未授权写入、unknown class fail-closed 为 `unresolved`、confirm→apply→revert 完整闭环）；
- 产出 `reports/dexpi-roundtrip-eval.json`（真实 DEXPI 参考图的解析覆盖率与拓扑重建保真度报告）。

---

## 5. Phase 3（P1 · PIDQA + ArchCAD 启发：「生成 → 读回 → 问答核验 → 定向修复」闭环 Harness）

> **核心目标**：突破“数学校验通过但人眼看着别扭/读不懂”的天花板。把 PIDQA 的四类图纸理解问答转化为**引擎内置的自动读回验收裁判（Render-Readback QA Judge）**，驱动底层的有界局部排版修复循环，把「零人工微调通过率」变成可量化、可持续拉升的硬指标！  
> **对应轨道**：Charter §7/§24 · Tasks C1/C3/C4/C6。

### 5.1 Phase 3A — 确定性图谱出题器（`backend/agentcad/pidqa_verifier.py`）

借鉴 `research_examples/external-pid-corpus/PIDQA/` 的 4 类成熟题型，**直接从已提交/暂存的 `EngineeringGraph` + `Document` 确定性生成带 Ground-Truth 的校验题集**（零 LLM 成本，100% 可复现）：

1. **`simple_counting`**：各类设备/阀门/仪表/OPC 精确数量（如「图中有几台泵、几个闸阀、几个本地压力指示仪？」）。
2. **`spatial_counting`**：特定节点相邻连接数 / 取压支路度数 / 某管线上的在线阀件数（如「连接在缓冲罐 V-101 上的直连管段/测点数量是多少？」）。
3. **`spatial_connections`**：端到端拓扑连通性与路径顺序（如「从 `OPC-IN-1` 到 `OPC-OUT-1` 依次经过哪些设备与阀门？」「`P-101A` 出口是否经止回阀连到 `E-101` 管程入口？」）。
4. **`value_tag_reading`**：位号、设备名称、管线号、管径（如 `DN50`）、介质、流向箭头与 OPC 去向文本精确匹配。

### 5.2 Phase 3B — 双层独立 Readback 验证器（Deterministic + Optional Blind VLM）

1. **Layer 1：确定性多格式结构 Readback（默认 100% 必跑，零外部依赖）**：
   - `backend/agentcad/readback_verifier.py`：
     - **SVG Readback**：独立解析导出 SVG XML，抽取所有可见 `<text>`/`<tspan>` 包围盒、路径端点、箭头方向多边形、画布 `viewBox` 边界，核验：
       - 每个 Ground-Truth 位号/设备名/管线号是否真实存在于渲染 SVG 文本中、字体大小 ≥ 可读下限、未被 `viewBox` 裁切、不与任何其他文本或符号主轮廓重叠；
       - 跨线桥接与真实 T-junction 视觉标记与拓扑一致。
     - **PDF Readback**：用 `pypdf` 抽文本 + `pdftoppm` 栅格化检查页面尺寸（A3/A2）、非空白区域、边缘留白、无乱码方块（中文 PingFang/Noto 字体完整嵌入）。
     - **DXF Readback**：用 `ezdxf` 独立 `audit()` + 遍历实体图层/文字/多段线，与 Ground-Truth 逐项核对。
2. **Layer 2：可选 Blind VLM 视觉读回探针（`backend/agentcad/visual_readback_judge.py`，模型可替换）**：
   - 仅将渲染出的高分辨率 PNG（如 150dpi，**绝不附带任何 JSON/IR/提示答案**）连同 Phase 3A 生成的 PIDQA 校验题发给配置的 Vision Model（支持任意 OpenAI-compatible / Kimi / 本地 VLM）。
   - 将 VLM 盲读答案与 Ground-Truth 逐题比对：
     - 若确定性 Layer 1 通过，但 VLM 盲读在某台设备/某段连接/某位号上连续答错，归类为 typed `VisualClarityFinding`：
       - `VISUAL_TAG_AMBIGUOUS`（标签离宿主太远或被邻近线干扰）
       - `VISUAL_CROSSING_CONFUSED`（交叉线过于密集，视觉上易误判为三通连接）
       - `VISUAL_VALVE_CROWDED`（相邻阀件间距太小导致视觉粘连）
       - `VISUAL_FLOW_DIRECTION_UNCLEAR`（流向箭头被文字或短线段遮挡）
       - `VISUAL_SHEET_OVERDENSE`（整页信息密度过高，建议触发自动分幅）
   - **Charter P0-5 / P0-10 硬锁（必须写死契约测试）**：
     - `VisualClarityFinding` 只是**诊断与排版触发信号**；
     - 严禁将 VLM 回答或置信度写入工程语义真相，严禁绕过确定性校验器，严禁自动触发审批或发布！

### 5.3 Phase 3C — Readback 驱动的有界局部修复循环 & 基准升级

1. **升级 `repair_orchestrator.py`**：
   - 支持消费 Layer 1/Layer 2 的视觉清晰度 finding，映射到**纯排版/无语义变更**的确定性修复动作（例如：局部拉大设备间距、切换标注候选方位或启用短引线、给高密跨线区重路由、或返回多幅分幅建议）；
   - 硬限制最大迭代轮次（默认 `max_visual_repairs = 2`），每轮必须验证：① 工程语义 `engineering_semantic_digest` 逐字节不变（证明没偷改工艺语义！）；② `diagram-quality` 分数不下降且目标 finding 减少；否则立即回滚该步并停止。
2. **升级 `reports/a6_completion_benchmark.py` 与 `model_acceptance.py`**：
   - 新增三大“工程级零微调”核心指标：
     - **`zero_touch_pass_rate`**：首稿或有界自动修复后，无需任何人工拖动/改字即通过「需求 100% 兑现 + 0 工程 error + 图面 ≥ 97 + SVG/PDF/DXF Readback 100% 通过」的场景比例；
     - **`readback_qa_accuracy`**：PIDQA 四类题在 Layer 1（及可选 Layer 2 盲读）上的准确率；
     - **`manual_adjustment_ops`**：人工复核所需的剩余修正操作计数（持续追踪下降趋势）。

**Phase 3 验收门禁**：
- `backend/tests/test_pidqa_verifier.py` + `test_readback_verifier.py` + `test_visual_readback_repair.py`（含故意制造的文字裁切/密集交叉/标签混淆负例，证明 Readback 能检出且修复后 `engineering_semantic_digest` 严格不变、问题归零）；
- 产出 `reports/readback-qa-baseline.json`，在现有冻结场景 S1–S6 + 复杂化工整图上展示修复前后指标对比。

---

## 6. Phase 4（P1 · 工程先验知识沉淀、矢量 SVG 读图与 ArchCAD 式五模态语料工厂）

> **核心目标**：真正实现 Owner 所说的「**让引擎学习看图纸、理解图纸，来反哺画更好的流程图**」——用**模型无关、可审查、确定性的工程知识库**替代黑盒微调，并用我们自己的引擎打造可持续再生的 ArchCAD 式五模态域内语料库。

### 6.1 Phase 4A — 可审查工程先验与标准接管模板库（Pattern Distillation）

**核心洞见**：在 `m7-nl-remediation` 中，`gas_system_topology.json` 已经验证了一个威力巨大的模式——当引擎掌握了“已审查的局部真实工程拓扑（如氧捕集床→滞留盘管→粒子过滤器、缓冲罐→取压口→压力指示仪）”后，AI 只需要一句自然语言就能自动产出接近老工程师水准的完整工艺段！

**具体设计**：
1. 新建版本化工程知识包目录 `backend/agentcad/data/engineering_priors/`（与既有 `gas_system_topology.json` 统一 schema，版本化并绑定指纹）：
   - `process_hookup_patterns.json`：沉淀最常见、高复用的标准化工/工业接管模板（每条记录带 `pattern_id`、`domain`、`provenance`、`review_status="approved_template"`、`applies_to`、`sub_topology`、`port_bindings`、`default_layout_hint`）：
     1. 离心泵标准接管（吸入隔离阀 + 过滤器 + 泵 + 出口止回阀 + 出口隔离阀 + 出口压力指示 `PI`）
     2. 备用双泵并联接管（`A/B` 对称排布 + 公共吸入/排出汇管 + 各自隔离/止回阀）
     3. 控制阀标准旁路阀组（上游隔离阀 + 控制阀 + 下游隔离阀 + 旁路截止阀 + 排放阀）
     4. 承压容器/缓冲罐标准仪表与安全接管（顶部压力测点 `PI/PT` + 顶部安全阀 `PSV` + 侧壁液位 `LI/LT` + 底部排污阀）
     5. 管壳式换热器标准管程/壳程 + 公用工程冷却水进出口接管（带温度指示 `TI` 与公用工程 `OPC`）
2. **离线知识挖掘脚本（`scripts/distill_pid_patterns.py`）**：
   - 输入：已确认的本库工程图（147 张现场图中的已确认图）、Phase 2 读入并确认的 DEXPI 参考图、或 Phase 4B 确认的 SVG 图；
   - 输出：**仅产出候选模式草案**（`candidate_patterns.draft.json`，含出现频次、源图 provenance、子图结构与常见位号规范），**绝不自动写入生产先验库**，须人工审查后合并进 `engineering_priors/`。
3. **接入规划层（`m7_reference_topology.py` 泛化升级）**：
   - 在 `m7_text_planner` / `SemanticPlanner` 中，根据当前项目 profile 激活对应先验库：
     - 用户显式要求“按标准配置/带标准阀组与安全附件”或配置项目规则启用时，展开对应已审查接管模式，并在 `RequirementLedger` 中透明标注 `source="approved_engineering_prior:<pattern_id>"`；
     - 用户未要求时，仅作为可选工程建议呈现（不私自塞入用户未声明设备，严格遵守“不编造、无静默变更”的 Charter 原则！）。

### 6.2 Phase 4B — 矢量 SVG P&ID 的 M6 治理化摄取（`backend/agentcad/m6_svg_adapter.py`）

1. 面向 `wikimedia-commons/` 中已下载的 33 张矢量 SVG P&ID 及外部导出的矢量流程 SVG：
   - 确定性解析 `<svg>` 的 `<g>` 分组、`<path>`/`<line>`/`<polyline>`/`<circle>`/`<rect>` 几何、`transform` 矩阵与 `<text>`/`<tspan>`；
   - 空间聚类候选图元块 + 临近文字锚定 + 管线端点拓扑连接追踪；
   - 严格通过 **M6 八层治理链**（`m6reg_` 区域 → `SemanticCandidate` → 人工审查队列 → `confirmed_semantic_finding` → `apply_v2_transaction`），任何无法唯一归类的图形一律产出 `unresolved` 候选并附原因。
2. 编写离线评测脚本 `scripts/eval_wikimedia_svg_ingestion.py`：在 `research_examples/external-pid-corpus/wikimedia-commons/` 的 SVG 子集上统计解析成功率、聚类/文本绑定精度与 `unresolved` 分布，结果落盘 `reports/m6-svg-ingestion-eval.json`（不污染 golden corpus）。

### 6.3 Phase 4C — ArchCAD 启发：自研「五模态严格对齐」域内 P&ID 语料工厂

借鉴 ArchCAD（NeurIPS 2025）最核心的方法论，用我们**自己引擎的原生矢量能力 + 全部 130+ 符号库**，构造零许可风险、可无限扩展、覆盖全品类的域内五模态训练与评测语料：

1. **新建脚本**：`scripts/generate_multimodal_pid_corpus.py`
   - 输出目录：`research_examples/synthetic-multimodal-pid/`（加入 `.gitignore`，不入 git）。
   - 参数化生成器基于 Phase 4A 的工艺模块组合，随机采样合法工艺链（5–40 台设备、泵/罐/塔/换热器/阀/仪表/OPC/多分支/回流/泄放），调用我们自己的确定性布局与渲染管线，对每张图同步产出 **5 个严格像素级对齐的模态**：
     1. **`semantic/`**：Canonical `DiagramSpec` + `EngineeringGraph` JSON（100% 零噪声真值）
     2. **`vector/`**：原生 `SVG` + `DXF` + `DEXPI XML`
     3. **`raster/`**：干净 `PNG`（150/200dpi）+ 真实感扫描退化变体（轻微旋转 ±1.5°、高斯/椒盐噪声、压缩伪影、单色黑白阈值、不同线宽与纸张底纹）
     4. **`annotations/`**：精确像素空间 YOLO/COCO 框标注（覆盖引擎全部 130+ 符号类！）+ 端口点坐标 + 管线像素折线掩码 + 文字 OCR 框与内容 + 邻接图边表
     5. **`qa/`**：由 Phase 3A `pidqa_verifier.py` 自动生成的 PIDQA 兼容四类问答对（每图 30–50 题）
2. 首批生成 **500 张全品类五模态对齐样本**（含 train/val/test 严格隔离，且测试集绝不与训练/开发重叠，满足 M6 `train_and_research_material_do_not_overlap_held_out_gold` 原则），产出统计报告 `reports/multimodal-pid-corpus-summary.md`。

**Phase 4 验收门禁**：
- `backend/tests/test_engineering_priors.py`（模式加载、指纹绑定、按需展开透明记账、未启用时不污染原需求）；
- `backend/tests/test_m6_svg_adapter.py`（SVG 坐标变换、聚类、文本锚定、M6 合同零越权写入、confirm→apply→revert）；
- `scripts/generate_multimodal_pid_corpus.py --count 20 --out /tmp/test-mm-corpus` 冒烟验证 5 模态文件齐全、YOLO 框与渲染 PNG 坐标逐像素对齐（抽检叠加可视化 PNG 肉眼确认零偏移！）。

---

## 7. Phase 5（P2 · ArchCAD DPSS 启发：双路光栅/扫描 P&ID 读图管线接入 M6 治理链）

> **核心目标**：让引擎不仅能读 DXF/DWG、DEXPI XML、矢量 SVG，还能把**客户发来的扫描件/图片/光栅 PDF P&ID** 转为带精确框选区域与置信度证据的 M6 审查队列，由工程师一键复核后变成可编辑、可校验、可再出图的原生工程模型！  
> **硬件/依赖边界**：视觉检测训练与推理作为**可选扩展依赖（`extras: vision-ml` / 独立 CLI runner）**，核心 `agentcad` 运行时与 CI 不强绑定 PyTorch/Ultralytics，保证无 GPU 环境下核心引擎与全部 2160+ 测试稳定极速运行。

### 7.1 Phase 5A — 数据对齐与混合训练集构建

1. 编写 `scripts/build_pid_detector_dataset.py` 与显式映射表 `backend/agentcad/data/symbol_detection_class_map.json`：
   - 将 `research_examples/external-pid-corpus/digitize-pid-yolo/`（500 图、32 类阀门/管件）与 Phase 4C 自研五模态语料（500+ 图、130+ 全品类设备/阀/仪表）映射至统一的**规范符号类别空间**（明确区分“通用检测超类”与“精确符号键”，不把粗类伪装成精确厂家图例）。
   - 严格保持 `digitize-pid-yolo` 验证集与自研测试集独立评估，避免混合指标掩盖真实域差。

### 7.2 Phase 5B — DPSS 双路读图架构（视觉检测路径 + 几何结构/OCR 路径）

借鉴 ArchCAD 的 **DPSS（Dual-Path Symbol Spotting）** 思路，构建 `backend/agentcad/m6_raster_adapter.py`（核心纯数据与协议编排）+ 可选推理插件 `scripts/raster_pid_extractor.py`：

1. **Path 1 — 视觉符号检测路径**：
   - 使用在混合语料上微调的轻量目标检测器（如 YOLOv8/v11 或 RT-DETR，支持 Apple Silicon MPS 加速训练）输出设备/阀门/仪表的 `(bbox, class_key, score)`。
2. **Path 2 — 确定性几何与文字结构路径**：
   - 掩膜去除已检出符号与文字框后，执行确定性正交线段检测 + 骨架追踪（提取水平/竖直管线段、拐点、交叉与 T-junction 候选）；
   - 运行本地 OCR（支持 `ocrmac` macOS 原生 Vision OCR 或 PaddleOCR/Tesseract 可插拔接口），按 ISA-5.1 位号/管线号正则抽取文字框并与最近符号或管段做确定性空间距离绑定（复用 `m6_source_adapter.py` 同款量化距离 + 等距判歧义规则！）。
3. **双路融合 → M6 治理化入队**：
   - 视觉框 + 结构连接端点 + OCR 文本融合产出结构化提取包，经 `m6_raster_adapter.py` 转为：
     - `source_region`（`geometry_selector` 为精确像素裁剪框 + `text_spans` 为 OCR 片段）
     - `SemanticCandidate`（`producer="repair_llm_model"` 或按 M6 合同登记的新声明 producer，**`calibration_class="not_measured"`**，`review_status="proposed"`；低置信度/类冲突/等距位号明确标记 `unresolved` 或附带竞争候选项）。
   - **绝对禁止直写**：全部通过既有 `store.file_semantic_candidates(...)` 进入 M6 人工审查队列 → 工程师确认 → `apply_v2_transaction` 落图！

### 7.3 Phase 5C — PIDQA 独立读图能力基准评测

1. 编写 `scripts/eval_pidqa_reading_benchmark.py`：
   - 从 `research_examples/external-pid-corpus/PIDQA/`（CC0，64,000 条问答）按图号抽取独立评测集（覆盖 `digitize-pid-yolo` val 切分，避免数据泄漏！），评估双路读图器重建出的候选图谱在 4 类 PIDQA 题上的端到端准确率，以及自研五模态测试集上的 **Symbol mAP@0.5、Tag OCR F1、Topology Edge F1、PIDQA Accuracy**。
   - 产出基线报告 `reports/m6-raster-pidqa-benchmark.md`。

**Phase 5 验收门禁**：
- `backend/tests/test_m6_raster_adapter.py`（使用确定性 fixture 提取包，零 GPU 依赖即可在 CI 运行：验证 `m6reg_` 区域生成、等距歧义判 `unresolved`、`calibration_class="not_measured"` 硬锁、零未授权写入、confirm→apply→revert 全链）；
- 本地 MPS 实训与评测报告 `reports/m6-raster-pidqa-benchmark.md` 真实记录数据集切分、mAP/F1/PIDQA 指标与局限性（不夸大、不伪造校准等级）。

---

## 8. Kimi Code 执行纪律与通用质量闸门（贯穿 Phase 0–5）

1. **逐阶段推进，单阶段闭环再进下一阶段**：每完成一个 Phase（或子阶段 1A/1B/2A/2B…），必须独立跑通验收并做清晰 git commit（与推送，Phase 0 完成后每个稳定 Phase 验收通过后可推送 `origin/main`），严禁跨阶段堆积上百个未提交文件！
2. **严禁破坏既有契约与冻结基线**：
   - 绝不修改已冻结的 DI-1 / M4 / M6 / M12 / M13 历史评测 JSON 与审计哈希构造；
   - 任何新增写端点必须同步更新五处（`tool_registry` / `surface_contract` / 合同校验 / 白名单测试 / 伴生负测试）；
   - 任何新边界规则必须同时写**正向 + 负向**测试，并用一次“真实变异应变红”核实守卫不是假绿。
3. **严守许可证与数据治理红线**：
   - `ArchCAD` 数据集（gated + CC-BY-NC-4.0）严禁下载或进入任何代码/测试/交付链；
   - `openpidl`（LGPL-3.0）严禁复制源码，全部 Clean-Room 原创实现；
   - `research_examples/` 下所有外部与合成语料均不进 git（仅跟踪 `SOURCES.md`），均不冒充 golden corpus。
4. **每次阶段收口必须双写交接与踩坑账**：
   - 更新本项目根 `HANDOFF.md` 与 `REUSE_AND_PITFALL_LOG.md`；
   - 同步更新 `/Users/joe/ai/Astra/HANDOFF.md`（仅一行覆盖）与 `/Users/joe/ai/Astra/踩坑日志.md`；
   - 每次重大提交均跑 `PYTHONPATH=backend .venv/bin/python -m ruff check backend`、`pytest`、`frontend` 单测与构建、以及受影响范围的真实浏览器/导出 readback 验收。

---

## 9. 阶段总览与预期收益里程碑

| 阶段 | 优先级 | 核心产出 | 对 Owner 目标的直接收益 |
|---|---|---|---|
| **Phase 0** | **P0** | 单一 `main` 工作树 + 并入 A0–D5 & DSH 制图 + v11→v17 安全迁移 + 清理 3 个冗余 worktree 与 45 分支 + 推送远端 | 彻底治干净项目区；全项目重归唯一最先进代码基线（2160+ 测试、Kimi C6 18/18、M6-2B、M12/M13、DSH 制图全齐备）。 |
| **Phase 1** | **P0** | Clean-Room ISA-5.1/工艺校验 + 统一工程图幅 Composer + 并行机组/G4 泄放/多段插阀/自动分幅 + 消灭标注重叠尾项 | **最直接消灭 70%+ 人工微调**，让 AI 出图原生自带标准图幅、合理排版、清晰走线与工艺规范检查。 |
| **Phase 2** | **P0/P1** | Clean-Room DEXPI/Proteus 4.1 XML 导出 + M6 治理摄取 | 打通 AVEVA/Hexagon/Plant 3D 工业标准互操作，并能把真实化工 DEXPI 图纸读进引擎重建与对拍。 |
| **Phase 3** | **P1** | PIDQA 四类图谱出题 + SVG/PDF/DXF 确定性读回 + 可选 VLM 盲读探针 + 有界局部排版修复 + 零微调基准 | 形成「画完自己读、读不清自己局部修排版」的底层 Harness 闭环，量化拉升“不用人调”的通过率。 |
| **Phase 4** | **P1** | 可审查工程先验/标准接管模板库 + M6 矢量 SVG 摄取 + ArchCAD 式五模态域内语料工厂（500+ 图） | 实现模型无关的“从图纸中沉淀工程经验反哺画图”，同时零版权风险批量生产全 130+ 符号的五模态对齐语料。 |
| **Phase 5** | **P2** | ArchCAD DPSS 双路光栅读图管线（视觉检测 + 管线追踪/OCR）接入 M6 + PIDQA 独立读图基准 | 让客户扫描件/光栅 PDF 也能进入受控审查队列重建为原生可编辑工程图纸，补齐读图最后一块拼图。 |
