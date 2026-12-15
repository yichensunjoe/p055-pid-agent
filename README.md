# P&ID-Agent

P&ID-Agent 是一款轻量、专注于工艺流程图的浏览器 P&ID 软件。

它不是 AutoCAD 的通用替代品，也不计划加入三维建模、机械零件、BIM 或与 P&ID 无关的复杂命令。它只围绕一件事设计：让工程人员和 AI Agent 使用同一套单位图例、同一份结构化图纸和同一套连接语义，共同创建、修改、解释和检查工艺流程图。

> 当前版本：`2.1.0-alpha.1`
>
> 仓库 slug 的规范名称为 `PID-Agent`，产品显示名称为 `P&ID-Agent`。Python 导入路径暂时保留为 `agentcad`，避免已有客户端立即失效。

## Purpose

提供一个轻量、浏览器优先、可被人工和 Agent 共同编辑的 P&ID 文档系统；文档、连接拓扑、工程报告和 Agent 事务共享同一个后端真相源。

## 长期总体任务书

本仓库的长期 canonical 目标、不可变工程原则、Agent Harness 架构、P&ID Semantic IR、Tool Registry、权限审批、工程校验、交付门槛、里程碑和未来模型重规划规则，统一见 [`PROJECT_CHARTER.md`](PROJECT_CHARTER.md)。

后续研发允许随着模型能力升级持续优化实现路线，但最终目标保持不变：让 AI 通过受控工程工具交付可验证、可审计、可进入正式工程审查和施工阶段交付流程的结构化 P&ID，而不是只生成“像 P&ID 的图片”。当前 AI-first 执行任务、停止清单、质量门和优先级见 [`docs/tasks.md`](docs/tasks.md)。

## Status

WIP / Alpha — 核心文档引擎、浏览器编辑器、REST/Python/MCP 接入、导入导出和共享部署安全已形成完整实现；仍需按下方质量门槛持续验证，不能视为已完成的生产 CAD 替代品。

## Stack

- Python 3.11+、FastAPI、Pydantic、SQLite、CairoSVG。
- React 19、TypeScript 7、Vite 8、Zustand、SVG。
- MCP stdio、OpenAI-compatible Chat Completions。
- Pytest、Ruff、Node test、Playwright；可选 Docker Compose 部署。

## 产品目标

- 用户提供工艺说明、项目标准和参考资料后，AI 能完成设备、阀门、仪表、连接与标注；工程师主要负责审查和局部修正；
- 工艺管线连接到明确的设备端口或连接节点，而不是退化为无意义线段；
- Agent 可以读取最新设备、位号、端口、管线、分支和汇合拓扑；
- Agent 的修改经过 JSON Schema 和原子事务验证，并且可撤销；
- 单位图例使用声明式 JSON 维护，人工编辑器和 Agent 共用同一份符号定义；
- 最终支持生成和继续编辑与实际复杂 P&ID 相当的工程图纸。

用 TypeSafe System One 判读画图（面板里配置 API Key，代码出候选、模型只回答“指的是哪一个”、低置信度子句跳过而不是猜）见 [`docs/typesafe-drawing.md`](docs/typesafe-drawing.md)。完整产品边界见 [`docs/product-vision.md`](docs/product-vision.md)。Agent Harness 第一阶段的统一工具契约见 [`docs/tool-registry.md`](docs/tool-registry.md)，Session 与 Permission/Approval Gate 见 [`docs/agent-harness-sessions-permissions.md`](docs/agent-harness-sessions-permissions.md)，工程语义差异契约见 [`docs/semantic-diff.md`](docs/semantic-diff.md)。

## 当前能力

### P&ID 文档内核

