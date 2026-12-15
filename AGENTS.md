# AGENTS.md — 项目规则（E001-流程图引擎 / P&ID-Agent）

> 本单元位于 Astra 园区 `引擎区/E001-流程图引擎`（规范名 `p055-pid-agent`，产品名 `P&ID-Agent`，Python 包路径保留 `agentcad`），继承根章程 `../../AGENTS.md`（冲突时服从上级；建项/改名见 `../../管理层/M001-公司中枢/制度/建项SOP.md`）。

## 1. 上下文渐进式加载协议（Progressive Disclosure）

- **首轮最小加载**：延续任务仅读 `HANDOFF.md`（`≤4 KB`）与 `REUSE_AND_PITFALL_LOG.md` 顶部速查表（前 50 行）；简单问答或单点小修免读交接。
- **按需关键词检索**：严禁默认通读全篇 `REUSE_AND_PITFALL_LOG.md`、`docs/` 或 `docs/archive/`；一律用 `rg <关键词>` 按需定位。
- **长期宪章闸门**：涉及架构重构、Harness 规划、Semantic IR、治理契约（M4–M7/M10–M13/DI-1）、审批边界或路线图重排前，**必读 `PROJECT_CHARTER.md`**，严守 P0-1..P0-10 不可变核心（工程交付优先、LLM 不直写真相、semantic-first、真实拓扑优先、确定性包围概率模型、高风险可回滚/审计/审批、model-agnostic、项目标准优先、跨表一致、人工正式签审不可伪造）。重大任务须标明 Charter milestone。
- **院标技能按需激活**：涉及 `国家电投 SPIC · 电投钍能 DTTN` 图框、图例精修、PFD/P&ID 走线微构件或 `1:100` 厂房平面布置图时，按需加载 `.agents/skills/dttn-cad-drawing/SKILL.md`。

## 2. Gemini 4 Carbon 执行与工具批处理规范

- **只读并行批处理**：互不依赖的 `read_file`、`rg` 搜索与状态检查须在同一回合并行发出。
- **输出降噪与工作树绑定**：`pytest` 统一加 `-q --tb=short` 保护上下文；在 `git worktree` 执行后端命令须显式加 `PYTHONPATH="$PWD/backend"` 并用主仓 `.venv/bin/python -m pytest|ruff`，防止落回主仓 editable install。
- **强制多模态视觉闭环（Visual-in-the-Loop）**：凡涉及图例、布局、走线、标注、图框、平面布置或 SVG/PDF/PNG 改动，**禁仅凭 XML 或几何分放行**；必须实渲白底 PNG 并用 `read_file` 肉眼核验（五级纯黑线宽、`2.5 mm` 断口跳空、图例白底与比例、文字最近宿主归属、边框不刺破、零 `□` 乱码）。

## 3. 现场隔离与 DTTN 院标硬约束

- **在线现场零污染**：严格保护 `8000` 服务与 `data/pid-agent.db`。任何测试、`create_app()`、CLI、实渲脚本及 E2E 必设 `PID_AGENT_DATABASE_PATH=/tmp/pid_<task>_$$.db` 与隔离端口，测毕清理临时库、进程及前端临时 `dist/`/`node_modules` 软链。禁碰 `.freebuff/`、`tmp/`、`.tmp/` 等其他运行器目录；非 Owner 明确指令禁 `git push` 或重启生产。
- **院标与工程语义红线**：
  - 品牌规范：集团名 **`国家电投 SPIC`**、单位名 **`电投钍能`**、英文标志 **`DTTN`**（全仓严禁旧院名禁词）；签审栏默认留空，非空须绑定真实人工 `ToolApproval`。
  - 物理毫米 CAD（`cad_profile="dttn"`）：纯黑 `#000000` 五级线宽（`0.75/0.55/0.35/0.25/0.20 mm`）、禁 `non-scaling-stroke`、交叉 `2.5 mm` 主连次断跳空，严禁同轴正长度共段叠线（`CONNECTOR_COLLINEAR_OVERLAP`）。
  - 拓扑与归属：“连接正确”与“图面共线”分验（水平链查全局 `y`，竖直支管查全局 `x`）；方向符号联合验端口 `direction`、`flow_direction`、尖端向量三层一致；无引线标签须满足 Voronoi 最近宿主归属（远移补 `0.76 px` 引线）；禁内部 hex、`JT-*`、`.connection_*` 上图；`1:100` 厂房布置图禁混入抽象 `OPC` 五边形。
- **并发与安全**：`DELETE` 等破坏性请求必带 `expected_revision` 原子校验；异步写状态前复核 `document/revision` 与请求代际；禁用 `window.prompt()`；模型可用性用真实最小 completion 验证。

## 4. 质量门禁与交接同步

- **必过门禁**：① 禁词与凭据扫描 0 命中；② `ruff check backend scripts`；③ 隔离库 `pytest backend/tests -q --tb=short`；④ `cd frontend && npm test && npm run build` + 隔离画布 E2E；⑤ 图面改动必做 PNG `read_file` 肉眼终审。
- **记录治理（对齐园区章程）**：`HANDOFF.md` 保持 **`≤4 KB`** 当前事实，历史轮次原样归档至 `docs/archive/` 并链接，跨单元变化同步覆盖 `/Users/joe/ai/Astra/HANDOFF.md` 单行；`REUSE_AND_PITFALL_LOG.md` 仅记可复发已验证结论，跨单元共性补 `/Users/joe/ai/Astra/踩坑日志.md` 单行摘要。
