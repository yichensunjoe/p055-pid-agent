# P&ID-Agent 架构

> **现状对账（2026-10-09，M6-2B-D1）**：本文档描述的是**单文档内核**（document/transaction/history/
> planner 分层），该内核至今保持有效。自 M10 起仓库已扩展为多域治理架构，本文未覆盖的部分以
> 各里程碑封账文档为准：`runtime/` 中性端口与 Harness（M10）、`documents_registry` 与 Cable 第二域
> （M11）、项目图谱/工程链接/readiness/确定性交付包（M12，`reports/m12-closeout.md`）、受治理多域
> 变更集（M13，`reports/m13-closeout.md`）、M6 治理化语义摄取（Phase-1/2A 契约与实现，Phase-2B
> 设计基线 `reports/m6-phase2b-design.md`）。下文的「单一文档真相源」原则在单文档内核内仍然成立；
> 在工程写入路径上，M6 的 P&ID 写复用 `DocumentService.apply_transaction`（apply-v2），
> 而全平台所有写入均受各自已批准的 domain transaction / governance executor 约束
> （如 M13 多域原子变更集执行器），不存在任意直写路径。

> **Phase 4B 对账（2026-12-10）**：`svg_vector.py` 将安全 XML、仿射变换、路径、文字和本地引用归一化为只读矢量观察；`m6_svg_adapter.py` 复用既有 M6 pin → 区域 → proposed candidate → 人工确认 → patch → apply-v2 → revert 链。未确认前只写独立审查队列，目标工程文档保持原 revision；没有新增 HTTP/MCP 写面、数据库 schema 或第二工程写路径。无法证明的类别、方向、CSS/引用语义与超限输入均 fail-closed 为 `unresolved` 或稳定错误。
>
> **Phase 4C 对账（2026-12-11）**：`multimodal_pid_corpus.py` 从同一 governed Document / EngineeringGraph 派生 SVG、DXF、DEXPI、栅格、检测/端口/管线/OCR/邻接标注与 PIDQA。`semantic/spec.json` 同时保存原始 `intent_spec` 与去除时间戳的最终 Document，图例覆盖只按最终 Document 统计。场景只使用自研图例、已审查工程先验和既有材料化/导出事务；多页模板是真实 OPC 入口/出口与并联泵链，覆盖样本由泵主管链加一个合法短链覆盖对象组成，不陈列孤立设备。PIDQA 按最终交付题集计算 digest；标注绑定源 PNG 哈希，clean150/200 使用真实 DPI，退化共享文档到像素的仿射证据。输出目录、staging、恢复记录和 backup 均不入 git；生成器只写独立语料目录和临时 SQLite，不增加生产写面、schema migration、人工 gold、校准结论或 M6 Final Acceptance。Phase 4C 实现 `f63405f9f2657514ee03b1fe3e81bd60dc10cfe8` 已提交并推送，且为当前 `main` / `origin/main` 的祖先；后续 `dd00dcb` 仅补充部署交接。
>
> **Phase 5A 对账（2026-12-11）**：`pid_detector_dataset.py`、`symbol_detection_class_map.json` 与 `scripts/build_pid_detector_dataset.py` 组成离线、research-only 的检测语料构建面，不增加 REST/MCP/工程写面、schema migration 或 ML 运行时依赖。149 个稳定检测类显式覆盖 32 个 Digitize 来源和 144 个可见精确图例；外部检测永远没有 `exact_symbol_key`，合成检测保留真实 exact key。严格适配器按实际平铺 JPEG 与标签目录恢复外部 split，并验证 Phase 4C 的八种栅格变体、图像/标注/哈希绑定和跨 split 隔离。真实输出为 **4,500 图 / 98,250 框**，四组为 `mixed_train=2400`、`synthetic_val=1200`、`external_val=100`、`synthetic_test=800`；`data.yaml` 只使用 mixed train 与 synthetic val，外部 val 和自研 test 分别使用独立 evaluation-only 配置。原子 staging、非覆盖默认、显式 overwrite 备份、提交锁和完整 manifest 校验保护输出；冻结源复放得到 9,005 个逐字节一致文件，根 manifest SHA-256 为 `9bada19faadd49a7c22e5c03fd3d935642deed11cb831d75ef602a4903d0429e`。证据见 `reports/pid-detector-dataset-summary.{json,md}`；本阶段没有训练、模型调用、mAP/F1/PIDQA 指标、5B 光栅摄取或 5C 基准结论。