- 文档、图层、图元、设备符号、连接节点和工艺管线统一模型；
- SQLite 持久化；
- 原子批量事务；
- document revision 乐观并发，防止 Agent 覆盖人工修改；
- 完整文档快照撤销和重做；
- JSON、SVG、PNG、标准图幅 PDF 与工程 DXF 导出；
- 版本化单文档 JSON 与原子项目包导入/导出，可在导入后继续编辑、撤销和重做；
- **DWG / DXF 图纸导入**：把外部 CAD 图面复现成原生文档（几何、图层、文字、块出处），并在导入报告里逐条列出未能复现的内容；只复现图面，不推断工艺语义；
- **Clean-Room DEXPI / Proteus XML 双向互操作**：按公开 DEXPI 词汇确定性导出 `PlantModel`（设备、管件、仪表功能、管网段与跨页连接器，双进程字节一致），并支持经 M6 受治理语义摄取流水线（`proposed` 候选→人工确认→受控编译事务）安全读入外部 DEXPI XML；
- **Clean-Room ISA-5.1 与工艺工程校验规则包（`process-engineering`）**：在 M4 38 条确定性基线规则之上增量提供 ISA 位号规范、回路测量变量一致性、容器测压与泄放保护、泵出口止回阀配置、止回阀三层方向（端口/流向/图形尖端）冲突及管线号格式检查；
- 从结构化图纸生成设备表、管线表、仪表索引和确定性工程规则检查；
- 场景摘要包含符号端口、连接节点和管线 source/target。

### DTTN 院标工程制图与 1:100 厂房平面布置

- **`国家电投 SPIC · 电投钍能 DTTN` 物理毫米级图框族（`cad_profile="dttn"`）**：原生支持 `A0 / A1 / A2 / A3` 横版与 `A4` 竖版标准工程图框（外细 `0.25 mm` / 内粗 `0.75 mm` 3:1 反差双层边框、右→左 `1..16` 与下→上 `A..M`［跳 `I`］双居中分区环、左侧旋转会签栏、右下 `180×76 mm` 五层全封闭标题栏与向上生长版次表；正式签审栏受 `ToolApproval` 治理保护）；
- **设计院级 PFD / P&ID 视觉表达**：纯黑 `#000000` 五级线宽（`0.75 / 0.55 / 0.35 / 0.25 / 0.20 mm`）、正交交叉 `2.5 mm` 主连次断跳空（Line-Gap）、双层套管（`E-1`）与电伴热（`H1`）、贴管平行/`-90°` 旋转管线号、容器腔内位号、`51×10 mm` 窄旗标分区 GPS（`/002.15L`）跨页与本图跨层接续符，以及管口双短线法兰 `||`、同心变径大小头、`FO/FC` 故障位、`H/L` 报警标与嵌入式 3 列联锁动作微表格；配套 A4《图样目录》与 A1《图形符号及线型说明图》专属合成器；
- **`1:100` 厂房设备平面布置图合成器（`plant_layout_composer`）**：支持声明式闭合建筑轴网（圆圈轴号 `①~⑦` / `Ⓐ~Ⓓ`）、外围三道 `45°` 短斜线闭合尺寸链、实心钢筋混凝土框架柱、双平行线真实厚度辐射屏蔽墙与迷宫门/防火门、房间三位一体标注（编号名称/面积/标高 `±0.000`）、真实物理外径/长宽投影与 `rows × cols` 矩阵阵列（如 `3×3` 九台衰变箱阵列）、双平行线工艺管廊与穿墙套管、指北针及确定性防碰撞几何门禁（严禁抽象 `OPC` 混入物理房间）。详见 [`.agents/skills/dttn-cad-drawing/SKILL.md`](.agents/skills/dttn-cad-drawing/SKILL.md) 与 [`docs/agent-drawing-guide.md`](docs/agent-drawing-guide.md)。

### 浏览器编辑器

