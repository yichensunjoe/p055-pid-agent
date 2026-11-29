# P&ID-Agent — AI-first 终极任务表

> 本表是当前产品执行主表，按 2026-10-24 Owner 确认的 AI-first 方向建立。
> `PROJECT_CHARTER.md` 仍是长期工程交付、semantic-first、tool-mediated editing、deterministic validation、audit/rollback、model-agnostic 与人工正式审批边界的最高约束；本表不另立一套互相竞争的里程碑，也不降低 M9 的工程交付目标。

## 1. 北极星

**用户只提供工艺意图、项目标准和必要参考资料；AI 通过受控工具完成 P&ID，确定性系统负责几何、校验和导出，工程师负责审查、局部修正与正式批准。**

产品不是“带 AI 的 P&ID 编辑器”，而是“AI P&ID 作图 Agent + 可审查、可修正的画布”。

一次任务只有同时满足以下条件才可称为完成：

1. 用户要求已逐项兑现；未兑现项已明确返回原因或确认请求，无静默遗漏。
2. 工程语义、连接拓扑、位号、图例和项目规则通过校验。
3. 图面达到可审查质量，且 AI 已根据语义与视觉检查进行必要的局部修复。
4. 修改可解释、可撤销、可审计，正式审批仍由人完成。
5. 输出是可继续编辑的工程模型及保真的 PDF/DXF/项目包，不只是一张图片。

## 2. 产品边界与停止清单

### 2.1 立即退出主线

- 停止 OpenCAD 的人工编辑功能对齐、P6d 式扩展和第二套画布交互补齐。
- 从主界面撤下 OpenCAD tab、正式画布切换和实验页；SVG `EditorCanvas` 是唯一默认主画布。
- 从主验收流程撤下 OpenCAD UI E2E；保留纯投影/符号适配单测作为可选测试，不让可选内核阻塞主交付。
- 保留 `frontend/src/opencad/` 作为可选 CAD 适配源码，不新建 feature flag，不继续维护不可达的演示入口。
- 只有“CAD 互操作收益”或“大型图纸渲染收益”经真实 benchmark 证明后，才能重新评估是否接入；重新接入不等于恢复第二套工程真相。

### 2.2 不再扩张

- 不把通用 CAD 命令数量、手工绘图功能完备度作为核心进度。
- 不让 LLM 输出大量绝对坐标、尺寸或管线 waypoints 作为主要制图机制。
- 不为了展示模型能力绕过工具、事务、权限、校验或人工审批。
- 不在 P&ID 的 AI 核心纵切稳定前扩张第二画布、更多工程域或通用 AgentCAD 平台抽象。
- 不用 multi-agent、更强 prompt 或单一总分掩盖需求丢失、拓扑错误与导出失真。

## 3. 唯一核心产品纵切

```text
工艺说明 / 设备表 / 管线表 / 项目标准 / 参考资料
  → 需求账本（每项有状态与证据）
  → DiagramSpec / 语义操作（无绝对坐标）
  → 受控工具与原子事务
  → 确定性布局、正交路由、标注与避让
  → 工程规则 + 需求满足 + 图面 + 导出检查
  → AI 局部修复 / 必要时请求确认
  → 人工审查语义 diff、视觉 diff 与问题清单
  → PDF / DXF / 项目包
```

**事务成功不等于任务完成；图纸看起来相似不等于工程正确；校验通过不等于自动获得正式批准。**

## 4. 四条主任务轨道

优先级口径：P0 = 不修就不能信任或使用；P1 = 决定 AI 是否真正能画好；P2 = 规模化、互操作和体验增强。状态只表示本执行主表，不改写历史 Gate 结论。

### A. 让 AI 诚实、可靠地完成任务