> **Phase 5B 对账（2026-12-12）**：`raster_models.py`、`raster_geometry.py` 与 `raster_plugins.py` 形成 `pid-agent.raster-extraction/1` 双路观察包，绑定原始来源/栅格 SHA、页码、像素尺寸、提取器/几何过程、checkpoint/OCR、registry 与 class-map 身份；CLI 只处理一张图或显式选择的一页 PDF 并原子输出 packet，不接触 service/store。`vision-ml` 是独立可选环境，固定 `torch==2.12.1`、`torchvision==0.27.1`、`ultralytics==8.4.234`；Tesseract 5.5.2 与 `pdftoppm` 26.07.0 走参数列表子进程，普通运行时和 CI 不导入 ML/OCR 框架。`m6_raster_adapter.py` 是唯一 packet→M6 适配面，复用 pin→region→`file_semantic_candidates`→人工 review→compile/apply-v2→revert；候选始终生于 `proposed`、`calibration_class="not_measured"`，confidence 不授予写权限。来源与目标文档分离，初始放置只接受零原点及与 packet 像素完全相同的画布。零/多重精确类别、重复位号、宿主/端点等距、缺失或冲突方向及不支持拓扑均保留 `unresolved`；traced waypoints、junction 与 line metadata 仅作证据，不扩大冻结 compiler，也不新增 HTTP/MCP 写面或 schema migration。
>
> **真实 MPS 与预测身份**：最终训练确为 **12 epochs / 960 px / batch 4 / seed 20261211 / MPS**，只用 `mixed_train` 训练、`synthetic_val` 选择 best checkpoint；训练及推理的参数、输入和输出设备均为 `mps:0`。初始权重 SHA-256 为 `0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1`，best 为 `ff53ecb324e97ce26b638b520e718a2c171b3a5f1a17d839c1ab4c2d96d4dbd7`，last 为 `b5409a05ee15983c40f0aa6fd43940ed096cd6228c0a53385f35df555b331496`。预测覆盖 **900 个唯一数据集图像文件**（100 external-val + 800 synthetic-test），冻结 bundle SHA-256 为 `2a82708570cd6e8bc9f4c9df29abcbbda9e9abc24ce7af7607438f934d2a57dc`，source-index SHA-256 为 `25b6c9584939384bf504d565daeacbb8ede580a489cee97bcb0d6816e1de325a`；推理进程不读标注、QA、graph truth 或内部 source element IDs。独立新进程完整校验通过，抽样 18/18 整包 MPS 复放一致、18/18 确定性几何复放一致；MPS 复放与 5C 确定性评分是不同证据。
>
> **研究与领域边界**：真实 packet 含 2,870 个低置信检测、21,914 个低置信 OCR 和 1,230,236 个几何 issue；外部标题栏/边框/文字被追踪为工艺几何、thin-paper OCR 丢失、family-specific rotate 行为及 salt-and-pepper 噪声均在已查看 overlay 中可见。它们是后续独立评估与人工工程复核的真实研究限制，不是被隐藏的实现门禁失败。当前覆盖类别与两种合成 family/八变体不能证明跨域泛化；只目检 18 个代表 overlay 加一个外部分辨率局部裁切，未逐张检查 900 图，也未建立跨次训练 checkpoint 位级可复现性。**Phase 5B 当时未产生 mAP/F1/PIDQA 或校准结论；实测结果见下述 Phase 5C。**本阶段不构成 M6 Final Acceptance、工程批准或部署资格。完整身份和失败样例见 `reports/m6-raster-qualification.{json,md}`。
>
> **Phase 5C 对账（2026-12-12）**：`pidqa_reading_benchmark.py`、`raster_reading_metrics.py` 与 `scripts/eval_pidqa_reading_benchmark.py` 只在独立评分进程读取冻结 prediction bundle、混合检测集、Digitize/PIDQA 与 Phase 4C 真值，不调用模型/ML 框架、不修复预测、不写现场。源选择固定为 100 张 external val / 12,800 QA 与 100 个 synthetic test 源文档的 800 个相关变体 / 40,000 QA；公开问题不携带 GT、Cypher 或源内部 element/connector ID， unresolved/unanswered/unsupported 永远留在准确率分母。真实 Phase 4C `semantic/graph.json` 的字段名 `schema_name` 由适配层显式转换为 REST alias `schema`，源字节和全局 strict model 均不变。
>
> **真实分域指标**：external Symbol mAP@0.5 为 **0.11581478592743778**（31 个 GT-bearing 类，TP/FP/FN=2047/1597/9793），synthetic 为 **0.14964462590702102**（54 类，7182/394/1202）。synthetic Tag OCR F1 为 **0.62822436584494468**（TP/FP/FN=4396/1615/3588），Topology Edge F1 为 **0**（0/64700/7984）；未知像素边不冒充 process 类，低分原样保留。external 没有完整 word/edge truth，Tag OCR F1 与 Topology Edge F1 均显式 `not_measured`，query-specific Value/connection 不改名成 corpus-wide F1；校准同样 `not_measured`。
>
> **真实 PIDQA 与歧义**：external 总体 **1472/12800 = 0.115**，simple/spatial-count/value 均为 0，spatial connections 为 1472/3200 = 0.46；状态为 correct/incorrect/unresolved/unanswered/unsupported = 1472/1482/9846/0/0。synthetic 总体 **2376/40000 = 0.0594**，四类分别为 2376/5576、0/7968、0/6808、0/19648；五态为 2376/2337/13301/21986/0。官方 162 个 blank Value 按 `blank_as_empty_list/v1` 计入敏感性说明，nonblank empty 为 0，Butterfly 影响 **1,372** 个 external QA；Butterfly candidate 为 45，external/synthetic exact-symbol unresolved candidate 分别为 24/1398，observed exact candidate 均为 0。trivial zero/Boolean/empty-list baselines、逐类/变体/family/support/status 表、五态分布、逐条 reason 和真实失败输入均在 `reports/m6-raster-pidqa-benchmark.{json,md}`；八个 synthetic 变体是同一源文档的相关视图，不是 800 个独立工程样本。
>
> **独立复算与复放**：无 scorer import 的独立审计从官方 CSV 与报告内有序匹配记录重算 101-point AP、mAP 类数、TP/FP/FN、F1、全部 QA/status/trivial baseline 分子分母及 overall/category/variant/family/sample 切片，**5,704** 项断言通过。相同 CLI 新进程输出到临时路径后，JSON 与 Markdown 均逐字节一致，SHA-256 分别为 `969744a7a84916d673c2e79f14d9527b342637e1a87e69a13fe6374fa699f995` 与 `de0a5c0f8291555ddcf1cc1aa2fe011bfecba435ddc00e0902e8698188098fab`；这只是确定性 scoring replay，不混同 MPS inference replay，也不构成 M6 Final Acceptance 或工程批准。