- React、TypeScript、Vite、Zustand 和 SVG；
- 设备符号、基础图元、文字和工艺管线；
- 设备端口显示与吸附；
- 正交管线；
- 移动设备后关联管线自动保持连接；
- 单选、Shift 多选和拖拽框选；
- 多元素移动、删除和复制；
- `Ctrl/Cmd+D` 复制选择；
- `Ctrl/Cmd+A` 全选；
- 连接节点工具；
- 在既有管线上放置连接节点时，主管线原子拆分为两段；
- 支路可以吸附到同一连接节点，形成 Agent 可查询的真实分支/汇合拓扑；
- 选择管线后可拖动内部线段手柄，调整折线路径并保持正交；
- 中键平移、滚轮缩放和网格吸附。

### Agent 接入

- OpenAI-compatible Chat Completions 规划器；
- REST API；
- Python Client；
- MCP stdio Server；
- 适用于 OpenAI API、Ollama、LM Studio 及其他 OpenAI-compatible 服务；
- 复杂制图优先生成无绝对坐标的 `DiagramSpec` / 语义操作，由确定性系统编译为受控事务；模型不能绕过服务层直接写数据库。

## Quick Start

要求 Python 3.11+ 和 Node.js 20+。

PNG/PDF 导出还需要 Cairo 系统运行库。Debian/Ubuntu 可执行
`sudo apt-get install libcairo2 libpango-1.0-0`；macOS 可执行
`brew install cairo pango`。

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[mcp]"

cd frontend
npm ci
npm run build
cd ..

pid-agent serve --host 0.0.0.0 --port 8000
```

打开 `http://localhost:8000`。

开发模式：

```bash
# 终端 1
pid-agent serve --reload

# 终端 2
cd frontend
npm run dev
```

旧命令 `agentcad` 和 `agentcad-mcp` 暂时保留为兼容别名。

## 模型配置

```bash
export PID_AGENT_LLM_BASE_URL="http://localhost:11434/v1"
export PID_AGENT_LLM_MODEL="your-model-name"
export PID_AGENT_LLM_API_KEY="optional-api-key"
```

旧的 `AGENTCAD_LLM_*` 环境变量仍可使用，但新部署应使用 `PID_AGENT_*`。

支持任何兼容 OpenAI 接口规范的模型端点（包括本地 Ollama、LM Studio、私有网关或云端 API）。在 Web 界面的 Agent 面板中，输入 Base URL 与 API Key 后可点击「发现模型」动态拉取端点上部署的所有可用模型，或直接手动输入模型名称。系统不会绑定任何硬编码模型。

规划流程：

1. 后端读取最新文档、revision 和语义场景摘要；
2. 将单位图例、项目规则和语义 schema 提供给模型；
3. 复杂制图由模型返回无绝对坐标的 `DiagramSpec` / 语义操作，确定性编译、布局与路由生成受控事务；低层 `TransactionRequest` 仅用于受治理的兼容与高级客户端；
4. 后端重新验证图例 key、端口、连接节点、图层、revision 和需求完成状态；
5. 整个事务一次成功，或完全不写入；Agent 再根据校验与图面证据局部修复。

## Commands

```bash
# 后端静态与单元检查
pytest -q
ruff check backend
pid-agent quality-harness

# 审计证据与工程语义图层
pid-agent audit verify
pid-agent audit trail --limit 20
pid-agent engineering-graph <document_id> --summary
pid-agent project-index rebuild

# 前端单测、构建和浏览器验收
cd frontend
npm test
npm run build
npm run test:e2e
```

`npm run test:e2e:shared` 会验证共享部署路径；涉及真实 Provider 的生成能力要另做最小 completion，不能用“模型列表可见”代替。


## 共享部署安全

默认 `local` 模式保持现有单机行为。多人、容器或反向代理部署应配置：

```bash
export PID_AGENT_DEPLOYMENT_MODE=shared
export PID_AGENT_API_TOKEN="replace-with-a-long-random-token"
export PID_AGENT_CORS_ORIGINS="https://pid.example.com"
```

共享模式缺少 token 或使用不安全 CORS 时会拒绝启动，并默认阻止 Provider 访问回环、私网、链路本地和云元数据地址。企业内网模型必须通过 hostname/CIDR allowlist 显式开放。认证、Provider 网络策略、请求上限、反向代理和诊断脱敏说明见 [`docs/shared-deployment-security.md`](docs/shared-deployment-security.md)。