| ID | 优先级 | 任务 | 完成证据 | 状态 |
| --- | --- | --- | --- | --- |
| A0 | P0 | 集成当前分叉基线，保留 main 已有 selector remap、枚举拆分、surface-token 与 precommit 修复 | 隔离集成环境中记录 exact SHA、运行时模块路径与全量回归；无重复修复或旧代码误验收 | 已完成（2026-11-11） |
| A1 | P0 | 修复 create/redraw 写后对账，统一为提交前对同一个 working document 校验 | 故障注入证明失败时 revision、history、audit、semantic spec 均无成功写入；正常路径真实 API 通过 | 已完成（2026-11-11） |
| A2 | P0 | 建立 requirement ledger，分离 validity 与 completeness | 每条用户要求都有 `fulfilled / undelivered / needs_confirmation / rejected`、稳定 reason code、对象证据；partial 永不 complete | 已完成（2026-11-13） |
| A3 | P0 | 修复删除/断开连接、并列设备、第三端点、系统声明、端口选择与 final connection ID remap | 每个真实失败句有正反回归；不支持语法 fail-closed，不反向新增、不幻影提交、不静默丢弃 | 已完成（2026-11-11） |
| A4 | P0 | 将一次性 NL 创建/改图纳入统一 authorize / apply / closeout 与精确 intent approval | 拒绝、冲突、异常、成功均 terminal closeout；approval 绑定 document、revision、spec/materialization digest | 已完成（2026-11-11） |
| A5 | P0 | 闭合 undo/redo 与 semantic source、浏览器文档切换和 ambiguity receipt 生命周期 | undo/redo 后可继续编辑；只持久化用户 selected 语义，不把 inferred_unique 升级为显式事实 | 已完成（2026-11-11） |
| A6 | P1 | 建立真实完成度基准，禁止 API 200 或测试全绿代替场景验收 | frozen corpus 输出需求覆盖率、false-complete、静默遗漏、首稿成功率、修复成功率与人工修正次数 | 已完成（2026-11-13） |

### B. AI 管工艺语义，程序管几何与工程数据

| ID | 优先级 | 任务 | 完成证据 | 状态 |
| --- | --- | --- | --- | --- |
| B1 | P0 | 以 DiagramSpec / Semantic IR 作为复杂制图的模型输出边界 | schema 拒绝绝对 x/y、元素宽高、canvas 像素与 connector waypoints；语义到 topology 有无损校验 | 已完成（2026-11-13：既有 raw-payload 递归拒绝、extra=forbid、adapter 双向语义 digest 与 124 项关联回归复核通过） |
| B2 | P0 | 收敛高价值领域工具：设备、端口连接、阀门、仪表回路、局部修改、布局、检查、预览、导出 | REST/MCP/内部 Agent 共享 input/output schema、权限、稳定错误、dry-run、审计和幂等语义 | 已完成（2026-11-14：创建、NL 重连读源、语义/低层事务、两类布局、修复、PDF/DXF/项目 ZIP 均复核共享契约与真实 stdio 证据；必需审批显式化，未授权写入、重放与 stale source 拒绝；后端 2072、前端 184、浏览器 84+1、shared 9/9 通过） |
| B3 | P1 | 强化确定性 macro layout、正交绕障、分支/汇合、跨线、标注与局部重排 | 同一 spec fresh-process 结果可复现；无穿设备、非法交叉、严重文字压线；人工 lock 不被自动布局破坏 | 已完成（2026-11-14：冻结全部可提交场景无图面 issue，双进程 digest/outcome/元素一致；回流排名与仪表走廊缺陷已修复；元素/区域/请求锁、锁定连接器、分支 junction 与跨线等 227 项关联回归及全量 2073 项通过） |
| B4 | P1 | 让局部修改基于稳定工程身份与 selector，而非整图重画 | “在 P-101A 出口增加指定阀门”等场景只改变目标区域，连接、位号和未涉及对象保持不变 | 已完成（2026-11-14：新增 `insert_inline_symbol` 语义操作，按真实端口居中并保留流向与两段连接；未涉及对象逐项不变，锁定、斜线、过短与无清晰路由拒绝且零写入；真实 stdio 验证 r2、审批消费、session 完成和审计链。首版限单条水平/垂直管段；后端 2077、前端 184、浏览器 84+1、shared 9/9 通过） |
| B5 | P1 | 完善单位图例、端口约束、项目规则、工程对象与跨文档数据的单一权威 | 符号升级可迁移；图纸与设备表、管线表、仪表索引一致；authority 与 provenance 可查询 | 已完成（2026-11-14：① 报表与 EngineeringGraph 共享身份，JSON/CSV/UI 通过。② `metadata.migrations` 显式迁移复用 `replace_symbol`，旧 key 不成隐式别名。③ EngineeringGraph/ProjectIndexEntry 绑定目录指纹，目录变化与缺指纹旧行均触发 stale/rebuild，无数据库迁移。④ 终审覆盖项目规则分层、端口方向/选择/歧义、跨文档与历史缺失语义，178 项通过；真实 MCP `inspect_validation_profile` 返回 38 条规则和 64 位指纹。全量后端 2103、前端 184、浏览器 84+1、shared 9/9 通过） |
| B6 | P2 | 在 P&ID 主线成熟后再抽象通用 AgentCAD runtime / domain package | 第二域复用 runtime 且 P&ID benchmark 不退化；不得提前稀释 P&ID 交付 | 暂停 |