## 设计原则

### 单一文档真相源

网页、REST、MCP 和内部 LLM 规划器不能分别维护一份状态。所有修改最终都必须转成 `TransactionRequest` 并由 `DocumentService` 执行。

这样可以保证：

- 浏览器移动设备或连接节点后，Agent 读取到的是同一份最新文档；
- Agent 生成期间有人修改文档时，旧 revision 会被拒绝；
- 撤销、重做和审计可以覆盖所有修改渠道；
- 后续增加插件或 Python SDK 时不需要重写状态逻辑。

## 分层

```text
┌─────────────────────────────────────────────┐
│ React 审查与修正工作区 / REST / MCP 客户端  │
└──────────────────────┬──────────────────────┘
                       │ TransactionRequest
┌──────────────────────▼──────────────────────┐
│ FastAPI / MCP adapters                      │
│ 参数转换、HTTP 错误、工具描述               │
└──────────────────────┬──────────────────────┘
                       │
┌──────────────────────▼──────────────────────┐
│ DocumentService                             │
│ 原子事务、revision、撤销重做、拓扑和场景摘要 │
└───────────────┬─────────────────┬───────────┘
                │                 │
┌───────────────▼────────┐ ┌──────▼───────────┐
│ SQLiteDocumentStore    │ │ SymbolRegistry   │
│ 文档与历史快照          │ │ 单位图例与连接口  │
└────────────────────────┘ └──────────────────┘
```