## SQLite 备份与恢复

数据库在启动时按顺序执行版本化 migration，并使用与文件路径无关的持久实例 ID。可在服务运行期间创建一致备份：

```bash
pid-agent db info --database /data/pid-agent.db
pid-agent db backup --database /data/pid-agent.db --output /backup/pid-agent.pidbak
```

恢复前应停止所有应用进程；备份包会在原子替换前校验格式、SHA-256、schema version、实例身份、SQLite 完整性和 foreign key：

```bash
pid-agent db restore --database /data/pid-agent.db --input /backup/pid-agent.pidbak
```

缺失、损坏或跨实例目标需要显式 `instance_id` 确认。Docker volume、灾难恢复流程和错误处理见 [`docs/sqlite-backup-restore.md`](docs/sqlite-backup-restore.md)。

本机 `data/*.db*` 当前权限已统一为 `0600`；本轮只加固文件权限，未打开、迁移或改写数据库。文件权限不是备份，重要实例仍需独立备份与恢复演练。

## 单位图例

内置图例：

```text
backend/agentcad/data/symbols.json
backend/agentcad/data/standard_symbols.json
```

前者保留历史 key 兼容，后者提供泵、风机、换热器、容器、过滤器、阀门、安全附件、管件、
排放边界和仪表等标准化扩展。分类、端口约定和验收方式见
[`docs/standard-symbol-library.md`](docs/standard-symbol-library.md)。

通过外部路径加载单位图例：

```bash
export PID_AGENT_SYMBOL_PATHS="/path/company-symbols:/path/project-symbols"
```

相同 `key` 的后加载定义会覆盖内置图例。结构说明见 [`docs/symbol-schema.md`](docs/symbol-schema.md)。

每个单位符号建议至少提供：

- 稳定的英文 `key`；
- 中文名称、分类和工程用途；
- 默认宽高和 SVG 基础形状；
- 可连接端口、端口方向和介质类型；
- 位号规则和可填写属性；
- Agent 可理解的使用约束。

## Python 接入

安装的发行包名称为 `pid-agent`，兼容导入路径仍为 `agentcad`：

```python
from agentcad.client import AgentCADClient

with AgentCADClient("http://127.0.0.1:8000") as cad:
    document = cad.create_document("压缩空气系统")
    cad.apply_transaction(document.id, {
        "expected_revision": document.revision,
        "operations": [
            {
                "op": "add_element",
                "element": {
                    "type": "symbol",
                    "symbol_key": "gas_tank",
                    "position": {"x": 180, "y": 160},
                    "width": 90,
                    "height": 140,
                    "label": "V-101"
                }
            }
        ]
    })
```

## MCP 接入

```bash
pid-agent-mcp
# 或
pid-agent mcp
```

通用配置示例：

```json
{
  "mcpServers": {
    "pid-agent": {
      "command": "pid-agent-mcp",
      "env": {
        "PID_AGENT_DATABASE_PATH": "/absolute/path/to/pid-agent.db"
      }
    }
  }
}
```

MCP 工具包括：

- `list_documents`
- `create_document`
- `get_scene_summary`
- `get_document`
- `apply_transaction`
- `list_symbols`

## API 概览