### C. 用自动验收与修复闭环把“画好”变成证据

| ID | 优先级 | 任务 | 完成证据 | 状态 |
| --- | --- | --- | --- | --- |
| C1 | P0 | 将用户要求编译为需求满足检查，而不只检查 transaction/schema | 必需设备、类型、位号、端口、连接度、系统边界、utility、loop 均能逐项对账 | 已完成（2026-11-14：设备/类型/位号/端口、取压度数、required_loops、双端口 utility 与主工艺 OPC 路径均有逐项证据；断环、缺侧、错介质、断链和删除关键连接均拒绝且零写入，utility-only 不误报主工艺断链，MCP compile 同步返回 typed requirements；后端 2088、前端 184、浏览器 84+1、shared 9/9 通过） |
| C2 | P0 | 统一工程、拓扑、连接、tag、项目规则与 cross-document 校验 | stable issue code 可定位对象；critical topology、重复 tag、broken off-page、invalid reference 均为 0 | 已完成（2026-11-14：语义编译复用 canonical validation 与 project_index 新鲜文档配对；critical endpoint/IR identity、重复 tag、空或不存在 target、缺失反向 OPC、同向及歧义配对均返回对象定位并拒绝且零写入。双向 target、相反方向和唯一 connection_id 支持显式消歧；显式 SafeDelete(detach) 保持冻结契约，read-only 仍报告 dangling。冻结 corpus digest/SHA 未变；后端 2094、前端 184、浏览器 84+1、shared 9/9 通过） |
| C3 | P1 | 建立语义 + 图面双检查，覆盖布局、路由、标签、图幅和视觉冲突 | render inspect 能返回机器可读问题；严重重叠、非预期穿线、裁切和错误 crossing/junction 为 0 | 已完成（2026-11-14：既有 `get_drafting_report` 返回 typed gate/findings/ports/crossings/junctions，`validate_document` 同时运行 diagram-quality、EngineeringGraph 与工程报表；真实 MCP 负例检出文字重叠/越界、穿设备、非桥接交叉和悬空端点，正例 `gate=100`、validation errors=0、drafting findings=0，revision 均不变。关联 239 项通过；全量后端 2103、前端 184、浏览器 84+1、shared 9/9 通过） |
| C4 | P1 | 用 issue code 驱动局部 repair / replan，并限制重复失败与无限循环 | benchmark 证明修复优于一次性整图生成；修复不引入新错误，不整图重画，不绕过审批 | 已完成（2026-11-14：人工标注漂移触发 redraw_target_drift，整图重绘安全拒绝；审批后的局部修复仅改目标标注、其他元素逐项不变且越界消失，审批消费/undo-redo/审计通过；既有 bounded repair 回归与全量 2073 项通过） |
| C5 | P1 | 打通 PDF/DXF/项目包导出与 readback 验收 | 几何、文字、线型、图层、图幅、revision 与源文档一致；失败不伪造交付成功 | 已完成（2026-11-14：真实 PDF 一页经 pypdf/liteparse 与 pdftoppm 检查，可见文字、图号、图框、A3 页面与标题栏完整，隐藏内容未泄漏；DXF 14 实体/2 图层及管线 LWPOLYLINE 通过独立 ezdxf audit；项目包 5 成员经独立 verifier，pins/漂移拒绝成立。关联 103+9 项通过；全量后端 2103、前端 184、浏览器 84+1、shared 9/9 通过） |
| C6 | P1 | 建立模型可替换的生成、局部编辑、修复、歧义与大型图纸 benchmark | 每个候选模型跑同一 corpus 与最小真实 completion；核心能力由工具和校验保证 | 已完成（2026-11-20：Kimi K2.8 Preview（`kimi-for-coding`）以 `thinking_level=max`、受管 Kimi CLI 和当前“本地 PI/TI/FI 指示仪”语义完成最终真实矩阵；报告 `reports/model-matrix-kimi-k28-preview.json` 为 **18/18、repetitions=3、failed=0、blocked=0、pass_rate=1、convergence_rate=1、accepted=true**。三个复杂整图均经 1 次重规划通过，图面 **98/97/97** 且质量问题为 0。工艺支路显式 transmitter 已由编译器归一化为本地指示仪；结果断言失败会进入 staging 重规划闭环，provider 瞬时故障有默认 1 次有界重试且不计入模型 replan。完整后端 2156、前端 185、浏览器 88+1、shared 9/9、secrets、ruff、build、diff-check 通过。局部 replace 第 3 轮保留 ANNOTATION_OVERLAP、94 分非阻断警告；首轮 15/18、旧语义通过报告、17/18 与 blocked 复验报告均单独保留，不覆盖历史结论） |
| C7 | P2 | 用真实项目试点检验工程交付价值 | 真实工程师完成新建或修改、外部意见闭环、完整审计与人工批准，达到 Charter M9 | 待办 |