## 文档模型

`Document` 包含：

- `revision`：单调增加的并发版本；
- `canvas`：图幅、网格和背景；
- `layers`：可见性和锁定；
- `elements`：基础图元、设备符号、连接节点和语义管线；
- `metadata`：项目级扩展信息。

### SymbolElement

设备实例只保存：

- `symbol_key`；
- 位置、宽高和旋转；
- 位号或标签；
- 工艺属性。

具体形状和端口由 `SymbolRegistry` 提供。更换单位图例不会导致已有文档结构失效，只要保持 `symbol_key` 稳定。

### JunctionElement

连接节点表示真实的管线分支或汇合拓扑，而不是视觉上的线段交叉。节点提供固定的 `node` 端口，多条管线可以同时连接到该端口。

在编辑器中把连接节点放到既有管线上时，原管线通过一个原子事务拆分为两段，并分别连接到新节点。之后新增支路也连接到同一节点。移动节点时，所有关联管线同步更新。

### ConnectorElement

工艺管线不是普通直线。它保存：

- 正交折线点；
- `orthogonal`、`manual` 或 `direct` 路由模式；
- 可选 source/target 设备端口或连接节点；
- 管线或工艺标签。

这使 Agent 能理解“V-101 的出口连接 P-101 的入口”，也能理解“三条管线在 J-101 汇合”，而不只是看到互相重叠的线。

## 事务

事务包含一个或多个操作：

- `add_element`
- `update_element`
- `delete_element`
- `add_layer`
- `update_layer`
- `delete_layer`
- `clear_document`

执行过程：

1. 加载当前文档；
2. 检查 `expected_revision`；
3. 在内存副本上执行全部操作；
4. 验证图层、符号、端口、连接节点和正交路由；
5. 重新进行 Pydantic 文档级验证；
6. 写入新的 revision，并把旧快照压入 undo stack；
7. 任一操作失败则不保存任何变化。

## 历史

Alpha 阶段使用完整文档快照，优点是正确性高、实现简单，适合当前文档规模。后续文档变大后可以迁移为事件日志或增量 patch，而不改变 API 事务语义。

## Agent 规划与确定性制图

LLM 不直接写数据库，也不生成任意代码。复杂制图优先让模型输出不包含绝对坐标的 `DiagramSpec` 或语义操作，由确定性编译、布局和路由生成受控事务；低层 `TransactionRequest` 只作为受治理的兼容与高级客户端接口。

职责边界：

- 模型负责设备与仪表需求、工程分类、连接关系、系统归属和布局意图；
- 确定性系统负责坐标、尺寸、图幅、正交路由、避让、标注和视觉整理；
- 系统向模型提供真实图例、端口、项目规则和结构化 schema；
- 输出经过 schema、工程语义和事务校验，图例 key、端口、连接节点、图层和 revision 由服务层再次检查；
- 用户要求另以 requirement ledger 和完成度检查对账，transaction 合法不代表任务完整；
- validator 返回稳定 issue code，Agent 据此局部修复，而不是默认整图重画；
- 所有写入经过同一事务、权限、审批与审计边界，失败不得留下半张图或伪造完成状态。

## 渲染与可选 CAD 适配

SVG `EditorCanvas` 是默认主画布，主要服务图纸预览、对象选择、语义/视觉 diff、问题定位和局部人工修正。OpenCAD 等可选 CAD 适配器只能投影同一份工程文档，不参与另一套工程真相、撤销或审批；其纯适配测试与主验收分离。是否重新接入由 CAD 互操作或大型图纸渲染 benchmark 决定，而不是以人工编辑功能对齐为目标。

## 兼容策略

发行包、命令、界面和服务名称使用 `P&ID-Agent` / `pid-agent`。Python 模块路径 `agentcad`、旧 CLI 和 `AGENTCAD_*` 环境变量暂时作为兼容别名保留。

## 扩展方向

- 文件知识库应作为独立的 project context 层加入；
- 自动布局应生成事务，而不是绕过服务层；
- DXF/PDF 应作为 document exporter；
- 单位规则检查应读取同一语义文档并返回可定位到 element id 的问题。