```text
GET    /api/v2/documents
POST   /api/v2/documents
GET    /api/v2/documents/{document_id}
DELETE /api/v2/documents/{document_id}?expected_revision={revision}
POST   /api/v2/documents/{document_id}/transactions
POST   /api/v2/documents/{document_id}/undo
POST   /api/v2/documents/{document_id}/redo
GET    /api/v2/documents/{document_id}/scene-summary
GET    /api/v2/documents/{document_id}/export.json
GET    /api/v2/documents/{document_id}/export-v1.json
POST   /api/v2/imports/document
GET    /api/v2/project/settings
PUT    /api/v2/project/settings
GET    /api/v2/project/export.json
POST   /api/v2/imports/project-package
GET    /api/v2/imports/cad/capabilities
POST   /api/v2/imports/cad/plan
POST   /api/v2/imports/cad
GET    /api/v2/documents/{document_id}/export.svg
GET    /api/v2/documents/{document_id}/export.png
GET    /api/v2/documents/{document_id}/print-preview.svg
GET    /api/v2/documents/{document_id}/export-v2.pdf
GET    /api/v2/documents/{document_id}/export-v2.dxf
GET    /api/v2/documents/{document_id}/export.dexpi.xml
GET    /api/v2/agent/drawing-guide
POST   /api/v2/agent/draw-spec
GET    /api/v2/documents/{document_id}/agent/verified.svg
GET    /api/v2/documents/{document_id}/engineering-report
GET    /api/v2/documents/{document_id}/engineering-report/{kind}.csv
GET    /api/v2/documents/{document_id}/engineering-graph
GET    /api/v2/documents/{document_id}/engineering-graph/trace?ref=&direction=
GET    /api/v2/documents/{document_id}/project-index
GET    /api/v2/project/engineering-graph
GET    /api/v2/project/engineering-objects?ref=&limit=
POST   /api/v2/project/index/rebuild
GET    /api/v2/audit/records
GET    /api/v2/audit/verify
GET    /api/v2/audit/export
GET    /api/v2/documents/{document_id}/audit
GET    /api/v2/documents/{document_id}/history/{revision}/evidence
POST   /api/v2/documents/{document_id}/agent/generate
GET    /api/v2/symbols
GET    /api/v2/agent/tools
GET    /api/v2/agent/tool-schema
```

撤销和重做可通过 `expected_revision` 查询参数进行乐观并发校验；编辑器和 Python Client 会自动发送当前 revision，省略参数仍保留旧客户端兼容性。

运行后访问 `/docs` 查看 OpenAPI。

JSON 格式、冲突策略、原子失败语义、浏览器操作和 Python Client 示例见 [`docs/project-json-import.md`](docs/project-json-import.md)。

PDF 图幅、分页、标题栏、预览和 Python Client 用法见 [`docs/pdf-print-export.md`](docs/pdf-print-export.md)。DXF 图层、单位、坐标、XDATA 和 CAD 交换说明见 [`docs/dxf-export.md`](docs/dxf-export.md)。设备表、管线表、仪表索引、规则代码和 CSV/Python Client 用法见 [`docs/engineering-reports.md`](docs/engineering-reports.md)。工程对象、管线聚合、跨图连接、工程索引新鲜度和 tracing 见 [`docs/engineering-semantic-graph.md`](docs/engineering-semantic-graph.md)。DWG/DXF 导入路线、保真度边界、报告错误码与许可边界见 [`docs/cad-import.md`](docs/cad-import.md)。确定性整理（layout / routing / collision / annotation / 区域修复 / 质量门禁）见 [`docs/deterministic-drafting.md`](docs/deterministic-drafting.md)。变更归因、哈希链、证据包和审批绑定见 [`docs/audit-and-provenance.md`](docs/audit-and-provenance.md)。

`/api/v1` 主要旧端点仍由新文档引擎提供兼容。

## Project Structure

```text
backend/agentcad/       # 文档模型、服务、API、CLI、MCP 与导出
backend/tests/          # 后端测试
frontend/src/           # React/SVG 编辑器
frontend/tests/         # 前端逻辑测试
frontend/e2e/           # Playwright 验收
data/                   # 本地 SQLite 运行数据（不入 Git）
docs/                   # 产品、架构、安全、交换格式和验收说明
scripts/                # 维护脚本
reports/                # 本地质量/模型运行产物
```

## Configuration