### D. 把 UI 做成审查台，保留最小人工修正

| ID | 优先级 | 任务 | 完成证据 | 状态 |
| --- | --- | --- | --- | --- |
| D0 | P0 | 撤下 OpenCAD 主界面与主验收，恢复 SVG 唯一主画布 | 无 OpenCAD tab/切换/实验入口；右栏 7 个 tab 单行可见；OpenCAD UI E2E 不再进入主套件 | 已完成（2026-10-24） |
| D1 | P1 | 以自然语言任务、图纸预览、需求状态、问题清单为主工作区 | 用户不拖符号也能从工艺说明到达可审查图纸；关键状态不藏进高级面板 | 已完成（2026-11-14：右栏默认 Agent，自然语言出图/改图及需求账本、歧义回执、审批、质量证据和结果整体移出高级设置；默认入口回归先 RED 后 GREEN，NL 18/18、全量浏览器 85+1、shared 9/9 通过；四张 macOS 视觉基线经实际图像审查后更新，Linux 基线未改） |
| D2 | P1 | 展示 semantic diff、visual diff、影响范围、验证证据与未完成项 | 人能读懂“新增/删除/改了什么、为什么、还有什么没完成”，不审查低层 JSON patch | 已完成（2026-11-14：semantic diff、ghost before/after、直接/一跳影响范围、精确 after 质量回执与需求账本均接入真实 shared 出图/改图/撤销重做；自动检查不冒充正式批准） |
| D3 | P1 | 保留撤销、重做、检查点、审批与高风险变更边界 | Draft 编辑可撤销；工程/安全变更按权限确认；AI 永远不能自行 Approved/IFC/AFC | 已完成（2026-11-14：历史面板可创建低层 `checkpoint` revision，复用同一事务/历史/审计/undo 并保留 NL 语义源，预览零几何变化；检查点恢复与 redo 均先 RED 后 GREEN。精确一次性审批、工程变更确认、agent 不得决定批准/发布由既有回归复核；后端 2107、前端 185、浏览器 86+1、shared 9/9 通过） |
| D4 | P1 | 保留选中对象后语言修改和少量手动微调，停止通用 CAD 编辑对齐 | 属性修正、局部移动与查看可用；不新增第二套工具栏或内核撤销栈 | 已完成（2026-11-14：真实浏览器验证选中设备与直连管线进入语言规划范围，未选设备不变，精确审批后写入并撤销恢复；属性批量修正、局部拖动、路由微调、锁与分组复用现有事务。未新增生产代码、第二套工具栏或撤销栈；关联 15 项、全量浏览器 87+1、shared 9/9 通过） |
| D5 | P2 | 改善长任务进度、取消、模型状态和错误恢复 | 用户知道当前阶段、有效超时、是否可取消、失败是否产生副作用；无假连接成功 | 已完成（2026-11-14：自然语言生成显示服务端有效超时，支持停止等待并按代际丢弃迟到结果，revision 不变；普通 Agent/模型探测停止、真实 completion 状态、失败零写入及提交中断精确回读均有回归。取消不冒充服务端撤销，写入中断不盲目重试；关联 25+27 项、全量浏览器 88+1、shared 9/9 通过） |