- `PID_AGENT_DATABASE_PATH`：SQLite 数据库路径。
- `PID_AGENT_SYMBOL_PATHS`：公司/项目外部图例路径，按顺序覆盖。
- `PID_AGENT_LLM_BASE_URL`、`PID_AGENT_LLM_MODEL`、`PID_AGENT_LLM_API_KEY`：OpenAI-compatible Provider。
- `PID_AGENT_DEPLOYMENT_MODE`、`PID_AGENT_API_TOKEN`、`PID_AGENT_CORS_ORIGINS`：共享部署安全边界。
- 旧 `AGENTCAD_*` 变量仅为兼容；新部署使用 `PID_AGENT_*`。

真实密钥只放在本地环境或秘密管理系统，不能写入数据库、项目文件、报告或提交。完整安全配置和网络 allowlist 见 `docs/shared-deployment-security.md`。

## Local Verification & Isolated Testing

> **现场隔离红线**：本机 `8000` 端口服务与 `data/pid-agent.db` 为在线现场环境。运行任何本地测试、CLI、`create_app()`、图册实渲脚本或浏览器 E2E 时，**必须**显式指定独立临时 SQLite 路径 `PID_AGENT_DATABASE_PATH=/tmp/pid_test_$$.db`（在 `git worktree` 中还须加上 `PYTHONPATH="$PWD/backend"`），严禁读写现场库。

本地可独立运行核心检查，无需依赖 GitHub Actions：

```bash
# 后端代码风格与隔离库全量测试（推荐加 -q --tb=short）
PYTHONPATH="$PWD/backend" ruff check backend scripts
PYTHONPATH="$PWD/backend" PID_AGENT_DATABASE_PATH="/tmp/pid_test_$$.db" pytest backend/tests -q --tb=short
rm -f /tmp/pid_test_$$.db*

# 离线质量门、审计校验与工程图谱（同样绑定临时库）
PID_AGENT_DATABASE_PATH="/tmp/pid_verify_$$.db" pid-agent quality-harness
PID_AGENT_DATABASE_PATH="/tmp/pid_verify_$$.db" pid-agent audit verify
rm -f /tmp/pid_verify_$$.db*

# DTTN 院标套图实渲（内部自建 TemporaryDirectory 临时库，零现场写入）
PYTHONPATH="$PWD/backend" python scripts/render_dttn_offgas_showcase.py

# 前端单测、构建与隔离端口浏览器验收
cd frontend
npm test
npm run build
npm run test:e2e
```

`pid-agent engineering-graph <document_id> --summary` 可在终端直接查看一张图纸的工程对象、拓扑规模与 findings，并在存在 error finding 时以退出码 2 结束；`pid-agent project-index rebuild|list|project` 同理（有非新鲜索引时退出码 2）；`pid-agent engineering-find <ref>` 可跨图纸定位一个工程对象（稳定 id `eq_…`、tag key `equipment:p-101`、tag `P-101` 或 element id 均可）。

工程对象的**身份与 tag 是两件事**：`engineering_id`（`eq_…`/`vl_…`/`sg_…`/`ln_…`/`opc_conn_…`）不可变，改 tag 不会改变它；Signal 与 off-page 连接同样有各自的稳定身份。模型与不变量见 [`docs/engineering-semantic-graph.md`](docs/engineering-semantic-graph.md)。

`pid-agent drafting report <document_id>` 测量一张图纸（端口、跨线、连接点、碰撞、保留区、锁定来源与质量门禁），`pid-agent drafting preview <document_id>` 返回**可复现**的整理事务而不写库；两者在门禁失败时以退出码 2 结束，可直接当作 CI 图面门禁。引擎是只读的：落地只能走普通受治理事务（网页/ MCP `apply_deterministic_drafting`）或人工确认。契约、流水线、锁定语义与明确边界见 [`docs/deterministic-drafting.md`](docs/deterministic-drafting.md)。

`pid-agent repair-benchmark --suite acceptance --candidate-sha <sha>` 跑 M5 agent 自修复的确定性硬门：72 个由 spec fingerprint 与 commit SHA 派生（不可手选）的缺陷案例，每条都经过同一个生产 orchestrator——影子候选、同一个 M4 canonical validator 复跑、成功 oracle、最多一次受治理写入、undo/redo 证明——并发布可由**独立复算器**重算的 evidence。退出码 0 表示 evidence 复算通过且 S@5 ≥ 90%、单 family S@5 ≥ 75%、**F6 自身 S@5 = 100%**、attempt 契约逐条成立、safety-negative suite 100% 全部达标（S@1…S@4 发布为观测值：suite 里存在契约上就要求重试的 case，用它们做拒绝门等于在度量 fixture）。契约、六个 defect family、局部性/保护投影的机械定义与冻结阈值见 [`docs/m5-agent-self-repair.md`](docs/m5-agent-self-repair.md)。

`pid-agent repair-coverage` 跑 coverage ledger：`repair_planner` 认识、但当初冻结语料造不出来的 7 个 code，各自去哪了。**coverage promotion 已把它们结算完**：4 个能被这个仓库的文档持有的 code（`DUPLICATE_LABEL` / `PORT_DIRECTION_MISMATCH` / `UNBRIDGED_CROSSING` / `ANNOTATION_OVERLAP`）已晋升为冻结语料的正式 case（spec v3 / corpus v3，23 operator），ledger 逐条从冻结 generator 取出它那一条 case 并证明 code 真的被制造出来、真被 oracle 修好；另 3 个 code 进 disposition ledger，写面与导入面都拒绝持有该缺陷（因此不是“漏测”而是产品入口的纵深防御），一旦哪天变得可达，守卫测试立刻红并要求晋升。旧 spec v2 的 body 已归档，`spec_fingerprint("2")` 仍可复算。`pid-agent repair-scale [--source FILE.dwg]` 把同样的五个案例放到大图上跑，逐条报 scope size、context bytes/elements、attempts、各阶段耗时、RSS 与 wall-clock；`pid-agent repair` 在 CLI 上修一条 finding（先预览、再受治理写入）。真实模型资格用 `pid-agent repair-qualification`：没有凭据时它明确返回 `awaiting_real_model_qualification`（退出码 3），既不算通过也不算候选失败。

Playwright 安装、headed 模式、视觉基线更新和 trace 查看方式见 [`docs/browser-e2e-visual-acceptance.md`](docs/browser-e2e-visual-acceptance.md)。
无需模型或 API Key 的图例、拓扑和 Agent 事务验收见 [`docs/offline-quality-harness.md`](docs/offline-quality-harness.md)。
系统提示词、确定性端口路由、跨线桥和 95 分图面质量门禁见
[`docs/pid-drafting-quality.md`](docs/pid-drafting-quality.md)。

## 当前执行路线

AI-first 的完整任务、停止清单和质量门统一见 [`docs/tasks.md`](docs/tasks.md)，不再以人工编辑器功能数量作为路线主线：

1. **Wave 1 — 可信度阻断项**：集成分叉基线，闭合原子性、需求完整性、selector、approval/session 和 undo/redo；
2. **Wave 2 — 单条 AI 纵切**：工艺说明 → AI 成图 → 第二句局部修改 → 自动验收修复 → 导出；
3. **Wave 3 — 图面与交付质量**：扩大 frozen corpus，提升布局、自动修复、跨文档一致性和导出 readback；
4. **Wave 4 — 真实工程试点**：完成真实审查闭环与 Charter M9，再评估通用 AgentCAD 平台化。

Wave 0 的 OpenCAD 主界面与主验收撤离已完成；可选适配源码保留，但不再进行人工编辑功能对齐或 P6d 式扩展。

## Notes

- Alpha 版本的数据库 schema、导出格式和 UI 仍可能演进；迁移前先备份并看版本说明。
- 默认 `local` 模式面向单机；共享部署必须启用 token、严格 CORS 和 Provider 网络策略。
- P&ID 连接语义、工程正确性和视觉共线需分别验收，不能只看截图。
- 项目不是通用 CAD、BIM 或三维建模工具。

## License

MIT