## 5. 执行顺序

### Wave 0 — 方向收敛（本轮）

- 完成 D0，同步 `docs/product-vision.md`、`docs/architecture.md` 和 `frontend/src/opencad/README.md`。
- 主测试不再包含 OpenCAD UI；可选纯适配测试通过 `npm run test:opencad` 独立运行。
- 先用现有视觉基线做断言并审查实际图像；只有存在本次有意的剩余视觉差异时才更新对应平台基线，不跨平台伪造 Linux 证据。

### Wave 1 — 可信度阻断项

- 依次完成 A0–A5；在 false-complete、原子性、权限旁路和 undo 生命周期未闭合前，不扩新功能。
- 同时建立 A6 的 frozen 基线，所有后续优化与修复对照同一批真实场景。

### Wave 2 — 单条 AI 纵切可用

- 从现有 M8 / Golden Drawings 语料选定至少 3 个代表场景，覆盖从零生成、第二句局部修改和导出。
- 每个场景必须做到需求 100% 有交代、无 false-complete、关键工程错误为 0；不能只报告 HTTP 成功。
- 串联 B1–B4、C1–C4、D1–D2 的最小实现，避免再横向扩功能。

### Wave 3 — 图面质量、修复与交付

- 扩大 frozen corpus，完成 C3–C6、B5、D3–D5。
- 用首稿成功率、自动修复成功率、人工修正次数和导出 readback 证明质量提升。

### Wave 4 — 真实工程试点

- 完成 C7；真实试点证据不能被 synthetic benchmark 或既有技术 Gate 替代。
- P&ID 成熟前不启动 B6。

## 6. 长期质量门

| 维度 | 必须持续满足 |
| --- | --- |
| 需求完整性 | 需求记账覆盖率 100%；静默遗漏 0；false-complete 0 |
| 事务与治理 | 部分落库 0；越权写入 0；失败未 closeout 0；高风险操作可撤销、可审计 |
| 工程正确性 | critical topology、重复工程位号、broken off-page、invalid reference 均为 0 |
| 图面质量 | 发布候选无严重重叠、非预期穿线、裁切和错误 crossing/junction；确定性检查可复现 |
| 自动修复 | frozen corpus 持续记录首稿与修复成功率、修复引入错误数和人工修正次数，不以单次演示代替趋势 |
| 导出交付 | 必需 PDF/DXF/项目包 readback 全通过；导出失败不得报告交付成功 |
| 人工责任 | readiness 只给证据；正式批准人工完成率 100%，AI 自动正式批准为 0 |
| 模型可替换 | 核心 corpus 不依赖某家 provider 的私有行为；无模型时工程数据和 validator 仍可靠 |
| 标准回归 | 后端 pytest/ruff、前端 unit/build、真实后端浏览器 E2E、视觉验收及共享部署安全检查按变更范围全部通过 |

## 7. 新功能准入规则

任何新任务开始之前必须回答：

1. 它属于 A/B/C/D 哪条轨道，改善哪个 AI 成功指标？
2. 它是否强化而不是削弱 Charter P0？
3. 它离“工艺输入 → AI 成图 → 自动验收修复 → 人工审查 → 导出”更近了吗？
4. 用什么真实场景、负例、故障注入和端到端证据证明？
5. 是否引入第二份工程真相、第二套撤销/审批或新的手工编辑器对齐负担？

不能清楚回答的任务，默认不做。
