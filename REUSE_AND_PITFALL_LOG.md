# REUSE_AND_PITFALL_LOG — P055-PID-Agent

> 按问题关键词检索（开工仅读顶部前 50 行速查表，历史明细用 `rg <关键词> REUSE_AND_PITFALL_LOG.md` 定位），不默认通读、非每轮必写、不双写。只记录会复发且已有验证结论的问题，优先固化为测试或代码。

## 高频红线与架构不变量速查表

| 领域 | 硬性红线 / 架构不变量 | 必检门禁或做法 | `rg` 检索词 |
| :--- | :--- | :--- | :--- |
| **现场与运行器隔离** | 严禁污染 `data/pid-agent.db`、8000 服务及 `.freebuff/ tmp/` | 测试/实渲必设 `PID_AGENT_DATABASE_PATH=<tmp_db>`；工作树加 `PYTHONPATH="$PWD/backend"` | `现场库` `worktree` |
| **院标品牌与签审** | 唯一品牌 `国家电投 SPIC` · `电投钍能 DTTN`；禁伪造签审 | 全仓 0 旧院名禁词；非空签审须绑定已批准 `ToolApproval`（P0-10） | `DTTN` `ToolApproval` |
| **五级线宽与断口** | `cad_profile="dttn"` 纯黑五级线宽（`0.75~0.20 mm`） | 移除 `non-scaling-stroke`；交叉采用 `±1.25 mm` 主连次断跳空；双线 `E-1`、虚线 `H1` | `cad_profile` `跳空` |
| **CairoSVG 零乱码** | Cairo 仅取首字体且忽略 `paint-order`（吞黑字/出 `□`） | macOS 首字体锁 `Heiti SC`，字晕拆为底层纯白描边 + 顶层单次黑字，实渲 PNG `read_file` 目检 | `CairoSVG` `Heiti SC` |
| **防共线与三层方向** | 正交交叉检查抓不到同轴共段串管；箭头与拓扑易脱节 | 严查 `CONNECTOR_COLLINEAR_OVERLAP`；联合验端口 `direction`、`flow_direction` 与尖端向量 | `同轴共段` `三层方向` |
| **标注归属与禁内部ID** | 无碰撞不等于归属正确；禁 `JT-<hex>` / `.connection_*` | 无引线标签须过 Voronoi 最近宿主检查（远移必补 `0.76 px` 引线）；腔内/贴管直标取代底墙 | `最近宿主` `散文墙` |
| **1:100 厂房布置图** | 物理房间按 `1:100` 真实毫米投影，严禁抽象 `OPC` 入室 | 闭合轴网+三道尺寸链+双线屏蔽墙+足额阵列展开（如 `3×3=9` 台），OPC 入室直接 `ValueError` | `1:100` `OPC` |
| **冻结契约与受控写入** | M4/M5/M6/M7 历史指纹与唯一事务写面不可回退 | 新增规则走 `DECLARATION_EXTENSIONS`；`derived_from` 符号 `shapes` 须同步；M6 仅产 `proposed` | `DECLARATION_EXTENSIONS` `derived_from` |

## 2026-12-23 · 图例可见性变更须同步指纹与全部消费者，开放白底不等于开放描边，贴边弧顶宜用 Q 贝塞尔（E001-流程图引擎）

- 场景：GB 图例两轮全量 143/143 校对精修、隐藏非标 key 或新增通用符号后，注册表指纹、检测 class map、A1 默认目录、gallery、文本规划候选与多模态语料会同时变化；`registry.get()` 仍可取隐藏定义，默认目录若不过滤会继续展示隐藏项。开放槽白底若使用 `closed: true` 多边形会把顶口封住；`m7_symbol_geometry` 对 SVG `A` 圆弧按 `cx ± rx, cy ± ry` 计算保守包围盒，靠近画布边缘的膜头易触发越界；修改 `test_dxf_symbol_paths.py` 中 `GOLDEN_PATH_POINTS` 覆盖的图例若沿用原 `path` 下标会破坏共享语法回归表。
- 结论做法：可见性/几何收口后统一重算 `SymbolRegistry.fingerprint()`，令 class map 的 symbol mappings 精确等于可见集；默认目录显式跳过 `is_hidden`。`GB/T 2625` 就地 `mount=="local"` 仪表圆泡必须无中横线，仅 `panel`/`dcs`/`sis` 绘制中横线。开放白底用 `closed: false` 填充 polyline；贴边弧顶改用二次贝塞尔 `Q` 路径；退役 `GOLDEN_PATH_POINTS` 路径须迁入 `retired_paths` 并错开新 `path` 下标。`medium="signal"` 桥线统一 `0.76` 短虚线并与外部连接线零共段；三通 `JunctionElement` 默认及 DTTN 渲染统一 `#000000` 实心圆（自定义颜色保留）。
- 验证：最终 167 定义/143 可见/24 隐藏，168 类/143 映射，指纹 `b49ff5fe...`；隔离库后端全量 `3052 passed / 0 failed`、`quality-harness 9/9`、前端 `185+build`、A1/A2 图例 `100.0` 分，6 张最新实渲 PNG 逐张肉眼终审通过。
- 适用场景：内置符号库新增/隐藏/重绘、检测映射与合成语料维护、开放容器白底遮罩、SVG 弧边界与共享路径语法回归、DTTN 仪表信号线视觉验收。

## 2026-12-16 · 全库 144 图例精修、1:100 厂房平面布置图合成器、本图跨层窄旗标与亚 80 ms 加速（E001-流程图引擎）

- 场景：第二代院标套图仍存在 DWG 遗留 56~66 段碎线黑团阀门/储氚床、多层折行 3800 px 空回程死线、缺少 P&ID 法兰/变径/联锁微表与 `1:100` 物理厂房设备平面布置图，且顶层 `HANDOFF.md` 累积至 112 KB 挤占首轮上下文。
- 结论做法：① 全库 144 可见图例补齐 `#FFFFFF` 白底遮罩与 `1.32/0.76 px` 双层线宽，重绘 59 项 DWG 粗糙图例（锁死 M7 4 符号闭包与 `derived_from` 同源 `shapes` 不变量），并在 `SymbolRegistry` 引入 `blake2b` 内容摘要缓存；② 新增 `plant_layout_composer.py`（`A1` `1:100` 闭合圆圈轴网、外围三道 `45°` 斜线尺寸链、`600×600` 实心柱、`800~1000 mm` 双线辐射屏蔽墙与迷宫门、`3×3=9` 台衰变箱真实物理圆投影、双线管廊穿墙套管与指北针，物理房间禁入 `OPC` fail-closed）；③ `engineering_sheet_composer` 新增本图跨层分区接续窄旗标（消除 3800 px 空回程横管）、容器白腔居中位号、`±90°` 窄旗标及双短线法兰 `||`、大小头梯形、`FO/FC`、`H/L/HH`、嵌入式 3 列联锁微表，结合空间桶/AABB 预筛将复杂 A0 P&ID（495 图元）合成+质检+SVG 导出压至 `~77 ms`（A1 1:100 布置图 1,460 图元 `~43 ms`），双跑 SHA-256 100% 一致；④ 顶层重构 `AGENTS.md`（`4.48 KB`）、`GEMINI.md`、`.agents/skills/dttn-cad-drawing/SKILL.md` 并将 `HANDOFF.md` 无损归档瘦身至 `≤4 KB`。
- 验证：隔离库全量后端 **2945 passed / 0 failed**、Ruff 全绿、前端 **185 passed** + 双 build、隔离端口 `8019/4179` Web 画布 E2E 通过；尾气 V3 全套 6 幅院标图 + 图例总览 + Web 画布共 9+ 张高清 PNG 逐张 `read_file` 终审通过，现场库 173 图零写入。
- 适用场景：院标级 PFD/P&ID 与 `1:100` 建筑机电设备布置图确定性合成、全库图例视觉治理、毫秒级几何质检加速及 Gemini 4 Carbon 渐进式上下文治理。

## 2026-12-15 · 院标 CAD 五级线宽、断口跳空、CairoSVG 首字体字形与防共线图幅重构（E001-流程图引擎）

- 场景：单纯通过“零碰撞/零越界”门禁仍会产出“5000px 竖条小票+76 行散文墙+同粗细火柴盒”或“27 张 A2 99% 白纸+裸露 hex 哈希”；同时 CairoSVG 光栅化在 macOS 上把 `→/℃/×/³` 渲染成 `□`，且 `paint-order="stroke fill"` 字晕会被 Cairo 忽略导致白描边吞黑字、PDF 重复 `Tj`。
- 结论做法：① 建立 `cad_profile="dttn"` 物理毫米基准（`1 mm = 3.7795 px`，移除 `non-scaling-stroke`），落地纯黑五级线宽（`0.75/0.55/0.35/0.25/0.20 mm`）、`±1.25 mm` 主连次断跳空（`gap`）、双层套管（`E-1`）、伴热虚线（`H1`）与点划线撬块包络；② Cairo 预处理将 `paint-order` 拆为无文本底层描边/白底遮罩 + 单次顶层黑字，并按真实字形覆盖探测首选字体（macOS `Heiti SC` 回退链），根除 `□` 与重复 `Tj`；③ 扩充 `A0/A1/A2/A3/A4` 国家电投 SPIC·电投钍能 DTTN 双层图框（右→左 `1..16`、下→上 `A..M` 跳 `I`、左侧旋转会签栏、右下 `180×76 mm` 五层封闭标题栏+向上版次表），废除图底 `L01..L50` 散文墙，改为贴管平行/旋转 `-90°` 管线号、远端标签必配 `0.76 px` 引线及 `51×10 mm` 窄旗标分区 GPS（`/00X.15L`）跨页符；④ 路由引入已走管线段 `20 px` 平行通道偏置与 S 形折行+A0 黄金视口居中（占幅 `78%~82%`），`diagram_quality` 增量登记 `CONNECTOR_COLLINEAR_OVERLAP`、`ANNOTATION_FOREIGN_HOST_PROXIMITY`、`SYMBOL_TEXT_OVERFLOW`，重绘 13+ 个空白框气体图例并收敛阀门/OPC 比例。
- 验证：4 套 DTTN 专项与全量后端 **2874 passed / 0 failed**、Ruff 通过、前端 **185 passed** + 双 build、隔离 Web 画布 Playwright E2E 通过；全仓零旧院名禁词，现场库 173 图零写入；尾气系统 A4 目录 + A1 符号表 + A0 PFD + 双幅 A0 P&ID + Web 画布共 6 张高清 PNG 独立肉眼终审通过。
- 适用场景：设计院级 CAD 工程图渲染、CairoSVG 中英数符号光栅/PDF 导出、正交平行管廊路由、A0/A1 标准图幅自适应与跨页分区寻址。

## 2026-12-14 · 正交跨线检查会漏掉同轴共段，SVG 目检须与连接语义分开验收（E001-流程图引擎）

- 场景：ai-design-harness 归档的 7 张最终 SVG 虽记录全门 QC 通过，实际 A03/A05/A13/A15 均有不同连接共享正长度水平/竖直线段；A13 回用/排放、A15 氪装瓶/末端排放在视觉上直接连通。仅检查文字、跨线拱桥或 XML 可解析会全部放过。
- 结论做法：把同轴共段与严格正交交叉分开检测；除明确声明的同一物理管段/汇流节点外，不同 connector 的正长度共线必须 fail-closed，并联动验收端口、flow_direction、可见箭头和几何连通关系。管线说明、接口编号应从同一连接数据派生，不能另写散文。布置图、P&ID、符号图版须分别验收内容完整性，不以同构 SVG 或 metadata 声明替代图形。
- 实测与根因：26 文件为 12 份唯一内容，7 张最终版均 Chromium 实渲和 XML 复核；A05 5 组共段、A03 4 段、A13/A15 各 1 组。`diagram_quality.py` `_crossing` 对同向线段直接返回 `None`，当前 pair loop 因而没有 finding。浏览器实测未发现文字互相碰撞、整图越界或文字压线，但这不证明标注归属正确。
- OPC 邻近性补查：39 个 off-page 标注中 9 个离别的 OPC 更近；A03 IN01/IN02/IN03、A05 IN01/IN04、A13 OUT03/U09 及符号图对应项均可实测复现。`engineering_sheet_composer.py` 只选首个无碰撞候选并丢弃 `_far`，远端标注无引线；`diagram_quality.py` 无宿主距离或最近宿主规则。文字无碰撞不等于文字属于正确设备；OPC 应优先近宿主短标签+下表详述，远移必须有可见引线，且应验证宿主最近性或引线绑定。
- 适用场景：P&ID/PFD/BFD 路由验收、SVG 独立读回、跨页/跨图一致性、自动 QC 放行。当前仅记录缺陷和根因，未修改引擎或原始归档；后续修复先以这些真实失败图建立 RED 回归。

## 2026-12-12 · 真值适配要覆盖实际序列化，保守读图指标必须保留未解决分母（E001-流程图引擎）

- 场景：Task 4 hermetic fixture 以 REST alias `schema` 写 EngineeringGraph，冻结 Phase 4C 文件却实际使用字段名 `schema_name`；首次真实 900 图评分在任何预测打分前即被 strict model 拒绝。另一个解释风险是把大量 unresolved/unanswered 从 PIDQA 分母删掉，或把 query-specific 外部回答冒充 corpus-wide OCR/topology F1。
- 结论做法：只在 benchmark 源适配层把单独的 `schema_name` 显式转换为 `schema`，两个键同时存在仍拒绝；不改冻结源字节或全局 strict model。为实际字段名序列化增加 RED→GREEN 回归，再用完全相同 CLI 跑真实源。报告始终按 correct/all selected questions 计准确率，五态与 reason 公开；外部缺完整 word/edge truth 就保持 `not_measured`。
- 实测与验证：修复回归 RED `1 failed`→GREEN，focused 98 passed。external mAP **0.1158148**、QA **1472/12800**；synthetic mAP **0.1496446**、Tag F1 **0.6282244**、Topology F1 **0**、QA **2376/40000**。独立无 scorer import 审计以 **5,704** 项断言重算 AP/F1/QA/CSV 计数，真实双进程 JSON/Markdown 逐字节一致；1,372 Butterfly QA、162 blank Value 和低分均原样保留。
- 适用场景：冻结语料适配、REST alias 与文件字段名差异、真实 benchmark 首次落地、保守视觉读图、独立指标复算与确定性报告复放。

## 2026-12-12 · 光栅观察、真实训练与 M6/指标验收必须分层（E001-流程图引擎）

- 场景：真实 MPS 训练和大量 detector/OCR/geometry 输出容易被误写成“读图正确”；像素 route/crossing 也容易被误当成工程连接。另一个反复出现的现场风险是为了恢复历史文档数而删除同时发生的外部 Agent 工作。
- 结论做法：packet 绑定原始来源、栅格、checkpoint、OCR、registry/class-map 身份；推理只读 held-out 图像，不读标注/QA/graph truth。M6 仅产 `proposed + not_measured` 候选，类别/位号/宿主/端点/方向不确定就 unresolved，waypoints/junction 不强行进入冻结 compiler。冻结 900 个唯一图像的预测 bundle，另做新进程校验、MPS 与确定性几何分层复放及代表 overlay 目检；现场按 create history + audit provenance 对账并保留所有外部文档。
- 验证：12 epoch 实际 MPS、best `ff53ecb3…dbd7`、bundle `2a827085…57dc`、18/18 + 18/18 复放与全部门禁通过。2,870 低置信检测、21,914 低置信 OCR、1,230,236 几何 issue 和外部标题栏/薄纸/旋转/椒盐噪声均公开展示；5B 当时未产生指标，5C 实测见上条，真实运行和图面外观均不冒充工程质量。
- 适用场景：栅格/CAD 双路读图、概率模型接入治理摄取、held-out 预测证据、研究与正式工程批准分界、共享现场库的只读交接。

## 2026-12-11 · 数据构建要保护报告写入边界并验证量化后的标签（E001-流程图引擎）

- 场景：数据集 CLI 若允许 `--report` 任意落盘，可在验证后覆盖输出 manifest/标签、来源清单或类别表；YOLO 坐标固定保留 8 位小数也可能把合法极窄正框变成零宽框，而读回只查语法会漏掉。
- 结论做法：构建前解析并拒绝 output、双来源树和 class-map 内的报告目的地及已有 symlink；外部常规报告用 sibling 临时文件 + flush/fsync + 原子替换。YOLO 原值和格式化值都验 finite/positive/in-image，验证器对实际输出逐行做同样检查；不裁剪、不静默修复。
- 验证：输出/来源/符号链接目的地和原子失败均有 RED→GREEN；极窄值与边界舍入负例通过。专项 124、后端 2549、前端 185、浏览器 88+1/shared 9/9、质量 9/9；真实 9,005 文件前后 tree/root 哈希不变。
- 适用场景：任何带额外报告路径的数据交付 CLI、归一化检测框序列化、原子文件输出和量化后读回验证。

## 2026-12-11 · 检测语料按实际源布局、逐行标签和独立评估域验收（E001-流程图引擎）

- 场景：Digitize 镜像 README/`data.yaml` 声明嵌套 `images/{train,val}` 与 58,998 框，实际却是 500 张平铺 JPEG 和 59,498 行标签；外部 32 个粗类也不能冒充本地 144 个精确图例。
- 结论做法：按内容解码图像，以 `labels/{train,val}` 恢复 split，哈希钉住源声明并保留全部合法实际标签，不为符合 README 删改数据。显式稳定类别表分离 detection class 与 exact symbol；外部 exact key 永远缺省，合成样本保留真实 key。训练/验证配置只含 mixed train 与 synthetic val，external val 和 synthetic test 各自 evaluation-only；构建使用 staging、非覆盖默认、原子恢复和完整 manifest 校验。
- 验证：实测 400/100、47,658/11,840 框与 500 唯一图像哈希；真实输出 4,500 图/98,250 框，独立审计重算 38,503 个源哈希，9,005 文件复放逐字节一致。Task 5 完整后端 2534 passed、前端 185、浏览器 88+1、shared 9/9、质量 9/9；这些证据不涉及训练精度或真实域泛化。
- 适用场景：外部 YOLO/COCO 镜像、合成检测语料混合、粗类到精确图例映射、跨 split 防泄漏和确定性数据交付。

## 2026-12-11 · 五模态语料必须按最终 Document、真实连接与交付题集验收（E001-流程图引擎）

- 场景：初版 500 张虽能通过生成器，却被独立审查发现 val/test 模板重复、Spec 与实际图例不一致、孤立工艺硬件、QA alias/digest 失效；多组件覆盖画廊又在不同端口几何下反复不可路由。唯一 semantic digest 含文档名，不能发现跨 split 内容重复。
- 结论做法：`semantic/spec.json` 同时保存 `intent_spec` 与最终 Document，覆盖只按最终 Document 计算；多页使用真实 OPC 并联泵模板，覆盖样本改为已审查泵主管链加一个合法短链对象，由独立 coverage 序号驱动。非仪表不写 measurement；无方向/零端口附件不强接。QA 使用 alias、四类均衡截断并重算交付 digest；标注绑定源 PNG，YOLO/COCO 分列映射，clean150/200 用真实 DPI，seed 驱动场景/退化，覆盖提交保留恢复记录与备份，测试在 tmp_path 自生成。
- 验证：4 Critical + 6 Important 全部 RED→GREEN；500/500、144/144、250/150/100、每族 50、QA 34–50，37000 文件与 4000 变体投影审计通过，两个目录全树字节一致；完整后端 2425 passed，10 族 × 8 变体 overlay 目检通过。
- 适用场景：合成多模态 CAD 语料、图例覆盖、跨 split 去重、几何/标注复现、长期生成任务崩溃恢复。不要把“生成成功”或文档名唯一性当作语义正确和 held-out 隔离证据。

## 2026-12-10 · 矢量 SVG 治理摄取要同时守输入、语义与资源边界（E001-流程图引擎）

- 场景：Wikimedia 33 个 `.svg` 中 31 个实际是 429 HTML；独立审查又发现外国命名空间、垃圾数字/path token、元素 id 冒充图例、嵌套组重复归类、CSS 隐藏语义、tspan 文本损坏、use viewport 误算和指数扩展风险。
- 结论做法：按内容验证 SVG，公开下载先备份并校验根节点再替换；M6 只产 proposed 候选，类别只认显式属性/组级精确名称，连接必须有方向与几何端点双证据。数字和 path 必须完整词法消费；冲突、未知 CSS、不支持 viewport 全部 unresolved；inline run/tail 原文保留。
- 资源与评测：限制输入字节、XML 节点/深度、use 扩展/深度及几何数；聚类用扫描线+有界空间网格。坏链接逐文件记 `read_error`，不得中止全语料，微标签精度必须带分母，不能外推全语料。
- 验证：审查 9 项 Important 均 RED→GREEN，M6 关联 **238 passed**；真实报告 22/33 可摄取、10 HTML + 1 DTD 明示拒绝、双跑字节一致，原生 confirm→apply→revert 与审计通过。
- 适用场景：不可信矢量 XML、SVG `<use>`/CSS/tspan、M6 语义摄取、外部语料恢复与可复现离线评测。

## 2026-12-10 · 联合端口/跨线判断与工程先验的全链验收（E001-流程图引擎）

- 场景：S2 逐端点端口歧义还掩盖回流环排序问题；S6 同一设备不同端口交叉被检测、质量、材料化和 SVG 共同跳过。Phase 4A 初版又暴露 CLI 可覆盖输入库、模板不可 finalize、否定/全图触发、实体幂等失效和假 OPC 证据。
- 结论做法：仅接受普通 process 双未定端点的唯一最优联合分配，其他介质/平局继续拒绝；简单 SCC 沿真实边排序。交叉只按真实线段内点判定，跨线样式进入材料化 digest。先验库重算指纹并校验端口方向；否定词不展开，edit 只处理 delta/点名宿主，实体与连接 ID 同时验幂等。CLI 禁止输出等于输入 SQLite。
- OPC 与模板：真实对端 Document、revision、反向 OPC、共享 connection_id 和回本图 target 缺一不可；独立 `materialize_canonical_layout_with_priors` 写本地 OPC，不改变原冻结签名。五类模板必须全部经过 finalize/materialize，不能只数对象。
- 验证：S1–S6 35/35、107/107、zero-touch 6/6、manual ops 0；真实 OPC 与泵模板提交、undo/redo 通过；质量门 9/9、M5 dev 24/acceptance 72/scale 5、独立 reviewer 的 Critical/Important 均以 RED→GREEN 关闭。
- 适用场景：多端口联合消歧、共享设备跨线、版本化工程先验、跨页 OPC 证据绑定、只读候选蒸馏。

## 2026-12-04 · 独立读回要按真实格式对象边界解析，视觉修复必须先影子验收（E001-流程图引擎）

- 场景：Cairo PDF 会把文本拆到多个 Tj，也会把不同对象合并进 TJ；SVG 透明文字、transform 内标签和只有 `jump` 属性无实际 mask/arc 的跨线会造成假通过；DXF `element:port` 字符串无法安全表示含冒号 ID。
- 结论做法：读回只消费真实 SVG/PDF/DXF，不回读源 Document；PDF 保留操作级分离/同坐标合并投影，SVG 检查可见性、仿射边界和真实桥接几何，DXF 使用独立 element/port XDATA。工艺拓扑复用 IR 的介质与 engineering-kind 分类，不把仪表 tap/仪表间信号算成工艺边。
- 修复边界：视觉 finding 永远无工程写/审批权限；局部修复最多两轮，每轮先在 shadow 上验证语义 digest、质量和独立 finding 收敛，再经既有事务写入。zero-touch 还必须排除 semantic mismatch、最终 ledger 未满足及真实人工修正。
- 验证：真实 S1–S6 读回 78/78，zero-touch 4/6（S2 明确歧义、S6 一个跨线余项）；文字裁切/重叠/跨线负例均独立检出并修复归零且 digest 不变，新基线双跑字节一致。
- 适用场景：工程图导出读回、PDF/SVG/DXF QA、盲 VLM 探针、纯排版自动修复与零人工微调基准。

## 2026-12-03 · DEXPI 摄取要把来源字节、编码安全和反向映射不确定性显式锁住（E001-流程图引擎）

- 场景：DEXPI XML 导出/摄取初版评测报告把随机源文档 hash 当文件 SHA；DTD 检查只拦 UTF-8 字节；反向类名表 last-wins 把 Tank/Vessel 映射成其他设备；pin 文件 A 后可误 ingest 文件 B。
- 结论做法：报告使用原始 XML SHA 与确定性摘要，双跑字节一致；先统一解码 UTF-8/UTF-16 再拒绝 DTD/ENTITY；多义类没有 AgentcadSymbolKey 就 unresolved，不按位号首字母猜仪表；ingest 前核对 payload SHA == pinned source metadata SHA。
- 验证：11 项专项通过，9 份真实样例临时库评测且目标 r0；独立复核无 Critical/Important；全量 2236 passed。
- 适用场景：工业 XML 双向互操作、M6 治理摄取、可复现离线评测。

## 2026-11-30 · 宏观功能带不能破坏既有对齐与 step-2 契约（E001-流程图引擎）

- 场景：仪表带最初在 hosted 对齐之后重排所有仪表，破坏 tap 共线并制造 Z 形；分阶段回退又揭开自由仪表进入带后 step-2 原位断言冲突；G4 若对所有线开放会把 fail-closed 变成无差别绕行。
- 结论做法：hosted 与带工艺连接的仪表不进仪表带，主链 flatten 排除全部仪表；功能带同带等高水平展开、逐阶段重叠回退；顶部走廊只对 relief/vent/flare/recycle 或逆序边开放并按 connection_index 分层；分幅器只读并生成对称 OPC 对。升规则版本 /7 而不改 digest 结构。
- 验证：reference_topology、step-3、layout identity 等 300 项定向绿，独立复核无阻断；最终全量 2225 passed。
- 适用场景：在冻结布局引擎上增加宏观排版规则、G4 回流/泄放、自动分幅。

## 2026-11-30 · 局部 replace 只在真实碰撞时动标注，图幅导出必须同时防纵横向溢出（E001-流程图引擎）

- 场景：替换符号尺寸变化导致标注压线。初版“候选优化”即使无碰撞也移动标签，破坏既有操作序列；virtual label 的质量测量认 override，但 SVG 不读 override；A3/A2 只查纵向会放过横向超宽。
- 结论做法：先测当前标注碰撞分数，非零才做 8 方位+短引线局部重定位；override 坐标按元素 translate/rotate/scale 逆变换进入 SVG；图幅对内容最大 x/y 都 fail-closed；签审非空必须绑定真实 approved/consumed ToolApproval 且批准人一致。
- 验证：无碰撞 replace 保持原操作序列，碰撞场景零 ANNOTATION_OVERLAP 且 ≥98；SVG 与测量同位置；A3/A2 纵横向溢出均有负例，三格式 readback 通过。
- 适用场景：局部编辑后的标注修复、虚拟标签渲染一致性、标准图幅与签审治理。

## 2026-11-29 · 新增 validator 要走显式 M4 增量，不改冻结 release 前提（E001-流程图引擎）

- 场景：Phase 1A 新增 process-engineering validator 与 7 条规则。直接加入规则目录会改变 M4 manifest、validators_run 与 quality-harness 审核快照；若默认加入 required_validators，还会改变历史 release policy。
- 结论做法：规则逐条登记 `DECLARATION_EXTENSIONS`；新 validator 运行并发布 findings，但不进入冻结 built-in required validators；M4 fixture 投影只过滤新增 validator，不能误过滤已有 diagram-quality 的增量规则；quality-harness 的 EXPECTED_RULE_CATALOG 作为独立审核快照显式追加。profile 新 pattern 字段必须编译校验、限定可配置规则并进入 fingerprint。
- 验证：专项 21、M4/validation 116、quality-harness 8、全量后端 2194 全绿，冻结 JSON 未改；独立审查发现的三层方向问题已补真实符号尖端几何校验。
- 适用场景：给既有确定性校验体系增加新规则族、扩展 profile 配置、维护冻结语义基线。

## 2026-11-29 · 全量测试也必须隔离现场库，陈旧 pyc 会伪装成源码缺陷（E001-流程图引擎）

- 场景：Phase 0 全量 pytest 首跑 3 失败：两个 corpus identity 因陈旧 `backend/tests/__pycache__` 内嵌已迁移旧路径，`inspect.getsource` 读不到函数源码；凭据扫描命中旧 `.superpowers` SDD 进度文本。现场库另被 `test_surface_contract.py` 的 `create_app()` 默认数据库路径写入两张 Grid r0。
- 结论做法：仓库迁移后先清测试 `__pycache__` 再判断代码缺陷；凭据命中文件移出仓库且不阅读密钥。任何创建真实 FastAPI app 的测试都必须显式使用临时 SQLite；默认 `PID_AGENT_DATABASE_PATH` 指向现场时，普通 `TestClient(create_app())` 会真实落库。残留测试文档通过受控 DELETE + expected_revision 清除，并复核文档数与 integrity。
- 验证：3 个失败清理后转绿，全量复跑 2171 passed；现场恢复 147 图、v17、integrity ok。
- 适用场景：仓库路径迁移、全量测试、SQLite 现场保护、凭据卫生。

## 2026-11-29 · 多 worktree 收口要先备份现场库，再分组提交与精确移植（E001-流程图引擎）

- 场景：主目录停留在旧分支且带 DSH 现场与 147 图库，另一 worktree 有 A0–D5 大量未提交成果，main 又在第三棵工作树。直接切分支会丢文档/语料或覆盖现场。
- 结论做法：先停服务并用 sqlite3 `.backup` 做 v11 快照，再暂存跨分支文档、打 archive tag；先进成果按后端/符号矩阵/前端文档三笔提交后合并 main；DSH 只移植清单内文件与接线，布局引擎保留 main 新版，仅新增独立 `align_inline_flow_ports`，不回退 `auto_layout_geometry.py`。
- 验证：DSH 15/15 与同步闸门通过；完整迁移与全量验收见 HANDOFF。
- 适用场景：多 worktree 分叉收口、生产 SQLite 升级、旧分支精选移植。

## 2026-11-29 · gdown 拉 Google Drive 大目录会静默零落盘（E001-流程图引擎）

- 场景：`uvx gdown --folder <drive-folder> -O <dir>` 拉 Dataset-P&ID（500 子目录 × ~7 文件）。两轮：第一轮约 5.5 分钟日志停在 "Retrieving folder 395" 后进程消失；第二轮 20+ 分钟 0 文件落盘、进程仍活在目录遍历阶段，目标目录始终为空。
- 结论做法：大批量公开数据优先找 **git 镜像通道**（本例 yunwoong7/digitize-pid-yolo 把同一 500 图+YOLO 标注 git 化，直接 clone 稳定落盘）；gdown 只作补充。`--remaining-ok` 在 gdown 6.5.2 不存在（usage error）。
- 踩坑点：「Processing file」日志 ≠ 文件落盘；后台任务 completed ≠ 成功（管道 `| tail` 吞中间输出，排障去掉管道看全量）。
- 适用场景：Drive 文件夹批量下载、外部语料收集。

## 2026-11-21 · 图面合格需同时核对信息完整性（E001-流程图引擎）

- 几何满分曾放过空设备名和未接线的仪表。把图名、设备名、接口去向、逐线说明纳入明确输入，由引擎画到同版图纸，并要求申报的仪表连到实际设备或管线端口。用带测点的合成图在浏览器验收文字和实线，保留独立校核对上游范围的判断。
- 试画先做不落库的完整预检。已经登记的试画记录留档并退出新检查包，避免失效试画反复挡住正式新版。

## 2026-11-20 · 制图入口要先对齐端口再走线（E001-流程图引擎）

- 旧语义编译入口有端口对齐，新结构化入口使用图元顶边作为排布基准。不同高度符号的管口错位后，路由正常连通，原来只针对已共线端点的绕弯检查会放过这张图。
- 对起止端口朝向相容且能直连的单链，先统一真实端口中心线，再用现有路由。用 OPC 与罐体锁定端口锚点、全局水平线和每段折点数量。图面连接与独立 QC 保持各自的验收依据。

## 2026-11-19 · E001 迁移后重装可编辑包与 CLI（E001-流程图引擎）

- 项目迁移后，DSH 直接执行的 `.venv/bin/pid-agent` 可能保留旧 Python 路径，可编辑安装也可能仍加载旧目录。先核对真实启动脚本，再用目标虚拟环境的解释器重装本地 `pid-agent` 可编辑包，保留已装运行依赖。用入口脚本在临时 SQLite 上验证 `GET /api/v2/documents` 以及合成图纸导出。

## 2026-11-20 · 模型矩阵要把结果断言与 provider 瞬时故障纳入有界修复闭环（P055-PID-Agent）

**场景**：本地仪表语义首轮复验 17/18：复杂图第 2 轮事务合法、图面 97 且无质量问题，但提交后的场景拓扑断言失败；旧矩阵直接判 failed，没有继续 replan。次轮前 12 个场景全过，第 3 轮 6 个场景约 3 秒内全部 `provider_connection_failed`，而最小 Kimi 调用随后成功，确认是瞬时连接/限流而非登录态失效。
**结论做法**：矩阵候选必须先在内存 staging 上运行场景拓扑与图面断言，通过后才写 revision；失败作为 `topology_assertion_failed / drafting_quality_assertion_failed` 反馈给同一 planner，继续消耗有界 replan。可重试的 provider 连接故障用 `--provider-retries` 做少量自动重试，不计入模型 replan；非可重试错误仍 fail/blocked。
**验证**：两个新回归先 RED 后 GREEN；最终当前语义真实矩阵 **18/18、三轮、accepted=true**，复杂图面 **98/97/97** 且零质量问题。完整后端 2156、前端 185、浏览器 88+1、shared 9/9、secrets、ruff、build、diff-check 通过；17/18 与 blocked 历史报告均保留。
**适用场景**：真实模型验收矩阵、长时间 LLM benchmark、结果断言型验收。不能用“事务已合法”代替最终场景验收，也不能让一次瞬时网络抖动吞掉剩余轮次。

## 2026-11-16 · 工艺取压/测温支路不要默认画成带信号线的变送器（P055-PID-Agent）

**场景**：用户复核 Kimi 复杂图时指出，PT/TE 支路不应出现右侧带信号线的 transmitter 图例；图里的 `V101/V102` 是模型选择的 `separator_vessel`（立式分离/缓冲容器），不是阀门。此前 `instrument_tap` 允许模型显式传入 `temperature_transmitter` 或气路压力变送器，导致工艺支路被画成变送器。
**结论做法**：`instrument_tap` 的输出语义固定为本地指示仪（PI/TI/FI），只有 `process` 连接；显式传入 pressure/temperature/flow transmitter 时按测量类型归一化为对应 indicator。transmitter 定义仍可为既有图纸兼容或显式源拓扑附件保留，但不能作为 `instrument_tap` 输出，不能靠提示词约束模型自觉避让。
**验证**：压力、温度、流量三组显式 transmitter 回归先 RED 后 GREEN；关联 53 项通过。同一 Kimi 成功计划重放后，四个仪表均为本地圆圈，右侧信号线消失，拓扑通过、图面 97.5、质量问题为 0；修正图见 `reports/kimi-k28-complex-local-instruments/`。
**适用场景**：PT/TE/FT 引压或测温支路、Agent 自动出图、仪表图例选择与目录兼容边界。不要把“本地指示”和“带信号线变送器”混为同一输出。

## 2026-11-16 · 真实模型矩阵的 fixture 与布局修复都要用真实计划验收（P055-PID-Agent）

**场景**：本地复杂矩阵 helper 私自创建 OPC peer，使 mock 全过而真实模型只有一张空图，首轮 Kimi 复杂整图三轮全部失败；提示还未完整列出断言要求的固定 ID。另一次整图自动重排虽能分离简单重叠，却把仪表支管排出画布。
**结论做法**：矩阵必须在规划前提供真实 peer、相反方向 OPC、唯一 connection_id 和完整固定 ID，不能靠测试 helper 补隐式上下文。布局只复用既有局部 DraftingEngine，并保留模型重规划；不能用整图重排或放宽校验换取通过。
**验证**：两个新回归先 RED 后 GREEN；复杂单场景先经 1 次重规划通过，最终真实矩阵 18/18、三轮、accepted=true，复杂图面 97.5/97/97.5 且零质量问题。完整后端 2151、前端 185、浏览器 88+1、shared 9/9 通过；局部 replace 的两轮 94 分标注重叠警告仍如实保留。
**适用场景**：模型 benchmark、跨图 OPC、自动布局及修复验收。报告 `reports/model-matrix-kimi-k28-preview.json`，首轮失败证据单独保留，不覆盖历史结论。

## 2026-11-15 · 图例归一化不能抹掉阀门与设备的相对尺寸（P055-PID-Agent）

**场景**：从 DWG 提取部件时，如果每个块都按最长边 120 单位归一化，阀门会被放大到与吸附床、过滤器同宽。即使拓扑、端口和文字都正确，图面仍不像工程 P&ID。
**结论做法**：先对照源图实际比例，再分别规定主要设备与阀体的默认尺寸；当前主要设备最长边 120，阀体最长边 60。归一化必须同时作用于矢量形状、宽高和端口，不能只缩外框；圆弧余量按真实几何记录，不能用旧尺寸除以二凑数。
**适用场景**：单位图例提取、阀体/仪表与主设备混排、目录版本升级。以紧凑尺寸回归和实际布局回归双重验证，再让真实自然语言出图确认，不能只修改预览缩放。

## 2026-11-16 · Kimi 受管登录可以复用，但矩阵必须证明真实调用路径（P055-PID-Agent）

**场景**：环境里没有 `KIMI_API_KEY`，但本机已有 Kimi 受管登录。直接把 `--model kimi-for-coding` 传给 CLI 会报未配置别名；只读取 `/models` 也不能证明可以生成。另一个易错点是只替换最小探针，真正的矩阵场景仍走旧 HTTP planner。
**结论做法**：K2.8 Preview 的外部模型 ID 是 `kimi-for-coding`，Kimi CLI 完整别名是 `kimi-code/kimi-for-coding`。复用 CLI 的受管凭据，明确登记 `provider_backend="kimi_cli"`，并把 planner factory 注入每个场景；最小 completion 与正式规划都不能绕回默认 HTTP 客户端。用 `KIMI_MODEL_THINKING_EFFORT=max` 控制思考强度，同时把 `thinking_level="max"` 写入报告。
**适用场景**：没有独立 API Key 但已有受管登录的模型验收。不要输出或复制受管密钥，也不要把 CLI 的进程退出码、模型列表或本地 mock 当成真实生成资格。官方配置依据：https://www.kimi.com/code/docs/en/kimi-code-cli/configuration/env-vars.html 与 https://www.kimi.com/code/docs/en/ 。

## 2026-11-15 · 原生 P&ID 修复要同时守住语义、端口方向与写入幂等（P055-PID-Agent）

**场景**：仅补全设备名和源拓扑后，真实预览仍出现原连接被误报未兑现、直线重复端点、长名称标注重叠和 PNG 中文方框。简单加 direct-L 还会违反端口外法线，不能把“拐点少”当成正确。
**结论做法**：布局/材料化共享 name+tag 文本派生；参考拓扑按精确 key、源 SHA 和真实端口展开，选择别名恢复规范名，重复实例使用唯一 GEN 位号。需求账本沿最终图记录实际路径，不能用 ID 前缀伪造兑现。DN 是绑定连接器的可见文字并进入最终覆盖检查。
**踩坑点**：① direct-L 必须同时通过障碍与 `_normal_mismatches`，连续无分支链先对齐，内部曲面接点保留必要折线；② 标注被任何对象挡住都应尝试侧/上候选，不只是被管线挡住；③ writer 对约 `1e-13` 端口残差要按 `1e-9` 判定，避免重复点；④ Cairo 的字体回退要按宿主首选真实中文字体，不能只看字体列表。
**验证**：同一原句真实 TypeSafe 生成 `doc_480af737d22f` r1，33 图元、9 需求 fulfilled；SVG/PNG 目检无重叠，后端 2142、前端 185、浏览器 88+1、shared 9/9、图例质量门 9/9（144 个可见图例）通过。未知介质、管线号、其他管径与边界仍明确保留 warning，不冒充正式工程批准。

## 2026-11-15 · 图面 100 分不能替代 P&ID 的名称、拓扑与管线组织验收（P055-PID-Agent）

**场景**：真实模型能选出源图图例并生成无文字重叠的图纸，但设备 `label` 全空，只剩位号；四条连接均两次转向。进一步对照原 DWG 发现氧捕集床到粒子过滤器之间漏掉滞留盘管，形成错误直连，设备间阀门、PT、DN50 也缺失。技术测试的 gate=100 不能证明原图工程关系正确。
**结论做法**：完整设备名和位号必须同时可见或能直接追溯，不能为了少重叠而删掉。主流向要简洁，直角转折仅在必要接管、分支、避障或跨页时使用；应优先调整宏观设备位置/公共走廊，而不是逐条制造 Z 形连接。验收必须分别检查原图拓扑、可见信息、管线属性与路径形态，不能用单一图面分数代替。
**依据**：ISO 10628-1 §4.4.2 要求设备功能/类型、标识和管道信息；§5.3.3-5.3.4 规定主方向及连接/非连接交叉。PIP PIC001 §4.2.3.6 明确要求 `Minimize dog legged lines`，其附录示例也保留设备/管线标注。多份真实图例与原 DWG 都表明，直角转折可以存在，但重复无必要折行不是工程风格。

## 2026-11-15 · 自然语言选端口要用真实几何，预览代理也要隔离（P055-PID-Agent）

**场景**：真实 TypeSafe 能从 DWG 提取的专用名称正确选择 5 个图例，但仅写“把 A 接到 B”会因多个 bidirectional 端口拒绝；补写“右侧接左侧”仍可能被拒绝，因为弧形罐两侧接点按最近边计算属于 `interior`，不是 `left/right`。另一个独立环境问题是预览代理默认指向旧的 8000，而不是本次隔离后端。
**结论做法**：把端口歧义当成有效校验而非模型失败，先检查 revision 未增长，再按 `port_side` 和候选 ID 精确修改自然语言。曲线边缘接点优先用真实 `connection_*`，不要默认方位词总能覆盖。最终预览通过、本地测试审批后生成 r1；图面 100 分与工程属性警告分开报告。启动 UI 前同时验证后端和代理返回同一空图库，不能只查进程端口。
**适用场景**：自然语言连接、曲面设备端口、多个兼容端口和隔离验收环境。真实模型判读成功不等于无需端口选择，图面通过也不等于管线属性与边界已经完整。

## 2026-11-14 · SVG 圆弧圆心公式的 Y 项符号要同时覆盖采样与包围盒（P055-PID-Agent）

**场景**：从 DWG 的 Y 向上坐标转到 SVG 的 Y 向下坐标时，风机大圆弧先出现越界、再出现弧向错误。共享 `symbol_paths.arc_center_parameters` 与 `arc_extent_corners` 的 `centre_y` 都把 `cos(rotation) * coefficient * ry * x1 / rx` 的符号写成了加号；既有半圆用例因系数为零没有暴露它。
**结论做法**：按 SVG F.6.5 将两处该项改为减号；回归用四种 large/sweep 组合检查圆心到两端点等距，再用真实风机源弧核对圆心、半径和主弧方向。曲线目录按完整曲线包络等比归一化，并保留明确的 0.001 局部单位余量，不靠裁剪或放大容差藏住越界。
**适用场景**：新增 SVG `A` 弧段、DXF 路径采样、几何冻结和导出 readback。仅检查 XML 合法或实体数不为零，不能证明弧形画对。

## 2026-11-14 · DWG 图例要按源装配提取，专用名称不能抢占通用选型（P055-PID-Agent）

**场景**：整图既有命名块，也有未封块设备和阀门；按标签距离抓图形会混入长管线、仪表、箭头或半个阀体。目录扩大后，通用“塔/仪表”还会误中专用图例，破坏原有缺失回执与端口选择。
**结论做法**：块从原始局部定义提取，非块部件按闭合轮廓和明确实体句柄选择；闭合 polygon 必须补算末点到首点的隐式边。完整装配保留阀体、阀杆/执行器与填充，碎片不单独入册；文字、位号和外部管线由文档独立管理。每项记录源 SHA、geometry handles 和逐端口证据，未证明方向保持双向。专用目录以 `match_terms` 显式选择，不隐藏图例，也不新增隐式别名。
**适用场景**：单位 DWG/DXF 图例迁移、参考图部件复用和目录扩容。最终气路目录含 46 类命名设备、9 类原始块和 3 类完整装配；相关 207 项回归、完整后端 2125 项及真实浏览器 88+1 通过，证据见 HANDOFF 与图例文档。

## 2026-11-14 · 模型验收必须把最小 completion 与 corpus 绑定（P055-PID-Agent）

**场景**：`/models` 返回模型存在，不代表当前账号能调用它生成。另一个易漏点是测试里 monkeypatch `plan` 通过场景，就把“模型可替换”当成已证明；实际上报告没有记录每个候选模型是否完成过最小生成。

**结论做法**：矩阵开始先复用既有 `test_provider` 做最小 completion，再将结果写入 typed `minimum_completion`；preflight 失败则不运行场景。每个候选重复同一 corpus，拓扑、图面与修复结论逐项验收。本地 mock/替身只证明接口和可替换性，外部真实模型的正式资格必须在目标 provider 上单独验证，不能用测试替身冒充真实能力。

**适用场景**：模型连接测试、模型升级/替换、候选矩阵及生成能力门禁。真实最小 completion、模型列表、规划 monkeypatch、最终场景通过是四类不同证据，缺一不可混用。

## 2026-11-14 · 派生索引的 freshness 必须包含目录上下文（P055-PID-Agent）

**场景**：图纸 revision 和 `document_content_hash` 不变，只表示图元 JSON 没变；图例定义、端口和目录规则仍可能变化。项目索引原先只核对文档 hash 与 builder，换目录后旧图仍会被标为 `verified_fresh`。

**结论做法**：在 `EngineeringGraph` 与 `ProjectIndexEntry` 中加入 `symbol_registry_fingerprint`，并复用现有 `graph_json` 持久化，不新增数据库列。cheap listing 同时比较 revision 与已存目录指纹，verified 再核对文档 hash/builder；目录变化返回 `symbol_registry_changed`，显式 rebuild 重写派生缓存。缺指纹旧行同样拒绝冒充 verified_fresh，工程文档 revision 不变。

**适用场景**：任何依赖外部 catalog、规则包、单位图例或字体资源的派生缓存。文档 hash 只能证明文档没变，不能证明生成结果所依赖的环境没变；旧数据缺证据时必须降级为 stale，而不是默认兼容成功。

## 2026-11-14 · 图例迁移要显式声明，不能把旧 key 静默别名到新语义（P055-PID-Agent）

**场景**：目录升级后旧图纸仍引用已移除的 key。让 `registry.get(old)` 悄悄返回相似图例，会同时篡改历史图面与端口语义；本项目已有 `pressure_transmitter` 必须保持缺失的回归，因此不能通过内置猜测映射来“修复兼容”。

**结论做法**：新图例在 `metadata.migrations` 中声明旧 key 与 `port_mapping`，加载时拒绝重复/仍活跃来源和不存在目标端口。`migration_for` 只返回只读迁移证据，`get/exists` 不把它当别名。实际升级复用既有 `replace_symbol`，用真实历史文档验证端口重映射、连接 ID、属性和 undo/redo；后加载覆盖层不隐式继承旧迁移声明。

**适用场景**：单位图例升级、端口改名、历史项目迁移。只有明确声明的兼容关系才可执行；缺失、隐藏、可迁移是三种不同事实，不能混为一谈。

## 2026-11-14 · 报表关联工程对象要按图元映射身份，不能从 tag 反推（P055-PID-Agent）

**场景**：设备表、管线表和仪表索引已经由文档确定性生成，项目图也有稳定 `engineering_id`，但报表行只有 element ID 和 tag。重复 tag 或改名后，消费者无法可靠地把报表行与项目对象、trace 和跨文档查询关联起来。

**结论做法**：报表生成时构建同一 `EngineeringGraph`，预先按 `object.element_ids` 建立图元到对象映射，再给设备/管线/仪表行补充 `engineering_id` 和 `identity_basis`；JSON 与 CSV 使用同一字段，CSV 原列不动、身份列追加。管线 element ID 是单段图元，工程 ID 可属于多段聚合管线。覆盖重复 tag、隐藏图元、declared ID 改名稳定性、visible/all scope 和 UI 按工程 ID 筛选，不写文档或数据库。

**适用场景**：已有报表/列表需要与语义图或项目查询关联时。不要新建第二套设备表身份，也不要用位号作为 join key；声明的外部 ID 与最终代理 `engineering_id` 也应区分，后者由工程图统一生成。

## 2026-11-14 · 冻结核心语料时，不能靠修改 benchmark AST 绕过新校验（P055-PID-Agent）

**场景**：给语义编译增加断引用拒绝后，F3 故意构造非法图的 fixture 不能编译。为让它通过而在 `repair_benchmark._apply_semantic` 加低层 fallback/normalization，即使行为接近，也因该函数 AST 参与 M5 核心语料身份计算而使 `core_corpus_digest` 漂移；继续堆 normalization 只会得到另一个新 digest。

**结论做法**：先跑冻结 identity 失败用例，再只恢复该函数原实现，不接受新 digest、不改冻结证据。`SafeDelete(detach)` 的生产语义保持既有契约，canonical read-only validation 仍报告 dangling；若以后要禁止，需独立 Design Gate 与显式 corpus 版本迁移。恢复后定向 110 项及完整后端通过，冻结 corpus 文件 SHA-256 保持 `5a2450d9…93742`。

**适用场景**：核心 benchmark 的源代码本身参与身份、负例基线需要非法输入、收紧写路径规则时。不能用绕过校验的 fixture 改写历史身份，也不能把 corpus 兼容工作误当成放宽生产校验的理由。

## 2026-11-14 · OPC 不能只验 target 字段，多个候选要用显式连接身份消歧（P055-PID-Agent）

**场景**：`target_document_id` 非空不代表目标文档存在或有反向 OPC；同向对端也不能连接。多个互相声明的同向候选若标签为空，仅靠 service 无法区分，伪造标签会掩盖真正的连接身份。

**结论做法**：语义编译复用 `project_index`，以本次候选文档和实时 target 文档计算，不用陈旧缓存；分别返回 target 缺失、目标不存在、未解析和歧义的 stable code，并携带真实 element/object IDs，失败不写 revision。合法两端使用相反方向和相互 target；多候选时仅接受双方相同且唯一的 `properties.connection_id` 消歧，service 仍只作交叉检查。符号 catalog 和修复建议同步说明这一输入契约。

**适用场景**：跨页管线、多个同向 OPC、空标签或重命名后的连接解析，以及把项目级校验接入写前编译。必须同时有非法拒绝与合法双向配对回归，不能只验证空 target。

## 2026-11-14 · 写路径拦截重复位号时，负例基线不能靠放宽校验续命（P055-PID-Agent）

**场景**：语义编译接入 canonical `TAG_DUPLICATE` 后，8 个 M4/tag resolver 测试失败。它们不是生产回归，而是故意需要重复位号图纸来验证 canonical 能找到问题；直接让编译通过会重新制造错误，删掉负例又会失去语义漂移保护。

**结论做法**：正常 fixture 继续走语义编译；只有 intentional duplicate-tag negative oracle 使用低层 compiler + 同一 annotation polish + governed apply，保持图纸内容和 frozen conclusions，不 hand-edit 持久化状态，也不放宽生产 `TAG_DUPLICATE` 拒绝。回归同时断言 compile/MCP 的 stable code、全部重复 element IDs 和 revision 不变，完整后端 2089 通过。

**适用场景**：给校验器本身构造非法输入、保护历史语义基线、区分“生产必须拒绝”和“测试必须能验证拒绝”。不能把 validator 的负例需求误当成生产写路径需求。

## 2026-11-14 · 对话框不能用延迟 focus 抢走正在填写的字段（P055-PID-Agent）

**场景**：放置对话框挂载 50ms 后强制 `labelInputRef.focus()/select()`。快速连续填写时，Playwright trace 显示 locator 已解析到压力/材质字段，但定时器在中途把焦点抢回位号，导致位号变成 PN16/FC/304，目标属性为空。单次重跑或加 console.log 会改变时序而“假修复”。

**结论做法**：去掉延迟定时器，改为输入框挂载时 `autoFocus`，并在 `onFocus` 时 select。这样焦点只由挂载和用户操作决定，不会在其他字段输入中 asynchronously 抢焦点。原断言不变，连续 32 次原用例和完整浏览器 84+1、shared 9/9 均通过；诊断 hook 与临时日志全部移除。

**适用场景**：任何带自动聚焦的对话框、快速自动填充、偶发“一个字段的值跑到另一个字段”的问题。先查 trace 中焦点变化，不要改 React state 或 FormData 来掩盖。

## 2026-11-14 · 主工艺 OPC 要验有向路径，utility-only 不能误报（P055-PID-Agent）

**场景**：IN 和 OUT 各自有一条管，不代表主工艺连通；两条互不相连的工艺链也可能 schema 合法。反向检查又会把完整的 cooling-air OPC 链误报为主工艺断裂。

**结论做法**：在最终 Document 上按 flow direction 遍历 process-compatible、非仪表连接，要求每个 OPC IN 到达某个 OUT、每个 OUT 能从某个 IN 到达；直接缺边为 `system_boundary_invalid`，路径不通为 `system_boundary_incomplete`。utility-only OPC 排除在主工艺规则之外，断链或删除关键边不能提交。MCP compile 同样返回路径证据，避免只验证对象存在。

**适用场景**：主工艺进出口、跨页连接、独立公用工程链及多系统并存。不能用边界度数、视觉左右位置或 cooling_air 文案代替有向拓扑验收。

## 2026-11-14 · 连接度要验收最终真实端点，不能数装配里的全部管线（P055-PID-Agent）

**场景**：`instrument_tap` 的合法装配有四条相关管线，但 junction 的度数为 3，因为根阀到仪表的后段不接触 junction。若按全部装配管线数或对象存在就验收，后续 operation 删除 `junction → root_valve` 支管仍可能 schema/transaction 合法，却把度数降为 2。

**结论做法**：复用同一 `RequirementLedgerEntry`，在语义编译的最终内存 Document 上只统计 `element_id == junction_id && port_id == "node"` 的真实端点。`connection_degree` 回执携带期望/实际度数和实际连接 IDs；不足时 `connection_degree_mismatch`、assessment invalid、事务不返回可写 transaction，并确认 revision 不变。MCP compile 同样验证响应，避免只在内部 helper 有证据。

**适用场景**：仪表取压、分支/汇合及任何“高层操作合法，但后续操作破坏其工程前置条件”的事务。对象存在、schema 合法和特定连接度满足是三件不同的事，不能用 generic drafting 检查替代用户要求验收。

## 2026-11-14 · utility 要按真实端口、介质和 OPC 方向成链验收（P055-PID-Agent）

**场景**：冷凝器的工艺入口/出口与 `utility_in` / `utility_out` 是不同工程边界。仅有 cooling-air 字段或一条公用工程连接，不能证明介质类型正确，也不能证明 `OPC IN → utility_in → 设备 → utility_out → OPC OUT` 已闭合；但不能反过来要求所有含 utility 端口的设备都必须接管。

**结论做法**：读取符号注册表，只在设备同时具有 in/out utility 端口且 spec 至少使用其中一个时生成 `kind="utility"` 要求。逐边核验端口角色、真实 off-page 图例方向和非空非 process/instrument 介质；完整时 `utility_connected`，缺侧、错边界、缺介质、错介质分别返回稳定非完成码和真实对象证据。回归覆盖完整、缺回流、IN/OUT 边界混用、空介质、process 介质及真实第二句编辑；不把该切片扩大成连接度或主工艺边界已完成。

**适用场景**：冷凝器、换热器和其他双介质设备的 utility 验收。边界方向由图例和端口角色决定，不能从 cooling_air 文案或视觉左右位置猜。

## 2026-11-14 · required_loop 必须验闭合边，不能只保留声明（P055-PID-Agent）

**场景**：既有 `loop_cover_gas` 声明了 `el_ar_tank → el_purifier → el_recycle` 的 required loop，spec/adapter/layout 都完整保留它，但连接只有前向链，缺少 `el_recycle → el_ar_tank`。只验证 schema 和 loop 字段存在会把未闭环图纸误认为满足要求。

**结论做法**：需求账本按声明顺序检查相邻边，并额外检查最后一个节点回到第一个节点的闭合边；缺失时输出 `undelivered / loop_not_closed` 和具体 `missing_edges`，闭环时输出 `fulfilled / loop_closed` 及真实 connection IDs。用原断环 fixture 先证明没有 loop 回执，再只补一条回流边验证通过；另用真实 `TypesafeSpecEditor` 第二句编辑证明 spec 保留后回执仍有效。C1 其余 utility、连接度和系统边界对账不因此自动完成。

**适用场景**：回流、循环、覆盖气等显式 required-loop 语义，以及“声明被保留”与“要求被兑现”需要分开验收的场景。不要把拓扑中有环或节点都存在当成指定有序回路已闭合。

## 2026-11-14 · 直线插阀要以真实端口居中，并封住二次路由改写（P055-PID-Agent）

**场景**：在 P-101A 出口管段插入闸阀时，图例外框高 50、端口却在局部 y=30，按外框中心放阀会让两段管线各偏 5 像素；共享 connector normalization 又会把这两段斜线改成多余绕行，掩盖插入器的几何错误。

**结论做法**：先按候选旋转计算真实 in/out 端口，再平移图例使端口中点与原管段中点重合；同时用点积检查端口进出方向、叉积排除斜线。编译后的两段直线只对由 `InlineSymbolOperation` 推导出的新 connector ID 保留，不能用调用方 metadata 开通绕过路由的通道。成功回归逐项证明未涉及对象不变，锁定、斜线和过短管段均拒绝且零写入；真实 stdio 另验证精确审批、r2、session 完成与审计链。

**适用场景**：任何 inline 设备插入、端口不在图例几何中心的符号，以及“局部编译结果又被通用 normalizer 改写”的多层事务。不要修改测试去迎合错误的绕行，也不要按外框猜端口。

## 2026-11-14 · permission=ask 的工具不能用事后记录代替原子审批（P055-PID-Agent）

**场景**：MCP `repair_finding` 注册为 `permission="ask"`，实际却绕过 Harness 直接 `service.apply_transaction`，没有 session/approval 也能修复并产生 r4。仅补参数或在写入后补完成记录不能解决原子性与重放问题。

**结论做法**：给 orchestrator 增加可选 `RepairWrite` 注入点，REST/CLI/内部默认行为不变；MCP apply 先按 finding intent 做 `harness.authorize`，最终那一笔写入通过 `harness.apply_authorized` 原子提交并消费审批。preview 不传审批且零写入；没有开始写入的失败/异常要关闭 tool-call，重放必须拒绝。保留 M5 的 post-validation 和 undo/redo 证明，同时分别断言修复提交 r2 与证明后 r4。

**适用场景**：受治理的非标准写流程接入、避免“metadata 说 ask、实现却直接写”、需要保留既有 oracle/证明链的权限整改。

## 2026-11-14 · MCP 写工具的 session 与真实事务结果必须进入 typed schema（P055-PID-Agent）

**场景**：`apply_deterministic_drafting` 已支持可选 session 和真实写入，但 registry 输入只有 document/request，输出仅声明任意 object。调用方无法从 schema 知道如何关联会话，也无法可靠消费 applied/preview/result。

**结论做法**：为 apply 单独扩展现有输入类型，加入可选 session_id；新增 `DraftingApplyResult(applied, preview, result: TransactionResult | None)`，MCP 仍走原 Harness/service，返回前用该模型规范化，空结果保持省略。回归必须真实制造文字重叠、应用修复并读取 r2，而不是只比较 schema 文本；stdio 另验证工具发现、session 绑定、真实应用和审计链。同型契约也用于 `apply_auto_layout`，并以真实节点去重叠、r2 和结果模型解析验证。

**适用场景**：写工具的跨表面契约、已有可选参数补登记、把泛型 object 响应收敛为可消费的真实结果模型。

## 2026-11-14 · 相向仪表引线要留宏观走廊，不能删端口 stub 换少折点（P055-PID-Agent）

**场景**：S4 的液位计位于缓冲罐上方，罐 `tap_level` 向右、液位计 `lower` 向左。现有摆放需要四折线；单纯删中间点会让中段穿过仪表或从错误一侧进入端口，不能用 warning 阈值掩盖。

**结论做法**：对已经由 governed resolver 解析的相向水平 attachment 端口，在材料化阶段仅移动仪表，使其目标端口位于宿主外侧两个 `ROUTE_STUB_LENGTH` 的位置，给原路由器留下两折线路径。端口选择与拓扑不变；若移动后任何节点重叠则整体放弃。回归同时走真实材料化/提交/质量检查及障碍负例；S4 达 99.75、无图面 issue，顶部取压的 S3 保持 100。

**适用场景**：仪表取压、侧向引线和任何“少折点”与“正确进出口”冲突的布局问题。先调整宏观位置，不能在写图阶段绕过校验。

## 2026-11-14 · 回流环的后继 rank 必须扣除整个环的跨度（P055-PID-Agent）

**场景**：S6 的 T-101/E-101 是两节点回流环，后继 V-102 却被分到与环内 T-101 相同的 rank、另一个 lane；真实尺寸触发 reflow 后，V-102 落到塔下，侧线采出管出现四折点绕行。只修路由候选无法消除宏观排名冲突。

**结论做法**：在 condensation DAG 上计算 rank 时，后继增量不是固定 1，而是前驱强连通分量的节点数；环内仍按确定顺序占连续 rank，后继从整个环之后开始。用 S6 的真实四节点拓扑先红后绿，随后完整三步出图验证端口/四连接不变、无图面 issue、分数 99.75。布局规则版本升为 `deterministic-layout-rules/4`，双新进程比较 digest、结果和最终元素完全一致。

**适用场景**：带回路的有向图分层、SCC 压缩后的布局、宏观位置缺陷被路由 warning 间接暴露的场景。不要把 warning 阈值调大来掩盖排名冲突。

## 2026-11-14 · 外部 Agent 重连后必须读当前语义源，而不是猜 revision/digest（P055-PID-Agent）

**场景**：MCP 已有自然语言出图/改图，但只有上一次提交响应携带 `edit_text_plan` 需要的 `expected_revision` 与 `base_spec_digest`；换进程或丢失旧响应后，Agent 无法可靠准备第二句修改。

**结论做法**：将 REST `nl-source` 的响应提取到共享 typed model，MCP 新增只读 `get_nl_source` 并调用同一 handler；同步登记 registry 与 surface contract。空源明确 `available=false`，历史记录不得替代当前源。回归覆盖真实出图、新建 MCP server、读取坐标、准备下一编辑，以及读取前后文档/历史/审计不变；真实 stdio 双进程流程同样验证。

**适用场景**：跨进程恢复编辑、带源版本 guard 的 API、多表面只读能力补齐，以及避免模型用猜测值发起改图。

## 2026-11-14 · 端口朝向不能用回流折线的端点总位移代替实际路由（P055-PID-Agent）

**场景**：冻结 S6 的 T-101 塔顶出口向上、E-101 左侧入口从左侧进入，流向和首末段都正确；旧 `PORT_FACING_MISMATCH` 却因两端水平位移向左，误要求冷凝器使用右端口，导致质量分数降至 91.25。

**结论做法**：端口 direction 与 connector flow_direction 继续按工程语义验收；`PORT_EXIT_MISMATCH` 检查实际首末段；`PORT_FACING_MISMATCH` 仅用于水平直线的相向端口，不再把有真实折线的回流路径按端点总位移误判。用真实几何写先红后绿回归，同时保留同向水平端口的错误负例；冻结 S6 三步提交后四条连接完整、质量 99.25、门禁通过。不要靠删除质量规则或调低阈值解决。

**适用场景**：回流/循环拓扑、混合横竖端口、任何用粗粒度几何启发式判断具体端口路由的质量规则。

## 2026-11-14 · 待审批质量检查必须读同一事务的 after，而不是旧文档（P055-PID-Agent）

**场景**：NL 质量回执原本只在提交后计算，待审批时为空；若直接调用现有 `_quality_receipt`，又会误读尚未提交的当前文档，把旧图或空图当作待审批结果。

**结论做法**：将既有 semantic-diff preview 提取为 `preview_transaction_evidence`，同一内存事务同时返回 diff 与 after Document；非 dry 的 pending 响应对该 after 运行 `DraftingEngine.report_document`，质量回执带目标 revision、分数、gate 和 blocker codes。dry-run 既有空质量行为不变，提交后仍读真实 revision。前端只把结果称为自动图面检查证据，并明确不等于正式批准；真实 shared 流程验证 pending 展示与后续 undo/redo。

**适用场景**：审批前校验、任何 shadow/after 状态评估、预览与提交证据一致性，以及禁止“旧 revision 冒充新结果”的界面。

## 2026-11-14 · 画布启动竞态、预览连接与表单旧状态要用 trace 分开定位（P055-PID-Agent）

**场景**：完整浏览器套件偶发切图被启动读取覆盖、属性位号变成压力/材料值；新增影响范围在图例未加载时又丢端点。单用例通过不能排除竞态，不能只靠重跑收尾。

**结论做法**：① `loadWorkspace` 的过期响应只更新 documents/symbols/project settings，不覆盖用户已选 document；② before/after 影响分析逐个版本遍历连接，不能用 after Map 覆盖导致既有端点消失；③ 放置表单为控件设置 `name`，确认/跳过通过 `FormData` 读当前 DOM，避免提交依赖旧 React state，空新字段仍省略、初始字段可清空。调试日志移除后，属性用例重复 8 次、完整浏览器 84+1、shared 9/9 均通过。

**适用场景**：启动/切图竞态、预览 before/after 合并、表单异步输入与任何“单用例绿但全量偶发红”的问题。

## 2026-11-13 · MCP 文件导出要绑定真实字节与源 revision（P055-PID-Agent）

**场景**：外部 Agent 能出图但 MCP 没有 PDF/DXF 导出；若简单返回“成功”或另写文件路径，既无法验证交付物，也扩大文件系统副作用。并发改图时，导出后重读 revision 还可能把旧字节贴成新版本。

**结论做法**：复用 REST 的 PDF/DXF handler，响应增加 `X-PID-Agent-Revision`，MCP 从生成该字节的同一响应读取 revision；返回 `content_base64`、SHA-256、字节数、文件名和 page/entity/layer 等元数据，不接收输出路径。真实 MCP 会话同时验证 PDF 解码、DXF 与 REST 字节一致、错误码和零工程写入，另用 stdio 新进程验证 PDF readback。项目 ZIP 沿用同一信封，但必须显式提供完整成员 pins 和带时区的 evaluation 时间，并在返回前调用独立 `verify_project_package`；stale pin 或构建中漂移必须拒绝。

**适用场景**：所有二进制导出、跨表面交付、文件身份与 revision 绑定，以及避免工具任意写路径的设计。

## 2026-11-13 · MCP 新工具要同时登记 registry、surface contract 并走真实 stdio（P055-PID-Agent）

**场景**：高层 NL 出图/改图已在 REST 完整实现，但 registry 只有 `surfaces=["rest"]`，MCP 没有同名工具。仅补一个同名函数容易复制规划逻辑，或遗漏 `surface_contract.py` 的声明测试。

**结论做法**：请求/响应模型抽到单一模块，registry 使用包含 `document_id + request` 的真实 schema；MCP 调用同一个路由处理函数，只转换 HTTP 传输细节，session 明确写入 `surface=mcp`。除直接函数回归外，用新进程 stdio + 本机 System One mock 验收 dry-run 零写、人工测试审批、r1 出图、r2 改图与审计链；不要把 `.fn()` 通过等同于协议可用。

**适用场景**：REST/MCP/CLI 多表面能力补齐、审批型工具接入和传输层错误转换。

## 2026-11-13 · NL 待审批视觉预览要复用 ghost，并先补齐真实事务操作（P055-PID-Agent）

**场景**：NL 回执已有 semantic diff，但画布只显示旧图；既有 Agent ghost 模拟器又不认识 NL 实际使用的 `clear_document`、系统删除/重建，不能直接接线假装支持。

**结论做法**：在纯内存模拟器里实现 clear 和系统集合变更，让新增对象的 system 引用按操作顺序解析；保留原始元素和 after 状态以生成 added/deleted/updated。App 只把当前文档匹配的待审批 exact transaction 投到画布，确认/拒绝/切图后撤下。浏览器验收同时断言 ghost 可见且真实文档尚未进入 r1。

**适用场景**：审批前视觉预览、事务模拟、整份替换 writer 的展示，以及新增操作类型进入既有画布机制时的兼容性工作。

## 2026-11-13 · 审批摘要复用既有 diff 引擎，不能再造一套操作翻译（P055-PID-Agent）

**场景**：NL 审批已有位号、digest、需求账本，却看不到实际新增/删除/修改；若直接翻译低层 operations，整份 redraw 会把未涉及对象伪装成新增，且 M7 位号在 `properties.tag` 而非旧 `label` 字段。

**结论做法**：准备阶段用既有 `preview_transaction_semantic_diff` 对真实 transaction 做零写入 diff；提交后用实际 revision history 生成 diff。显示名补读 `properties.tag`，前端只做动作/类型的人话翻译。该证据不进入 approval intent，也不另起模型判断。验收同时覆盖创建、第二句改图、提交后展示，明确未修改对象不被报成新增。

**适用场景**：审批、语义差异、整份替换 writer、审查台可视化，以及任何需要避免“操作日志冒充工程变更”的功能。

## 2026-11-13 · 跨端文字宽度不能只靠两套“差不多”的字符范围（P055-PID-Agent）

**场景**：后端用 Python `unicodedata.east_asian_width()`，前端曾用手写 CJK 正则；`⌚`、emoji 与新增 Unicode 区段会被前端低估，导致选择框、碰撞估算和实际 SVG 文字不一致。

**结论做法**：从当前 Python Unicode 15.0.0 提取 W/F 的 121 个闭区间，前端用二分查找逐码位判断；JS `Array.from()` 保证按码点而不是 UTF-16 半 surrogate 计数。除失败示例外，跑一次全 1,114,112 码位对拍，确认 0 差异。若几何模块同时被 Vite 与 Node 原生测试消费，不要为这一个导入修改全局 TS 配置：Vite 的 TS 规则与 Node ESM 后缀要求可能不同，内聚纯规则比绕过配置更干净。

**适用场景**：文字测量、SVG 选择框、跨语言规则复现，以及“样例通过但字符表不同”的验收。

## 2026-11-13 · 聚合质量错误要带对象定位，才能进入局部修复（P055-PID-Agent）

**场景**：`ANNOTATION_OUT_OF_BOUNDS` 已能发现文字裁切，但最初只报告总数，`element_ids=[]`；通用修复器既不知道该移动谁，也没有对应 handler，无法形成闭环。

**结论做法**：检测层用同一 `text_bounds` 规则返回实际越界文字 ID；planner 增加单对象处理器，按画布溢出量做网格对齐位移，另一段文字不动。文字范围大于画布时明确拒绝。回归必须走真实 canonical validation→request→planner→oracle→单次 apply→undo/redo，而不是只测一个移动函数。若只是新增 handler，不注册冻结 benchmark operator，也不把能力直接写成 coverage 提升。

**适用场景**：所有聚合质量指标转为可定位问题、issue-driven repair，以及新增规则后连接既有修复/审批链的任务。

## 2026-11-13 · 写入响应丢失不是“未提交”，必须按身份回读恢复（P055-PID-Agent）

**场景**：NL 审批后的 apply 已由后端提交 r1，但浏览器收不到响应；原前端只识别结构化 postcommit 错误，普通 `TypeError: Failed to fetch` 会直接清除 pending 并显示失败，容易诱导重复操作。

**结论做法**：对非 HTTP 响应错误回读文档和当前 semantic source，仅当文档 revision 恰好等于批准时的 `expected_revision + 1`，且 source revision 与 `spec_digest` 同时匹配时才恢复已提交状态。恢复结果沿用 prepare 的真实内容并明确注明“响应中断”；任何不匹配或回读失败都报告结果未知，不重放审批。浏览器回归用 `route.fetch()` 取得真实提交后用 `route.abort()` 丢弃响应，不能仅靠 mock 一个成功响应冒充该场景。

**适用场景**：所有非幂等写入、审批后 apply、网络超时与响应丢失；也适用于导出/删除等需要区分“未发生”和“结果未知”的交互。

## 2026-11-13 · 派生引线必须先于标注路由，回退规则必须与最终校验一致（P055-PID-Agent）

**场景**：A6 S3 的泵出口压力/温度仪表引线原本在材料化时才生成简单折线，标注布局看不到它们，导致竖线穿字；把引线提前后，又暴露路由回退允许中间段穿过泵体、最终画布却拒绝的同图两规则问题。

**结论做法**：resolved attachment 在几何阶段生成 `tap_<instrument_eid>` 并写入 `plan.routing`，标注与材料化都消费这唯一路径；写入器只做精确端口回绑，缺失路径必须拒绝。路由回退只允许首段离开 source、末段进入 target，不能为得到候选而放宽中间段碰撞规则。用真实 A6 提交和质量报告验收，不能只验证辅助函数。

**适用场景**：由语义关系派生连接器、标注避线、多阶段几何管线，以及任何“生成器宽松、最终校验严格”的体系。

## 2026-11-13 · 端口对齐必须保留源精度，并在移动后复查碰撞（P055-PID-Agent）

**场景**：A6 S1 的罐出口与泵吸入口同顶边但不同高，路由产生 12 单位微段；第一次对齐后，归一化端口舍入又与写入器精确锚点相差 0.00001，继续形成微段和出口方向错误。

**结论做法**：在材料化阶段按真实相向水平端口对齐，而不是路由事后补短折线；归一化比例保留源精度，最终图纸坐标仍按 quantum 量化。每次移动后重新做节点重叠检查，会撞其它设备时放弃对齐，不能用局部美化制造新碰撞。布局规则与符号几何身份分别升版。

**适用场景**：端口驱动布局、浮点归一化、精确端口回绑与任何会移动既有设备的修复算法。

## 2026-11-13 · 长文本重叠要统一测量/换行/落图，并验证真实渲染矩形（P055-PID-Agent）

**场景**：用户 SVG 中长中文标签互相覆盖、底部注释被裁切。第一版只修 polish 后，独立复核仍发现重复换行、引线累积、drafting/M7 未换行和垂直越界。

**结论做法**：
1. 用 Unicode 宽字符和多行高度做确定性测量；polish、drafting、M7 与材料化共享同一换行规则，并将换行宽度写入对象 metadata，避免移动后重算导致不幂等。
2. 引线按 `text_element_id` 复用/更新/删除；布局提供画布内候选，无法消除的越界必须成为质量错误，不能只罚分后仍交付。
3. 浏览器验收必须走真实 preview→apply，并用实际 `getBoundingClientRect()` 检查两两重叠与画布边界；只数 `tspan` 不能证明缺陷消失。
4. 普通 production build 不含 E2E 桥，跑浏览器套件前先 `npm run build:e2e`。后端夹具的字号/符号尺寸必须与浏览器输入一致，否则可能测到另一条碰撞路径。

**适用场景**：所有图面文字、导入文字边界、布局回归与“修改后再次整理”的幂等验收。

## 2026-10-12 · 并发测试两类系统性 flake：读时序泄漏与负方码集不全（P055-PID-Agent）

**场景**：DI-1-D3 的 CI 先后抓住两个 D3/D4 时代并发测试的间歇失败（本地复现率 20–23%）：review 的 confirm/reassign 竞争（assert 2==1 双落）与 m6 apply 的双 apply 竞争（负方错误码断言失败）。

**结论做法**：
1. **经 service 层的竞争测试天然带读时序**：service 在决策构建时读当前状态，胜负取决于「读」与「对方提交」的先后——合法顺序路径（confirmed→superseded 是契约已声明的边）会让两边都成功。要测 store 的 CAS，就把两侧决策**都预建在同一个 from_state 上**直接赛 store 写（参照 test_concurrent_confirm_and_reject_only_one_lands 的定型写法），service 层竞争只作补充证据。
2. **竞争负方的合法拒绝码要枚举全**：同一「恰好一方落地」下，负方可能拿到 m6_apply_not_authorized（未过授权）/ patch_already_applied（账本守卫）/ semantic_baseline_moved（创建身份复核）任一——断言码集前先按执行器检查顺序推演所有合法拒绝点，或用故障注入逐点验证。
3. **复现方法**：pytest 单测循环 30–40 次（`-p no:cacheprovider`），比 CI 上碰运气快得多；20% 的 flake 本地两轮就能抓到。

**适用场景**：一切并发/CAS/竞争测试的设计与评审；Gate 复核里的「并发覆盖」声明要追问「碰撞是否被确定性制造」。

## 2026-10-11 · M6-2B-D4 补测：对称路径的错误翻译要成对核对；N9/N13 冻结负例补齐（P055-PID-Agent）

**场景**：接续被中断的 M6-2B-D4 工作时按冻结清单补两条负例——N9（补偿撤销事务 CAS/提交失败）与 N13（同一 source 十条候选编译在前、顺序应用）。写 N9 的故障注入测试时发现真缺陷：`apply_authorized` 会把原子提交里的 `sqlite3.Error` 翻译成稳定拒绝码 `apply_commit_failed`（409），而对称的 `revert_authorized` 只有裸 `except Exception`——触发器故障沿 revert 路径以原始 `IntegrityError` 直达 HTTP 层变成 500，既无稳定码也不进 closeout 映射。

**结论做法**：
1. **成对路径的错误翻译必须成对核对**：apply/revert、stage/apply、confirm/reject 这类「同一纪律的两条腿」，给一条加故障注入测试时另一条必须同样有；审查 diff 时把 `except` 子句列表并排比对，比看业务逻辑更容易抓不对称。
2. **N9 的写法**：`BEFORE UPDATE ON m6_apply_records ... RAISE(FAIL)` 触发器让补偿事务在 CAS 步失败——断言原记录保持 `applied`、无补偿行、文档 revision 不动、恰好一条 `m6.apply.rejected` 审计，删触发器后同一 revert 可重试成功。
3. **N13 的写法**：十候选先全部 compile（绑定同一 baseline revision），再顺序 apply——证明 apply 的语义基线重算针对 target **当前态**（digest 比对在比较键上），而不是钉死编译时的 revision 号；十条全落、账本十行。
4. 修复即测试：`revert_commit_failed`/409 对称映射进 `m6_apply_runtime.py`，N9 测试先红后绿。

**适用场景**：一切带补偿/撤销的事务面；多阶段 governance flow 的故障注入设计；评审「主路径有翻译、次要路径裸奔」类不对称。

## 2026-10-09 · M6-2B-D2 D88 硬化：钉住身份不可重用、批量登记事务、store 的 import 环（P055-PID-Agent）

**场景**：Gate 复核 D2（PR #88）回 FINAL HARDENING FIX GO：①ingest 曾用 `_read_source` 重读文档并现场重建 source identity——等于静默重钉，钉住的 artifact 漂移时照样登记；②逐条 `file_candidate` 登记中途失败留半套治理记录；③target 双身份入口无约束。

**结论做法**：
1. **钉住身份只认调用方交付的 pin**：`ingest(artifact, …)` 接收 `pin_source` 产物，入口先 `verify_source`（存在性+revision+content hash），store 批量事务内再做最终复验（`BEGIN IMMEDIATE` 下重读 documents 行重算 hash，关住 verify→write 的 TOCTOU 窗口）；漂移=稳定码拒绝+零写。纯函数 `derive_candidates` 也校验 content hash，不给「绕过入口直接推导」留缝。
2. **批量原子登记的写法**：store 只增不改——按 `_insert_review_decision` 先例提取 `_insert_semantic_candidate(connection, …)`，新方法 `file_semantic_candidates(entries, …)` 一个事务内完成 验证+预校验（同 id 同内容幂等跳过/异内容冲突）+全量写入。故障注入用真 SQLite 触发器（`BEFORE INSERT … RAISE(FAIL)`）而非 mock，断言零新增行。
3. **store 不能模块级 import engineering_ir**：链 store→engineering_ir→flow_topology→diagram_quality→annotation_layout→service→store 成环。按同文件 `_new_audit_record_id` 的先例在方法内延迟 import 并注释原因，hash 口径仍单点。
4. **10k 规模暴露两处二次方**：tag→簇绑定 O(tags×clusters) 改网格索引（`_GRID_CELL` 分桶+精确距离终判）；包含合并从「合并即重启」定点循环改单遍 ascending-area union-find（容器面积≥被含者，链式包含一遍完成）。口径修正（Gate D2 复核第四节）：两处优化**已通过现有确定性与典型场景测试，但尚无独立朴素参考算法的全场景等价对拍**——列为 P1 测试证据补强，D5 真实图纸资格化前补齐复杂重叠/包含/等距场景的参考对拍。附带收益：批量登记使 2.6k 摄取从 1718ms→347ms。

**踩坑点**：`model_copy(update=…)` 不做校验，适合在测试里造「同 id 异内容」的篡改行；比较候选幂等性必须剥离 volatile 键（`candidate_comparison_payload`，单一来源在 m6_candidate_models）。

**适用场景**：后续 D3/D4 的治理面批量写；任何「pin-then-verify-then-write」的证据链；store 层加功能时的 import 方向自检。

## 2026-10-09 · M6-2B-D2：cad_handle 是块定义的、符号实例聚簇要接触+包含两相、content-hash 口径（P055-PID-Agent）

**场景**：实现 source→candidate 适配器（导入文档 → 区域聚簇 → 确定性候选），依赖 CAD 导入产物上的 `cad_block`/`cad_handle` 出处键做「同一符号实例」分组。

**结论做法**：
1. **`cad_handle` 属于块定义实体，不是 INSERT 实例**（`cad_dxf.py` `_insert` 展开时 handle 取自块定义内的实体记录）——同一块名的多个实例 handle 完全相同。实例级聚簇只能按「同块名 + 空间连通」恢复：先按块名分组，再扫描线 union-find（bbox 接触，容差 0.25 文档单位）。
2. **符号内部件可以互不相触**（电机圆浮在方框壳内）：纯接触连通会把一个实例劈成两个簇。补第二相「包含合并」——同块名组若整体落入另一组 bbox 则并入（定点循环，组序钉死保确定性）。该近似已声明（L 形轮廓的 bbox 包含≠包围），只并同块名，绝不跨块并。
3. **`document_content_hash` 明确排除 name/style/时间戳**——写「同 revision 内容漂移」测试时改 `name` 不算漂移，必须改元素级内容才触发 `source_content_drift`。
4. **`SourceArtifactRef.imported_at` 是 volatile provenance**：跨调用比较 artifact 身份要排除时间戳（与 replay 排除 `decided_at` 同一教训）；确定性重放 digest 用 `_VOLATILE_KEYS` 剥离后比。
5. **契约身份登记机制自检有效**：`PERSISTENT_IDENTITIES` 新增 `m6reg_` 后，任务书对拍测试立刻要求 `docs/m6-governed-semantic-ingestion.md` 引用 `m6reg_<64 hex>`，core 源码字面前缀禁令扩展到新身份的生产模块（`m6_region.py`/`m6_source_adapter.py`）——文档/契约/代码三方一致由测试强制。

**踩坑点**：union-find 写在 for 循环内的闭包会触发 ruff B023（loop variable binding）——`root()` 提成模块级 `_find_root(parent, id)`；第一版 walkthrough 因此暴露的「6 簇≠4 簇」正是包含合并缺失，而不是扫描线本身的 bug（零宽竖边被提前逐出活跃窗口是对的——它们和圆在 x 上确实不相交）。

**适用场景**：后续 D3/D4 对区域重定位/证据复核的任何开发；一切要从导入几何恢复「实例」语义的任务。

## 2026-10-05 · M13-D5/D86 收口：shared 人工批准链 + CI 性能噪声 + bsk 会话漂移（P055-PID-Agent）

**场景**：M13-D5 Gate 回 HOLD 三项 final acceptance blocker，闭合过程中踩三个值得记录的坑。

**结论做法**：
1. generic M10 approval HTTP 表面（`/agent/sessions/{id}/approvals`）绑默认 tool registry，`request_approval` 会 `registry.require(tool_name)`——project-change 工具（`apply_project_change_set`）不在默认 registry，必须给 change-set router 自建 `POST .../change-sets/{id}/approval-requests` 端点（绑 sealed ProjectChangeToolRegistry runtime）；human resolve 复用既有 `/agent/approvals/{id}/resolve`（resolve 是纯 store 操作，不查 registry）。shared apply 在治理迁移前先 `authorize`（零工程写）hash 校验 approval 的 session/tool/document/intent 四元绑定，跨 change set 借用 → 409 `tool_intent_mismatch`。
2. GitHub Actions 该 runner 上后端全量 pytest wall-clock 同工作量（仅 md 差异的相邻 commit）样本极差 89s/±40%+；ceiling ±10% 预算用单次样本在临界点附近不可分辨。如实呈现多样本、交 Gate 裁定是唯一干净路径；Gate 最终以「final exact-head 自有样本」裁定。
3. bsk 浏览器会话在长跑任务中多次被 daemon 回收（`(no active sessions)`）；`bsk fill` 对 ChatGPT ProseMirror 输入框报 "fill target changed"。解法：`bsk session start` 重建 + 新 agent tab navigate 回会话 URL；输入改用 evaluate + `document.execCommand('insertText', false, text)`（React/ProseMirror 能正确接收），注入后必读回尾部核对再点 aria-label「发送」按钮。

**踩坑点**：不要把两个 SHA 片段拼进回报（曾把 965b7d2 与 cd9feaf 拼错被 Gate 纠正）——head 一律 `git rev-parse HEAD` 原文拷贝。surface_contract 的 `test_every_mutating_route_is_declared` 会在新增 POST 路由时红，必须同步声明。

**适用场景**：后续 milestone 的共享模式治理面设计；一切用 CI wall-clock 做性能门禁的场景；一切经 bsk 驱动 ChatGPT 的回报任务。

## 2026-09-21 · 只记 fingerprint 不记 body，等于把旧身份变成只能“信”的数字（P055-PID-Agent）

- 场景：M5 coverage-promotion 要把 `BENCHMARK_SPEC_VERSION` 从 2 切到 3（4 个 reachable code 晋升为正式 case）。
  一算就发现：切完之后，所有已发布证据里写的 `spec_fingerprint = c8520c5e…` 在仓库里**再也算不出来**了
  —— v2 的 spec body 只存在于“当时的代码”里，而代码已经变了。远端反复要求的是“发布的东西必须可复算”，
  所以这不是一个可以接受的副作用。
- 结论做法：把旧 spec body **整段冻结**在代码里（`_SPEC_V2_OPERATORS` + `_archived_spec_payload()`），于是
  `spec_fingerprint("2")` 仍返回发布值，并加一条断言把它钅在发布常量上；未知版本**抛错**，不回落到工作 spec。
  归档表故意**不推导**（不用“今天目录减去新 operator”）：那样旧身份会随无关元数据改动而静默漂移。
- 关键经验：**“冻结”的对象是 body，不是数字。** 换成文档也一样：只写“当时是 c8520c5e…”等于把身份变成了信任。

## 2026-09-21 · “旧指纹 + 今天的目录”推出来的旧用例集是假的（P055-PID-Agent）

- 场景：写晋升前后的 case 投影时，先用 `generate_cases(..., spec=spec_fingerprint("2"))` 造“v2 的 72 条”。
  结果“pre”一列里就出现了刚晋升的 `f1_duplicate_label` ——**因为 `spec` 只控制 seed，operator 却是从今天的
  family 轮转里选的**。换言之：那次投影会向审阅者展示一套从未跑过的旧用例集。
- 结论做法：把“旧目录”也变成可读的（`archived_operator_catalogue(version)`），并让
  `generate_cases(..., catalogue=...)` / `operators_for_family(..., catalogue=...)` 接受它；
  `generate_cases(spec=<旧指纹>, catalogue=<旧目录>)` 就能重放旧 case 集。配守测试：
  `test_the_published_v2_case_set_is_still_derivable`（断言旧集里没有任何新 operator）。
- 关键经验：**“用旧参数重跑”必须把决定结果的所有输入都换掉**，只换其中一个（这里是 seed 的那个 spec）
  会得到一套看起来很对、实际不存在的历史。
- 附带教训：靠推导得出的目录字段会在第二个特例出现时变成谎言。`base_variant` 原为
  “有 document_builder 就是 three_valves”，第二个底座（three_valves + 支管）一出现就不对了；现在它是
  `MutationOperator` 上的显式字段，并且**发布在 spec 里**（审阅者读的就是它）。

## 2026-09-21 · 语料指纹一旦含解释器派生的值，“冻结”就变成“在这台机器上冻结”（P055-PID-Agent）

- 场景：coverage-extension 提交 push 之后，CI 的 Backend job 红了，而本地 `pytest` 811 passed。唯一失败是
  `test_extension_corpus_is_frozen`：CI（CPython 3.11.16）算出 `073252f38b4a…`，本地（CPython 3.12）算出
  `c198eb77c731…`。根因不在测试：`coverage_manifest()` 把 `generator_fingerprint` 一起放进被哈希的 payload，
  而 `generator_fingerprint()` 取的是 **CPython 字节码**（`build_base_drawing` 与每个 operator 的 `co_code`）
  ——同一份语料、同一个 SHA，换个解释器就是另一个指纹。`core_corpus_fingerprint()` 同理
  （它也只被断言“不等于 coverage 指纹”，所以没报红）。
- 结论做法：把“语料身份”和“环境指纹”分开。`coverage_corpus_digest()` = 去掉 `ENVIRONMENT_DERIVED_KEYS`
  （`spec_fingerprint` / `generator_fingerprint`）后的 manifest 哈希，它是**跨解释器恒定**的，被测试钉死；
  `coverage_fingerprint()` 原样发布（远端用于核对的 `c198eb77…` 没有移动），但按解释器记进
  `PUBLISHED_FINGERPRINTS_BY_INTERPRETER`（3.11 → CI 实测值、3.12 → 本机实测值），未记录的解释器会
  **明确报错**并提示“先确认 corpus digest 未变，再记录新值”。
- 关键经验：**凡是被当成“冻结”的哈希，输入里不能有任何一个“跑它的机器”字段**。字节码、编译器版本、
  路径、时区都属此列；正确做法是它们继续**发布**（可审计），但不进身份的哈希。另一个教训：`pytest` 全绿
  不等于推送安全——本地 3.12、CI 3.11，只有一条断言会在 CI 上死，而那条断言恰好就是“冻结”的守卫，
  说明守卫本身有价值，只是守卫错了对象。

## 2026-09-21 · 结果哈希的 `exclude` 只作用于顶层，于是它绑定了计时字段（P055-PID-Agent）

- 场景：同一个 candidate SHA 连跑两次 M5 acceptance，`counts` / `sats` / `gates` / 每条 case 记录（去掉 volatile 字段后）
  **逐字段相同**，但发布的 `benchmark_result_hash` 两次不同（`2d827c1e…` vs `e98863ef…`）。原因：
  `repair_digest` → `canonical_digest` → `canonical_payload(model, exclude=...)` 把 `exclude` 直接交给 pydantic 的
  `model_dump(exclude=...)`，而 pydantic 的 `exclude` **只删顶层键**；`REPAIR_VOLATILE_FIELDS` 里的
  `latency_ms` / `timings_ms` / `*_validation_hash` / `document_id` 嵌在 `cases[i]` 里，于是全部进了哈希（实测
  两次运行有 724 处嵌套 volatile 叶子不同）。本地独立验证脚本：`.freebuff/diag_result_hash_determinism.py`。
- 结论做法：暂不动哈希函数（它同时被 M4 的 `release_validator` / `validation_engine` 用来做 provenance，改口径
  等于改 M4 的语义，需远端裁决）。改用**跨运行可比的表示**：把所有 volatile 字段在各层剥掉后求 canonical 哈希，
  两次运行得到同一个值 `a208bdb0…`；coverage-extension track 的 `payload_hash` 本来就是这种递归剥法，所以
  `report_hash` 两次一致（`f56c2c50…`）—— 同一个仓库里已经存在正确做法，冻结语料那条只是没走它。
- 关键经验：**发布一个哈希时，必须能回答“它绑定了什么”**。凡是“exclude / ignore / normalize”这类逃逸口，
  都要用测试固定它在嵌套结构里的行为；否则哈希会在 README 里当“结果指纹”用，而它实际记录的是那天机器的快慢。
- 后续（远端 2026-09-21 批准 a′ 方案）：不改 M4 的 `canonical_digest`，而在 repair 层新增
  `canonical_repair_result_payload()` / `repair_semantic_digest()` 与 `benchmark_semantic_hash`
  （契约版本 `REPAIR_SEMANTIC_HASH_VERSION = "1"`），legacy `benchmark_result_hash` 保留且规则冻结
  （已发布的三份 acceptance payload 仍复算成它们当初发布的值）。实现过程中又多出两条口径：
  (a) **`generator_fingerprint` 也不进语义哈希**——它摘要 CPython 字节码，同一结果在 3.11/3.12 会被算成
  两个结果；(b) **契约版本字段本身不进哈希**，否则“加字段前发布的 payload”与“加字段后发布的 payload”
  永远无法比较，而那正是审阅者最想做的比较（改为在验证器里单独检查版本）。同时候选 30a4339 的三次
  运行（本地 3.12 两次 + CI 3.11 一次）剥 volatile 后得到同一个语义哈希 `2c8000e7…`。

## 2026-09-21 · “写请求没报错”不等于“缺陷真的存在”（P055-PID-Agent）

- 场景：要给 `CONNECTOR_ENDPOINT_POINT_MISMATCH` / `SYMBOL_DEFINITION_MISSING` 这类“有修复策略但 benchmark 造不出”的 code 补 producer。第一版 producer 的做法是“改字段、看有没有抛异常”：`_patch(p1, {"target": {..., "point": 偏移}})` —— `apply_transaction` **返回成功**，revision +1，history 里有一条真实事务，但读回图纸时缺陷**不在**：`_normalize_endpoint` 在 `_prepare_element` 阶段把绑定点从 port 重新导出，未知 symbol_key / 未知 port_id 则直接 `InvalidOperationError`。写面与导入面（`import_document_payload` → `_validate_import_document`）的拒绝方式还不一样：前者会“接受并重算”，后者硬拒。
- 结论做法：把 “representability” 当成一条要机器验证的断言：`probe_representability()` 对每个 code 在两个入口各试一次，分别记录 `accepted`（有没有抛异常）与 `defect_present`（**用 canonical validator 读回图纸、searched by exact code+validator**）两个字段；只有 `defect_present` 才决定“可达”。测试因此断言：写面 `accepted=True` 但 `defect_present=False`（point mismatch）、导入面 `accepted=False` 且 refusal 里带 `stale`，其余两个 code 两面 hard-refuse。
- 关键经验：**布景代码的正确性不能由写调用的返回值决定**：只要系统在写入/导入时会规范化、重算或补齐字段，就存在“写成功、缺陷不存在”的静默分支；只断言“没抛异常”的守卫会把它当成覆盖，最终在覆盖率上多出一个不存在的数。另一个相关坑：同一个模块里 `from x import _symbol` 会被本模块自己定义的同名 `_symbol` 静默覆盖（报错形式是 `TypeError: _symbol() got an unexpected keyword argument`），导入时显式起别名。

## 2026-09-21 · 浏览器套件的“端口覆盖”只做了一半，于是别人的 checkout 变成了被测系统的缺陷（P055-PID-Agent）

- 场景：本机 8000 端口被另一个 checkout 的后端占着（`GET /health` 返回 `P&ID-Agent 2.1.0-alpha.1`）。local-mode 的 `playwright.config.ts` 早就支持 `PID_AGENT_E2E_API_PORT` / `PID_AGENT_E2E_PREVIEW_PORT`，但 `playwright.shared.config.ts` 硬编码 8000/4173（于是 shared 套件直接拒绝启动），而 `e2e/security.shared.spec.ts` 又把 API root 写成常量 `http://127.0.0.1:8000/api/v2`——就算端口改成功，直连 API 的断言也会打到**另一个 checkout 的后端**上。
- 结论做法：把两个 config 都接到同一组端口变量，并让 preview 的 proxy 指向本次 run 真正启动的端口（`PID_AGENT_API_TARGET`）。`security.shared.spec.ts` 也读同一个变量，否则“浏览器走的服务”和“断言走的服务”会是两台。默认值不变，CI 行为不变。
- 关键经验：**一个“可配置端口”只要有一处漏读，整套安全测试的结论就无效**——而且失效方向最糟：拿到的是环境错误，报出来的是“shared 部署有安全漏洞”。凡是端口/地址类配置，要在同一个 PR 里检查 config、spec、proxy、mock 四处是否都走同一个源。

## 2026-09-21 · 一个 TransactionRequest 只能带 1000 个 operation，而 annotation polish 会给每个带 label 的 symbol 再补 2 个（P055-PID-Agent）

- 场景：M5 scale track 要一张几百元素的合成大图，于是把整张图当作**一个**治理事务提交（“一次逻辑变更”，与 CAD 导入的口径一致）。结果：`annotation polish failed for document doc_…: List should have at most 1000 items after validation, not 1023`。那条日志只是 warning，于是真正浮上来的错误是后面的 `assessment invalid`——看起来像校验器拒绝了我的图纸，实际是布景阶段就崩了。
- 结论做法：按 train（一条 8 阀门链）分块提交，每块一个受治理事务。polish 只对**当前还有 label 的** symbol 补 operation，而上一块已经把它们清空，所以每块的 polish 开销有界；总图规模可以任意大。判据不是“元素总数”，而是“单次事务里 operation 数 × 约 2.6”。
- 关键经验：**benchmark/scale 的布景失败会被下游当成被测系统的失败**。看到“assessment invalid”这类结论先回放布景阶段，尤其当有一行 `… failed: …` 的 warning 出现在它前面时——warning 不等于无害。

## 2026-09-21 · `@dataclass` 挂在异常类上会让它无法携带 message（P055-PID-Agent）

- 场景：`repair_benchmark.py` 里 `@dataclass class BenchmarkSetupError(RuntimeError)`。因为它没有字段，生成出的 `__init__(self)` 不接受任何参数，所以 `raise BenchmarkSetupError(f"{label} could not be compiled: …")` 抛出的不是那句说明，而是 `TypeError: BenchmarkSetupError.__init__() takes 1 positional argument but 2 were given`。这条错误路径在全部测试里从未被走到，所以一直没暴露；一旦走到，它把真正的信息完全盖掉。
- 结论做法：异常类一律不加 `@dataclass`（除非它真的带字段），并在文档字符串里写清它不这么做的原因。同类模块（`repair_scale.py` 的 `ScaleSetupError`、`repair_orchestrator` 的 setup error）保持无装饰器。
- 关键经验：**装饰器的默认行为会改变继承来的语义**。给异常、协议类、Protocol 实现加 `@dataclass` 前，先问一句“它还能接住调用者传的那个参数吗？”

## 2026-09-21 · 真实 CAD 文件是几何，不是 P&ID：scale track 必须把这件事说出来（P055-PID-Agent）

- 场景：§G 要求在大图上重跑修复路径，指定文件导入后有 9757 个元素。但一查类型分布：7167 line + 1830 polyline + 398 circle + 362 text，**0 个 symbol、0 个 connector**。修复 operator 需要一个带 port 的元素才能注入 defect——`role_map_for` 直接抛 `ScaleSetupError`。
- 结论做法：不假装某条 line 是 connector。working copy = 真实导入图 + 一条通过 semantic compiler 与受治理事务追加的阀组 train，并在报告里用 `semantic_seed` 字段写明是否使用、原因、加了多少元素；同时提供 `--no-semantic-seed`，拒绝这么做时以退出码 3（setup 失败）而不是“修复失败”结束。另一个方向的证据（纯导入 metrics：SHA-256 / converter+version / import time / element count / base validation time）与原图一起保留。
- 关键经验：**“大图上的成功率”这句话里，“大图”是什么必须先回答**。当源文件只有几何时，把“为可修结构补一层”写进证据，比挑一张恰好有语义的图更诚实。

## 2026-09-21 · `hash()` 不能进 benchmark seed（P055-PID-Agent）

- 场景：scale track 的 case 集是固定列表，所以最初用 `abs(hash(case_id))` 当 seed——“列表固定了，seed 自然固定”。但 `hash()` 按进程加盐，同一台机器两次运行的两个数字不同，evidence 就跑不出一致结果。
- 结论做法：仍然走 `derive_seed(spec, candidate_sha, family, index)`，index 取 case 在冻结列表中的位置。这样“换列表顺序”成为对证据可见的变更，而不是一次静默重掷。
- 关键经验：**任何进 evidence 的随机量都必须是从已发布的输入派生出来的**，即使当前看起来“固定”。

## 2026-09-19 · “分批写入”不是“一次用户动作”：原子性与 undo 必须定义在用户级操作边界上（P055-PID-Agent）

- 场景：CAD 导入最初写成“先 `create_document()`，再按 1000 操作/批 `apply_transaction()`”。每一批都走受治理通道、都有 revision/审计/undo，看起来比“一次性写完”更“规范”。但它有两个真实缺陷：① 第 N 批失败会留下一份**看起来正常**的半张图（revision 正常、列表里有、能打开）；② `undo()` 一次只弹一层栈，所以 9242 图元的大图一次 undo 只能撤最后一批。测试当时全绿，因为测的是“有事务”和“能撤销”。
- 结论做法：把导入做成**一次性逻辑受治理变更**——新增 `DocumentService.create_document_with_operations()`：在内存里把操作序列逐个应用、校验整份文档、然后**只落盘一次**（一个 revision、一条历史、一条审计、一次 undo 快照）。它**复用 `apply_transaction` 真正共享的那部分**：`_stage_mutation()`（操作应用、编辑器分组规范化、revision 约定、结果文档校验）与同一套 provenance/audit 构造器；**持久化是唯一刻意的差异**，因为新建文档没有可冲突的既有 revision、也没有既有 undo 栈，所以这里写一次而不是走事务提交。它没有分块写路径——操作在内存里顺序应用，完成且通过校验后才整体持久化，“分块”这个说法已从代码与文档里删除。补三类负向测试：注入“第 12 个操作失败”→ `list_documents() == []`；>1000 操作 → 一次 undo 清空、一次 redo 全量恢复；历史只有一条且 `operation_count` 等于操作数，另加一条测试断言这条路径与 `apply_transaction` 共用同一个 mutation kernel。
- 关键经验：**物理事务边界 ≠ 用户动作边界**。当实现里出现“for batch in batches: commit(batch)”时，必须回头问一句：用户眼里这是几件事？失败了会看到什么？按一次 Ctrl+Z 会撤掉多少？这三个问题都答不上来，就还没有定义原子性。

## 2026-09-19 · 用户文件名绝不能进命令脚本：staging 用固定内部名（P055-PID-Agent）

- 场景：DWG 解码要把上传写进临时目录中转。原实现用 `Path(filename).name` 派生暂存文件名、又用 `path.stem` 派生 DXF 输出名，而 AutoCAD 路线是**脚本驱动**的（`/s script.scr` 里写 `DXFOUT <输出路径>`）。一个含换行/引号/控制字符的文件名，就能把额外命令插进 AutoCAD 脚本；同一类问题也存在于“把用户路径拼进命令行”。
- 结论做法：暂存、输出、脚本三类路径全部改成固定内部名（`source.dwg` / `output.dxf` / `converter.scr`），转换器永远只被交给 `<workdir>/input/source.dwg`，原始文件名只保留为展示/provenance 字段。回归测试用一个带换行与引号的恶意文件名，断言它**不出现在** argv 与脚本内容里。
- 关键经验：**“这条路径来自用户输入”与“这条路径会进入脚本/命令行”相遇时，必须做名字替换而不是转义**。同时对“公开报告暴露本机路径”做决定：能力清单与导入报告只给基名与 `<workdir>` 标记。

## 2026-09-19 · 生产构建会静默换掉 shared-mode 测试所需的那份 dist（P055-PID-Agent）

- 场景：先跑 `npm run build`（生产模式）再跑 `npm run test:e2e:shared`，本来 2 passed 的共享部署用例开始 45 s 超时——界面一直等不到 `window.__PID_AGENT_E2E__`。看起来像功能回归，实际是 shared 配置**不自己构建**，它复用目录里已有的 dist，而生产构建不含 e2e 钩子。
- 结论做法：跑 shared-mode 之前先 `npm run build:e2e`（或把构建写进该 npm script）。判据：e2e 钩子是否存在，而不是页面“看起来能不能打开”。
- 关键经验：**同一份产物目录被多种模式共用时，构建顺序就是测试的隐式输入**。看到与改动无关的上游失败，先确认产物是哪种模式产出的，再怀疑自己的代码——否则会去“修”一个根本不存在的问题。

## 2026-09-19 · 会生成基线的 workflow 本身不能吞掉失败（P055-PID-Agent）

- 场景：为了在 CI 渲染器里重生成截图基线，新 workflow 里写了 `npx playwright test … --update-snapshots || true`。理由听起来合理：“断言失败是预期的，因为我们在重写期望值”。但 `|| true` 吞掉的不只是像素断言，还有浏览器启动失败、web server 起不来、测试代码抛异常——于是这个 workflow 能产出一份**绿色的、内容为空的“坏基线”**，而 artifact 看起来一切正常。
- 结论做法：去掉无条件 `|| true`，让更新步骤本身成为真门禁；把渲染器从 `ubuntu-latest` 钉到 `ubuntu-24.04`（基线只对产出它的渲染器有意义）；用**与生成步骤绑定的 sentinel** 证明更新真的跑过——更新前**删除**一张**本渲染器**已提交的基线（另存备份），更新后要求它**被重新生成**且比 marker 新；最后再以 **assert 模式**跑一遍，让留在工作树里的基线必须能自证。
- 两个细节是实测踩出来的：① 必须选**本平台**的文件（`*-linux.png`），否则在 Linux 上删掉 darwin 基线等于什么都没删，证明自然不成立；② **不要用逐字节相等**当判据——漂移由 Playwright 的像素容差定义，带时序元素的画面可以在“断言通过”的情况下重新编码出差几个字节的 PNG，逐字节比较只会制造噪声。
- 两次踩坑值得记住：(a) 墙钟窗口（`-newermt '-30 minutes'`）在 fresh checkout 上假通过（git 刚写过所有 PNG 的 mtime）；(b) 只有 marker、不制造变化，则在**正确的无漂移运行**上假失败（Playwright 只重写真正不同的快照）。正确修法是“让任务自己制造它要观察的那个变化”，而不是把门禁放宽回墙钟窗口。
- 关键经验：**“预期失败”只适用于你明确知道会在哪一层失败的部分**。给整条命令加吞错，等于把“我知道这里会红”扩写成“这里红不红我都不看”。凡是生成 artifacts 的流水线，都要单独验证“失败时它确实会红”。

## 2026-09-19 · provenance 声明必须由“审计记录里的精确值”测试证明（P055-PID-Agent）

- 场景：文档里写着“导入记录源 SHA-256”，代码也确实把 SHA 写进了 `document.metadata.cad_import`。但 `create_document()` 的审计 evidence 只写 name/canvas/history_source，所以“SHA 同时进入审计”这个承诺并不成立——而 metadata 是可以被后续修改的，审计链才是契约凭据。
- 结论做法：给审计证据加上服务端**从实际解码字节算出**的 `cad_import` 绑定块（sha256 / format / converter / converter_version / operation_count），并写精确值断言：`record.evidence["cad_import"]["source_sha256"] == hashlib.sha256(data).hexdigest()`，同时断言 `record.document_id` 与 `record.result_revision`。
- 关键经验：**“记录在某个地方”不等于“记录在承诺的地方”**。凡文档里出现“同时进入 X”这类句子，测试就要精确地在 X 里找那个值；只断言“存在一个 sha 字段”的测试不能防住这类偏差。

## 2026-09-19 · 非均匀仿射变换会改变图元类型（圆→椭圆）（P055-PID-Agent）

- 场景：块的 INSERT 带 `scale=(3, 1)` 时，块里的圆在图纸上其实是椭圆，但导入把它当圆重建，只用了“行列式缩放”得到一个标量半径——图元类型错了，而且看不出来（圆还是圆）。
- 结论做法：重建“原生形状”之前先判断变换类别（`matrix_is_uniform`）；非均匀时改为对**完全变换后**的曲线采样成闭合折线，并报 `CAD_CIRCLE_APPROXIMATED`。配一个非均匀缩放测试与一个均匀缩放的对照测试。
- 关键经验：**几何保真优先于图元类型保真**。任何“把采样曲线还原成原生图元”的优化，都要先确认变换是相似变换；否则宁可用折线。

## 2026-09-19 · 想接“官方 MCP”之前先看本机装了什么：AutoCAD 自带的无界面引擎比 MCP 更有用（P055-PID-Agent）

- 场景：用户装了正式版 AutoCAD，要求“找个官方 MCP 接上”。调查结论：Autodesk 官方公开的 MCP server 是 **Revit / Model Data Explorer / Fusion Data / Product Help** 以及 ACC/Forma 平台侧服务，**没有 AutoCAD 桌面版官方 MCP**；社区那些 AutoCAD MCP 全是第三方，且依赖 Windows 的 COM/.NET/文件 IPC，在 macOS 上根本无法驱动 AutoCAD。即使可用也不该接：一个直接改 DWG 的外部服务会绕开本项目“唯一受治理写通道”的模型（Charter §7 / P0-2），等于开第二条无审计写路径。
- 结论做法：不接写手，接**解码器**。实测发现 **AutoCAD for Mac 2027 自带 `AcCoreConsole`**（`AutoCAD <年份>.app/Contents/Helpers/AcCoreConsole.app/Contents/MacOS/AcCoreConsole`）——官方无界面核心引擎，支持 `/i 输入 /s 脚本`。用它 `DXFOUT` 出 DXF，再交给本项目的自研 DXF 读取器：同一张真实图纸得 **9757 个原生图元、0 个块定义缺失、3.7 s**，而 LibreDWG 的 `dwg2dxf` 只有 6523 个图元并丢掉 157 个块定义（正好是图上最显眼的 140 个阀门）。
- 两个集成坑（都已写成测试）：① AutoCAD 命令行里**空行等于重复上一条命令**，脚本里的空行会让 `DXFOUT` 重新进入、把控制台卡在等输入上（进程不退出→超时）；② `accoreconsole` **不支持 `--version`**，探测版本只能读它启动横幅，而且读完必须把它杀掉（它没有脚本时永不退出）。
- 关键经验：**“能不能调起来”跟“调起来有没有用”是两件事**。在接入任何外部 AI 桥（MCP/插件/插件市场工具）之前，先检查本机已安装的官方工具是否本身就提供无界面入口——这次官方引擎的保真度直接超过所有第三方解码路径，且不引入新的依赖与授权问题。

## 2026-09-19 · 装了重型工具的开发机会悄悄改变测试结果（P055-PID-Agent）

- 场景：把 AutoCAD 接为转换器候选后，三个“没有可用解码器时应该报 no_dwg_converter”的测试开始失败——不是因为逻辑错，而是这台机器现在真的装了 AutoCAD，于是“找不到解码器”这个前提不成立了。
- 结论做法：把“声明式搜索位置”做成可按名字整组替换的 `EXECUTABLE_GLOBS`，所有相关 fixture 直接 `monkeypatch.setattr(cad_convert, "EXECUTABLE_GLOBS", {})`；并额外用“通配符找不到就是找不到”的测试固定住“不会伪造路径”。
- 关键经验：**凡是以“环境里没有 X”为前提的测试，都必须显式关掉 X 的发现路径**，否则它的绿/红取决于开发机上装过什么——CI 与本地会给出不同的结论，而两边都以为自己在测同一件事。

## 2026-09-19 · “单调”必须写清楚跟谁比：参照点写错，一个阶段就能把上一阶段的成果吐回去（P055-PID-Agent）

- 场景：M3 的整理引擎承诺“每个阶段只有不使任何硬性图面指标变差时才被接受”，文档、findings、测试都在说这一句，但代码里 `commit()` 比较的是 **`before`（整轮开始前的输入快照）**。于是“与输入比没变差”被当成了“没有把上一阶段的改善吐回去”：A 把某硬指标 5→1，B 把 1→4，旧实现因 4 ≤ 5 而放行。测试全绿，因为测的都是“最终输出 vs 初始输入”和“一个阶段直接比初始输入更差”。
- 结论做法：参照点改为**最近一次被接受的状态**（`current`，只在阶段被接受时前进，并直接复用该阶段的候选快照，不重算当前图，成本与旧版相同），`DRAFTING_ENGINE_VERSION` 1→2（接受语义变了，摘要必须能区分两种语义）；同时保留“最终 vs 输入”作为第二层保险（`DRAFT_RESULT_REGRESSION`）。回归测试直接抄评审给的计数例（5→1→4 时 B 必须回滚），并逐次断言“比较参照点只能是最近接受态”。
- 关键经验：**描述同一件事的两句话可能指向不同的实现**。“不使任何硬性指标变差”这种主语缺失的句子，必须补上“相对于谁”——否则代码读起来完全自洽。凡是“逐步改进/逐步收敛”的算法，验收时都要问一句：**每一步跟谁比？**
- 真实数据实测（同一活库快照，v1/v2 两个 worktree）：修订后 448 图元图纸提交的操作从 179 降到 81，差额正是旧实现放行过的回退阶段；耗时 45.7 s → 40.4 s。**更严的契约会减少引擎实际动作**，这是预期后果而非退化：硬指标之间不再允许此消彼长，而要让两者兼得应该改成“部分接受”（只落地不冲突的那部分改动），而不是把契约改回宽松。

## 2026-09-18 · 合成的测试 fixtures 找不到真实数据的坑：新功能上线前先跑一遍活库（P055-PID-Agent）

- 场景：M3 的整理引擎有 48 个单测 + 离线 harness 全绿，e2e 也新增了 3 个用例。但把界面指向**真实项目库**后，24 张非空图纸里有 2 张让 `POST /drafting/preview` 直接 500：它们在历史版本/其它 checkout 里引用了当前图例库已不存在的符号（`pressure_transmitter`），而 `DocumentService` 对这类元素会正当地拒绝计算端口坐标（`symbols.get` 的 `KeyError`）。只读路由因此把“数据缺陷”变成“服务错误”。
- 结论做法：把“不可用元素”变成一等概念（`unresolvable_element_ids` = 未知图例的符号 + 绑定到它的管线），从所有 pass 的候选集中排除；报告里给 `DRAFT_SYMBOL_DEFINITION_MISSING` 警告（不阻断门禁），**锁定取证保持为空**（不能让“图例库缺失”冒充“工程师锁定”）；同时保留两道安全网——阶段级 `try/except InvalidOperationError`（在副本上工作、只提交完成的阶段，因此可以直接停在最后一次成功提交）与 `service._symbol_port_point` 的 `KeyError` → `InvalidOperationError` 转换。修复后 24/24 返回 200。
- 关键经验：**fixtures 只证明你想到的形状**。一个只看合成图纸的流水线，会稳定地在你自己的真实数据上第一次运行时报错。新增任何“读整张图”的能力后，第一件事就是拿活库/样本库跑一遍并记录结果（要只读！本项目两个整理路由都是 read 路由，所以这一步是安全的）。

## 2026-09-18 · “不修”也可以是对的，但必须能被机器验证（P055-PID-Agent）

- 场景：真实数据的一轮实测发现，大部分图纸整理后产出很少操作甚至 0 操作（多为“阶段回滚/找不到完整避障路径”）。很容易把报告写成“引擎很保守所以没效果”，或者反过来为了好看而放宽门禁。
- 结论做法：把“不动”也当作一种有据可查的结论——`DRAFT_STAGE_ROLLED_BACK` / `DRAFT_STAGE_UNAVAILABLE` 逐条列出原因，指标块展示 before → after（含不变项），`settled` 明确表示“再跑一次也不会变”。同时把实测数字写进文档（24 张图纸：17 张产出事务、7 张已收敛、11 张分数提升、**0 回归**、中位数 4.2 s、最大 48 s）。
- 关键经验：**“为什么没改”和“改了什么”同样是需要证据的输出**。另外要区分两种“无改善”：① 已经有据可查地达标（好事）；② 引擎能力边界（待办）。把它们写在同一句“无改动”里，等于把待办藏起来。


## 2026-09-18 · 自动“美化图面”的第一性要求是单调：阶段不达标就整段回滚（P055-PID-Agent）

- 场景：M3 把排布、重路由、标签摆放、跨线桥接、碰撞分离串成一条流水线后发现，每一段单独看都在“改好”，合起来却可能把图越弄越糟（挪走一个设备 → 原来最优的管路失效 → 管线穿设备）。
- 结论做法：把“什么算变差”写成一个数据结构（`DRAFTING_HARD_FIELDS`：穿设备 / 节点重叠 / 微小线段 / 斜线 / 越界 / 保留区侵入 / 悬空连接点 / error 数），每个阶段结束时比较 before/after，**只有没有任何硬指标变差才提交**，否则整段回滚并记 `DRAFT_STAGE_ROLLED_BACK`；结果若仍有回归，再补一条 `DRAFT_RESULT_REGRESSION` blocker。
- 关键经验：自动排版工具的“变好看”不能靠自我评价，必须**把判据变成可枚举的数据 + 可回滚的提交边界**。这也让测试可以写成强断言（`hard_regressions(before, after) == []`），而不是“看起来还行”。
- 连锁收益：因为回滚判据存在，各 pass 可以放心地互相干扰——流水线重复到不动点（`pipeline_rounds`），并用 `settled`（再跑一次无事务）作为收敛的可验证定义。

## 2026-09-18 · 锁定必须是“图纸数据”，且必须报告来源（P055-PID-Agent）

- 场景：自动整理最容易造成的事故是“把工程师刚刚人工排好的部分挪了”。把锁定做成请求参数（`locked_element_ids`）最省事，但它随请求结束而消失，下一个人再跑一次整理就把人工成果推平。
- 结论做法：三种来源合成一个冻结集，并逐条回报来源——① 本次请求；② `element.metadata["drafting_lock"]`（编辑器里的“钉住”，跨会话、跨调用方）；③ `metadata.layout_regions` 中 `kind="lock"` 的区域（“这块已确认，绕着它排”）。回报结构 `DraftingLocks` 分字段列出每类来源，另有 `skipped_locked_element_ids` 记录“想动但因锁定而跳过”。
- 关键经验：**“谁冻结了它”是可审计事实，不能只留一个布尔标志**。另外，同一条锁定语义必须接进所有会动几何的引擎（本项目 `auto_layout` 与 `drafting_engine` 共用 `_locked_element_ids`），否则“什么算锁定”会出现两种理解。
- 附带坑：解锁/锁定要写成**普通受治理事务**（改元数据），这样 revision 校验、审计与 undo 全部免费继承；一旦为“锁定”开一个私有写接口，就等于给自动流程开了第二个写入口。

## 2026-09-18 · 几何相交不等于工程相连：跨线只能打一个桥，且只能打一边（P055-PID-Agent）

- 场景：两条管线在图上相交，工程上可能完全无关（跨线），也可能是显式 `junction`（真的分支）。若把“交点”直接当成连接，或把桥随便打在主线上，会把工程语义画错。
- 结论做法：跨线桥**只在次要线**上打（优先级：声明流向 → 折点少 → 更短），每条跨线**恰好一个**桥（双桥会被收敛成单桥），落在 `junction` 上的跨线报 `DRAFT_CROSSING_ON_JUNCTION` 而不是“顺手抹平”；悬空连接点报 `DRAFT_JUNCTION_DANGLING`；**引擎永不新增/删除/重绑拓扑**，整理事务的 patch 一旦出现 `source`/`target` 即报 `DRAFT_TOPOLOGY_CHANGED` blocker。
- 关键经验：Charter P0-4（连接性是语义、不是样式）在实现层的落点就是这条：**“看起来连在一起”和“连在一起”必须走两条不同的代码路径**，并且能被测试分别验证。

## 2026-09-18 · 保留空间要“既绕又改”：只会事后抱怨的检查器，会稳定地产出被抱怨的图（P055-PID-Agent）

- 场景：图例/标题栏/禁布区是声明在 `metadata.layout_regions` 的真实几何。第一版整理只能“穿过去然后报 `DRAFT_RESERVED_REGION_OVERLAP`”，于是每跑一次都稳定地产出一处可修但没修的缺陷。
- 结论做法：保留区同时进入**评分**（走线把它当障碍物）与**修正**（标签优先避开；新增 `reserved_eviction` 阶段把未锁定的设备/连接节点移出保留区）。对自己修不动的那部分（被锁定的侵入者）保留 blocker，而不是把它藏起来。
- 关键经验：如果一个检查器只会在事后报警，那它就是**一份稳定的缺陷生产线**。校验规则的每一项都该问一句：**“引擎能不能在生成阶段就避免它？”** 能避免就必须进评分/修正，不能只进报告。

## 2026-09-18 · 用 git worktree 做 A/B，把“大概率是存量问题”变成证据（P055-PID-Agent）

- 场景：新增功能后本地 Playwright 有 2 个视觉快照失败，M2 时也失败。很容易写“应该是存量问题”，但验收方上一轮已经明确不接受未经证实的“应该是”。
- 结论做法：`git worktree add .freebuff/m2base <accepted-baseline>` 建出上一个已验收 commit 的工作树，把 `frontend/node_modules` 用**软链接**指回复用（免去重新装依赖），在同一台机器同一次运行中跑同一批失败用例，直接比较差异像素数。本轮实测：基线 `22941` / `22574`，本轮 `22868` / `22501`（ratio 都是 0.02）——同一批失败、同一量级。
- 关键经验：**“不是本轮引入”是一句需要测量的话**。worktree + 软链依赖是一个几分钟就能完成的 A/B 手段，比在报告里写“应该是既有问题”便宜得多。用完 `git worktree remove --force` 清理。

## 2026-09-18 · 先 `npm run build` 再直接 `npx playwright test` = 用生产 bundle 跑 e2e（P055-PID-Agent）

- 场景：为验证前端改动，先跑了 `npm run build`，然后直接 `npx playwright test e2e/drafting.spec.ts`，结果 4 个用例失败，其中两个此前是绿的。看着像功能回归。
- 根因：`npm run test:e2e` 会先执行 `build:e2e`（`vite build --mode e2e`），e2e 专用桥（`installE2EBridge` 等）只在该模式下注入；直接用生产 bundle 启动 preview 时页面进不了预期状态，`editor-canvas` 不可见。
- 结论做法：永远用 `npm run test:e2e -- <spec>`（或先手动 `npm run build:e2e`），不要用生产 build 跑 e2e；出现“连画布都看不到”的失败时，**先怀疑构建模式，再怀疑代码**。
- 关键经验：测试脚本里的“前置构建”不是仪式，它定义了被测物。绕过 npm script 直接调底层 CLI，很容易悄悄换掉被测对象。


## 2026-09-18 · “可复现”的摘要必须把算法版本算进去（P055-PID-Agent）

- 场景：M3 要求“同样内容得到同样结果”。如果摘要只哈希输入与输出几何，那么某次改动算法后产出不同但内容哈希一致的中间态时，“同一摘要”很容易被误读成“同一算法”。
- 结论做法：`transaction_digest` 一起摘要 `engine_version + request + input/output content hash + 规范序操作`；规则哈希只对工程内容（剔除 style）计算；各 pass 在 **id 规范序快照**上运行，操作以规范序输出，因此摘要与被发现顺序、存储顺序无关（测试遍历：打乱元素存储顺序仍得到同一摘要）。
- 关键经验：**可复现性是有前提的契约，不是口号**——把前提（引擎版本、输入、算法）写进摘要里，“同摘要 = 同算法同输入同结果”才是真的；改算法时就该提 `ENGINE_VERSION`，否则你提供的是假的不变量。
- 附带收益：把引擎的输出再喂回引擎应当 `settled`（无事务），这条幂等性断言比“再跑一次看着一样”强得多。

## 2026-09-18 · 文档里“唯一实现”的话，要么做成真的，要么删掉（P055-PID-Agent）

- 场景：新模块的 docstring 写着“端口坐标只有一份实现，`DocumentService._symbol_port_point` 已经委托到这里”——但 `service.py` 里其实还有一份**手写副本**（数学一模一样，只是迟早会不同）。这种不一致不会让测试变红，但会让下一个改端口几何的人只改一处。
- 结论做法：把 `DocumentService._symbol_port_point` 真正改为委托 `drafting_geometry.symbol_port_point`（函数内局部 import，避免底层模块长出一条指向上层几何的依赖边），并用一个断言把两份结果钉在一起（测试直接比较 `resolve_ports` 输出与 `service._symbol_port_point`）。
- 关键经验：**“单一实现”是可以被验证的声明**。写 docstring 时如果“委托”二字背后没有 import，那不是设计，是愿望；要么补齐，要么不成此语。

## 2026-09-18 · 以数组引用为依赖的 React effect：一次普通编辑会把用户踢出分析面板（P055-PID-Agent）

- 场景：右侧面板新增「整理」tab 后，用户在面板里点“锁定”（一次普通事务），页面立即跳回「属性」tab：“选中项变了就显示属性”的 effect 被重新触发。
- 根因：effect 依赖 `state.selectedElementIds`（数组引用）。任何事务后 store 都会重新生成选中数组（`filter` 存活 id），于是“同一次选择”变成了“新选择”，effect 把面板强行切走。
- 结论做法：以**选中内容**为 key（`selectedElementIds.join("\u0000")`）而不是数组引用，并用 e2e 守住“锁定后仍停在整理面板”（否则这种回归只能靠人眼发现）。
- 关键经验：React 的依赖数组不能放“会被无害地重建”的引用；“每次编辑都重建”的 state 数组配 `useEffect` 就是一台自动跳页机器。分析型面板（只读、需要停留）与画布选择（主动导航）必须用不同的事件源。

## 2026-09-18 · 派生图层永远只能“可证明地新鲜”（P055-PID-Agent）

- 场景：M2 需要把工程语义图做成可复用的项目级产物（跨图 OPC、项目统计、后续 Agent context），但持久化缓存一旦被当成真值，就会出现“索引说 3 台泵、图纸实际 4 台”的静默错误——这类错误在工程交付里比崩溃更危险。
- 结论做法：缓存行同时保存 `revision + content_hash + builder_version`；新鲜度分两级且**命名诚实**：只有比较 revision 的叫 `fresh`（必要条件），真正重算 content hash 的才叫 `verified_fresh`（承诺）；失效原因逐条列出（`revision_changed` / `content_hash_changed` / `builder_version_changed` / `document_deleted`）；读取入口 `graph()` 先验证再返回，发现过期就重建；项目级读入口把过期/孤儿行变成 `IR_INDEX_STALE` / `IR_INDEX_ORPHAN` finding，而不是把旧数字当新数字返回。
- 关键经验：**派生数据要么可证明新鲜，要么显式承认过期**，没有第三种状态。“缓存命中率”不能凌驾于“工程数字不能错”。同时：缓存不进审计链（可重算的东西不是证据），但**显式重建命令要审计**（“谁在什么时候重算了项目索引”是真实运维事实）。
- 实施细节：`document_content_hash` 只哈希工程内容（元素/图层/系统，剔除 style），因此改颜色不让索引失效、改位号一定失效；`builder_version` 变化令所有行失效，避免“新旧逻辑混合的图”。

## 2026-09-18 · 工程标识应由 tag 决定，重复 tag 必须报错而不是合并（P055-PID-Agent）

> ⚠️ **本条的身份规则已被推翻**（M2 第二次验收，2026-09-18）：tag 是可变工程属性，不能兼任永久主键。现行做法见下方「稳定身份不能由可变 tag 兼任」。本条的“重复 tag 绝不合并、降级要如实标注”仍然有效。

- 场景：工程对象需要跨 revision、跨导入/导出的稳定身份，但 element id 是随机的（导入会重新生成）；而真实图纸又常出现重复位号。
- 结论做法：对象 id 优先由工程位号派生（`valve:hv-101`），无位号时降级为 element id，并用 `identity_scope`（`tag` / `element`）如实标注用的是哪一种；同一文档内重复 tag **绝不合并**，第二个及之后按 element id 排序加确定性 `#2`/`#3`，同时报 `IR_DUPLICATE_IDENTITY`。
- 关键经验：图上两个阀共用位号是**工程缺陷**，不是别名机会；把“看起来一样的对象”合并成一个是把缺陷藏起来。身份降级要写在数据里（`identity_scope`），不要藏在文档里。
- 附带收益：测试可以断言“重导入后对象 id 集合不变”，这正是 IR 能否作为长期工程主线的根本判据。

## 2026-09-18 · 别让结构启发式凭空造出工程语义（P055-PID-Agent）

- 场景：信号线分类很容易写成“一端接仪表就是信号”，但 P&ID 上的**工艺引压/取样点**同样一端接仪表——按该规则会把工艺管线误判成信号。
- 结论做法：信号分类以**显式介质命名**为主（signal/electric/pneumatic/impulse/信号/电/气动…），仅保留一条保守结构规则（两端都是仪表对象）；其余一律留在 process，并把纯结构判断（如“已声明信号却没接仪表”）变成 finding 交给审查。
- 关键经验：启发式可以**发现问题**，不可以**创造语义**；宁少勿多，漏判会被人看到，误判会被 Agent 当真。

## 2026-09-18 · 用“活体枚举 + 声明式契约”证明没有隐藏写路径（P055-PID-Agent）

- 场景：T0.5 后写路径都接上了审计与权限门，但没人能保证以后新加的 endpoint 不会绕过去；靠代码评审回答“还有没有旁路”不可持续。
- 结论做法：新增 `surface_contract.py`（声明式数据，不在导入时授予任何权限）+ 测试从**实时 OpenAPI schema 与实时 MCP 源文件**枚举全部 mutating 路由和 tool 名，双向比对：未声明 → 失败，声明了不存在 → 也失败；“声明为只读”的路由必须附带一个**否定测试**证明它真的不写（例如 `canvas-grid` 不产生 revision）。
- 关键经验：治理机制要能被机器反证。声明式契约 + 活体枚举 + 否定测试，三件套缺一不可；否则契约文件本身会先腐烂。

## 2026-09-18 · 测试里的版本号硬编码会把“旧迁移测试”变成假测试（P055-PID-Agent）

- 场景：v3 迁移测试写的是 `PRAGMA user_version=CURRENT_SCHEMA_VERSION - 1`；schema 从 v4 涨到 v5 后，该测试实际构造的是“谎称 v4 但缺 audit_records”的不可能数据库，迁移直接报缺表——测试失败暴露了它一直没有真正测试 v3→v4。
- 结论做法：迁移测试必须**显式写出目标旧版本号**（`user_version=3` / `user_version=4`）并构造该版本真实具备的表结构；对每个新增 schema 版本补一条“旧版本 → 当前版本”的迁移测试，并断言迁移不会凭空回填历史数据（不伪造证据）。
- 关键经验：测试里凡是“相对当前版本推算出来的历史”，都会随着版本上涨而失真，但未必立刻报错；这类隐式耦合应在 review 时直接改写为显式常量。


## 2026-09-18 · 审批对象要从 JSON Patch 升级为 Semantic Diff（P055-PID-Agent）

- 场景：Approval Gate 已能严格绑定 exact intent，但工程师若只能看到原始 TransactionRequest / JSON patch，仍然很难判断“到底改了什么工程内容”。
- 结论做法：保留 low-level history snapshot 作为 forensic truth，在其上新增 deterministic Semantic Diff 层，把 symbol/connector/junction/text 等结构化变化解释为 valve/equipment/instrument/pipeline 等工程实体变化，并生成 field-level before/after 与可读 summary。
- 关键经验：工程 Agent 的 review object 应是“工程变化”，不是模型 prompt，也不是 raw JSON；低层 diff 与语义 diff 应分层保存，前者保证精确审计，后者服务审批、人机协作和 Agent repair。
- 风险边界：Semantic Diff 的 risk_hint 只能作为 deterministic review hint；安全等级、SIS/PSV/联锁等正式风险判断必须由项目 Rule Engine 与工程标准决定，不能让启发式分类替代工程规则。
- 实施方式：先提供无写入 preview + revision 持久化 + REST/MCP 共用 contract，再在 T0.5 把 diff hash 和 validation evidence 绑定到 approval/provenance。


## 2026-09-18 · Approval 必须绑定 exact intent，不能只批准工具名（P055-PID-Agent）

- 场景：Tool Registry 已能标记 ask/deny，但若 approval 只记录“用户批准 apply_transaction”，同一个批准令牌就可能被换成另一份事务、另一张图或另一个 Agent session 使用。
- 结论做法：Approval 绑定 `session + tool_name + document_id + canonical intent hash`；执行前重新计算 SHA-256 比对；成功执行后状态变为 consumed，禁止重放。Tool Call 另外记录 base/result revision 和 error status。
- 关键经验：工程 Agent 的“人工确认”不能只是前端按钮状态，必须是后端可验证、持久化、与具体工程变更严格绑定的 capability token。
- 旁路治理：不能只保护高层 semantic endpoint；任何模型可访问的低层 MCP mutation API 也必须复用同一 gate，否则 Agent 会自然选择阻力更小的旧工具绕过治理。
- 人机边界：普通人工编辑器事务仍可直接进入 DocumentService；Agent-originated engineering change 才强制走 Harness Approval Gate，避免把治理层错误地变成所有 UI 点击的额外负担。
- 适用场景：CAD/CAE、数据库变更、基础设施、金融操作等需要“模型可自主规划，但关键写入由人明确批准”的 Agent Harness。


## 2026-09-18 · Tool Registry 先做元数据层，不重写事务执行器（P055-PID-Agent）

- 场景：按 PROJECT_CHARTER Priority 0 启动 Agent Harness 改造；仓库已有成熟的 DocumentService、TransactionRequest、SemanticTransactionCompiler、MCP/REST 能力，若直接重写执行路径风险很高。
- 结论做法：先新增 canonical Tool Registry，只统一机器可读的 schema、permission、risk、side-effect、preview、idempotency、audit event 和 surface；REST、MCP、semantic planner 共用同一 catalog，现有执行器和原子事务边界保持不变。
- 关键经验：Harness 抽象应先“包住”稳定工程内核，再逐步把 permission/session/audit 接入执行门；不要为了架构漂亮而先推翻已验证的事务系统。
- 风险控制：只登记已有真实执行路径的工具；Charter 中尚未实现的理想工具不能先写进 registry 冒充能力。工程变更型 semantic apply 先声明 ask，下一阶段再做 enforcement。
- 验收：增加 registry 单测、REST/semantic schema 同源测试、MCP catalog 同源测试，并由 CI 执行 ruff/quality-harness/pytest/frontend/e2e。

## 2026-09-18 · 用 Canonical Charter 约束未来模型重规划（P055-PID-Agent）

- 场景：项目从“AI 可编辑的结构化 P&ID 软件”进一步明确为面向工程交付的 Agent Harness；未来模型能力会持续升级，单纯维护临时 Roadmap 容易发生目标漂移。
- 结论做法：新增根目录 `PROJECT_CHARTER.md`，把最终工程交付目标和 P0 不可变原则与可变技术路线分离。模型可以优化 IR、工具粒度、数据库、UI、Multi-Agent 等实现，但不能自行取消 semantic-first、受控工具修改、deterministic validation、audit/rollback、model-agnostic 和人工正式 release approval。
- 关键经验：长期 AI 项目不能只写“功能路线图”，还需要明确 immutable core、mutable architecture、benchmark、release gate 和 replanning governance；否则模型越强，越可能高效地偏离最初工程目标。
- 实施原则：先在现有 DocumentService + TransactionRequest 上增加 Tool Registry，不做大爆炸重写；优先完成 Session、Permission/Approval、Semantic Diff、Audit，再逐步升级 Engineering IR 和 project graph。
- 适用场景：任何需要多年迭代、会被多代 Agent 接力开发、同时又有强工程质量/合规责任边界的项目。
- 待同步：工作区总库 REUSE_AND_PITFALL_LOG.md 不在当前 GitHub 仓库连接范围内，本轮仅完成项目内日志。

## 2026-08-21 · 左侧侧边栏双容器滚动冲突根除、全域滚轮穿透与导航标签体系（P055-PID-Agent）

**场景**：用户反馈当图纸较多或点开分类文件夹后，其它文件夹与图纸被向下挤出视口且无法用鼠标滚轮向下滑动，且侧边栏未见清晰可用滚动条。

**结论做法**：
1. **根除嵌套滚动陷阱（Scroll Trap）与全域滚轮穿透**：
   - 彻底移除了 `.document-tree-list` 内部的 `max-height` 和 `overflow-y: auto` 嵌套滚动限制，使图纸目录在侧边栏自然铺展；
   - 将外层 `.sidebar.documents-panel` 设为唯一主滚动容器（`overflow-y: auto` + `scrollbar-gutter: stable` + `scrollbar-width: thin`），并在明暗双主题下配置高对比度滑块，使鼠标在侧边栏任意位置滚动均能平滑穿透滚动到底。
2. **左侧面板导航分栏与一键折叠（`App.tsx` / `DocumentTree.tsx`）**：
   - 顶部提供 `[ 全部 ] [ 📁 图纸 (N) ] [ 📐 图例 ]` 3 档视图切换，支持一键切换到专属满屏图纸管理视图；
   - 工具栏新增 `⊞ 展开全部 / ⊟ 折叠全部` 快捷按钮，支持一键收拢所有分类以便迅速定位目标文件夹。
3. **单位图例收敛与基础图元过滤（`SymbolPalette.tsx`）**：
   - 自动过滤 `category === "基础图元"`，左下角纯净化为工程物项，基础图元由顶部工具栏专职负责。

**验证**：前端 `npm test` **98/98 全部通过**，`npm run build:e2e` 0 报错，后端 `pytest -q` **271/271 全部通过**，E2E 测试 **42/42 全绿**。

**适用场景**：复杂 CAD 侧边栏多树状节点滚动优化、滚动陷阱消解与分栏导航。

（已同步总库 2026-08-21）

## 2026-08-21 · 大模型流式传输阻塞根因排查与 Starlette ASGI 中间件改造（P055-PID-Agent）

**场景**：用户使用 Ollama / MiniMax M3 Cloud / DeepSeek / Kimi 等模型执行生成时，遇到「额度消耗但无反馈、界面长时间转圈、流式规划未返回有效结果」的严重问题。

**结论做法**：
1. **消除同步阻塞请求与重复调用**：
   - 彻底移除了 `semantic_planner.py` 中流式连接前多余的同步探测性 `client.post`，直接使用单次 `client.stream("POST", ...)` 建立连接，避免首字生成前耗尽额度与产生长时间阻塞。
2. **Starlette BaseHTTPMiddleware 流式冲突与 ASGI 中间件重构**：
   - 排查发现 FastAPI 挂载的 `BaseHTTPMiddleware`（如 `@app.middleware("http")`）在 `StreamingResponse` 进行 `listen_for_disconnect` 时，因底层 TaskGroup 协程读写冲突会抛出 `RuntimeError: Unexpected message received: http.request`，直接强行切断 SSE 连接并导致前端 500。
   - 将 `RequestDiagnosticsMiddleware` 与 `RequestBoundary` 全面重构为原生纯 ASGI 中间件（`async def __call__(self, scope, receive, send)`），彻底根除 TaskGroup 冲突与伪 `http.request` 重复投递。
3. **主流大模型思考链多协议统一分流**：
   - 针对 Ollama / MiniMax 的 `"reasoning"`、DeepSeek / GLM 的 `"reasoning_content"`、OpenRouter 的 `"reasoning"` 以及内嵌 `<think>...</think>` / `<thought>...</thought>`，统一由状态机分流至 `thinking` SSE 通道，实现秒级逐字打字涌现。

**验证**：使用本地 Ollama 与 MiniMax M3 Cloud 真实联调端到端 P&ID 出图流式测试，100% 成功生成储罐与离心泵标准对齐管线，质量评分 100.0 分；后端 `pytest -q` 271/271 全部通过，前端 `npm test` 98/98 全部通过。

**适用场景**：FastAPI / Starlette SSE 流式端点与全局安全/诊断中间件集成、主流推理模型思维链统一分流提取。

（已同步总库 2026-08-21）

## 2026-08-21 · 基础图元顶部分类快捷栏（免属性弹窗）与大模型思考/生成双流式传输（P055-PID-Agent）

**场景**：用户提出两项工程交互增强需求：① 基础图元（如云线、六边形、八边形、菱形、圆柱、机柜、气泡、粗箭头等）不同于复杂工业设备/阀门，放置时无需弹出工程属性配置弹窗；且希望将其置于顶部工具栏分类收纳，支持直接拖拽至下方画布；② 在大语言模型执行自然语言规划时，希望能够实时流式看到模型的深度思考过程（Chain-of-Thought / Reasoning）与输出草案内容。

**结论做法**：
1. **基础图元免属性弹窗与顶部菜单栏分类快捷工具栏（`BasicShapesToolbar.tsx` / `engineeringProperties.ts`）**：
   - 在 `engineeringProperties.ts` 中实现 `isBasicShapeSymbol()` 判定；在 `EditorCanvas.tsx` 中当检测到基础图元时跳过 `requestItemProperties`，拖入/点击放置立即直接落图。
   - 顶部工具栏新增 `BasicShapesToolbar` 下拉分组菜单：分为「几何逻辑」、「设备容器」、「标注流向」、「管道附件」4 个子分类；每个图元卡片均设置 `draggable={true}`，支持鼠标直接拖拽放置到下方画布，或点击选中后单击画布落图。
2. **大语言模型思考过程与输出流式传输（`plan-v2-stream` / `AgentStreamingViewer.tsx`）**：
   - 后端新增 `POST /documents/{document_id}/agent/plan-v2-stream` SSE 端点，在 `SemanticAgentPlanner` 中实现 `_stream_model_json` 与 `stream_plan_events`；同时兼容提取 `delta.reasoning_content`（DeepSeek-R1 / Qwen 等）和 `<think>...</think>` 内嵌思考标签。
   - 前端新增 `api.planSemanticAgentStream` 与 `AgentStreamingViewer.tsx` 响应式流式组件，以双折叠卡片（🧠 思考过程 / 📝 生成草案）配合打字光标和呼吸指示灯实时呈现模型思维链。
3. **踩坑点**：
   - SSE 流式端点须加入 `security.py` 的 `_is_agent_planning_path` 白名单，确保鉴权与生命周期管理一致。
   - Playwright 测试拦截规划请求时，路由匹配规则应使用 `**/agent/plan-v2*` 通配符兼容普通请求与流式请求。

**验证**：后端 `pytest -q` **271/271 全部通过**，前端 `npm test` **98/98 全部通过**，`npm run build:e2e` 0 报错，Playwright E2E 全量测试 `npm run test:e2e` **42/42 100% 全绿**（含新增 `basic-shapes.spec.ts`）。

**适用场景**：CAD/绘图软件顶部快捷图元分类栏、免属性快速落图交互、LLM Agent 推理流与思考过程实时可视化。

（已同步总库 2026-08-21）

## 2026-08-21 · 项目分类文件夹树状图纸归档与通用基础图元库移植（P055-PID-Agent）

**场景**：用户反映散落的图纸过多无法分清归属项目，要求在左侧支持新建项目文件夹（分类）并按装置/工段/系统归档管理图纸；同时从 draw.io 移植通用工业常用基础图元（变更云线、六边形位号框、八边形安全框、菱形判定框、立式圆柱体、立方体机柜撬块、梯形下料槽、平行四边形IO框、引线说明气泡、工艺粗指示箭头、8字盲板、阻火器、管道视镜等）。

**结论做法**：
1. **项目分类文件夹体系与树状图纸管理（`DocumentTree.tsx` / `FolderDialogs.tsx`）**：
   - 文件夹列表维护在 `projectSettings.metadata.folders`（`id`, `name`, `created_at`）中，天然随项目包导入/导出持久化；图纸归属记录于 `Document.metadata.folder_id`。
   - 左侧侧边栏引入 `DocumentTree` 分组手风琴折叠树：支持一键新建分类、重命名分类、删除分类（关联图纸自动转入「未分类」）、分类内图纸数量 Badge、以及下拉框一键跨文件夹快速移动。
   - 新建图纸弹窗（`CreateDocumentDialog.tsx`）支持直接下拉指定所属项目分类。
   - 顶部集成实时双向搜索过滤框（支持模糊搜索图纸名与文件夹名）与一键清空 `✕`。
2. **draw.io 核心基础图元库移植（`standard_symbols.json`）**：
   - 新增 `"基础图元"` 顶层分类，涵盖变更云线 `revision_cloud`、六边形位号框 `hexagon_tag`、八边形安全框 `octagon_box`、菱形判定框 `diamond_decision`、立式圆柱体 `cylinder_vessel`、立体机柜撬块 `cube_cabinet`、梯形沉降槽 `trapezoid_hopper`、平行四边形IO框 `parallelogram_io`、引线标注气泡 `callout_bubble`、工艺粗指示箭头 `block_arrow_right`，以及管道附件 8字盲板通/断、防爆阻火器、管道视镜等。
   - 所有图元严格符合 Quality Harness 的 `_SUPPORTED_SHAPES` 闭合路径规范与端口流向规范。
3. **踩坑点**：
   - `DocumentSummary` 模型需显式返回 `metadata: dict[str, Any]`，以便前端 `/documents` 列表接口单次请求即可直接获得每张图纸的 `folder_id`，无需对每张图纸发起单独的详情查询。
   - 文件夹创建/重命名弹窗严格遵循项目 SOP 规范，禁止使用原生的 `window.prompt()`，全面采用应用内受控对话框（`FolderDialogs.tsx`）。

**验证**：后端 `pytest -q` **271/271 全部通过**，前端 `npm test` **98/98 全部通过**，`npm run build:e2e` 0 报错，Playwright E2E 全量测试 `npm run test:e2e` **41/41 100% 全绿**（含新增 `project-folders.spec.ts`）。

**适用场景**：多图纸大型工程项目分类归档树、文件管理交互设计、通用工程几何图元库扩充。

（已同步总库 2026-08-21）

## 2026-08-21 · 属性面板三段式架构与图例库悬停放大镜预览（P055-PID-Agent）

**场景**：借鉴 draw.io 优秀的 Format Panel 与图例 Sidebar 交互，完成右侧属性面板三段式分类（`全部` / `⚙️ 工程` / `🎨 样式` / `📐 排列`）重构，并在排列面板中集成快捷对齐、等间距分布、编组与编辑锁；左侧图例库新增悬停 Popover 放大预览、分类徽章、尺寸与端口清单展示，并为图例搜索框添加一键清空按钮。

**结论做法**：
1. **右侧属性面板三段式重构（`PropertyInspector.tsx`）**：
   - 顶部提供 `[ 全部 ] [ ⚙️ 工程 ] [ 🎨 样式 ] [ 📐 排列 ]` 4 档快速视图切换；默认「全部」视图呈现完整参数卡片栈，点击单个分类可聚焦对应工程/样式/几何视图。
   - 排列面板中集成多选快捷对齐（左/中/右/顶/中/底）、等间距均匀分布（水平/垂直）、编组/解组与图层锁定按钮，一键通过原子事务 `update_element` 提交更新。
2. **左侧图例库悬停放大预览与搜索优化（`SymbolPalette.tsx`）**：
   - 鼠标悬停图例卡片时，经过 350ms 防抖自动弹出高清 Popover 预览卡片，包含大号矢量预览、物项类型 Badge、标准尺寸、端口方向与介质清单，移出即销毁。
   - 搜索框内嵌快捷 `✕` 一键清空按钮，提升搜索筛选效率。
3. **踩坑点**：
   - 属性面板内部分类按钮勿使用 `role="tab"`，避免与页面顶层 5 大主面板 Tab（`[role="tab"]` `属性 1` 等）产生 Playwright Strict Mode 定位冲突。
   - 属性面板使用条件分块渲染与全量 `all` 默认态，既保障单选/多选表单数据统一无漏提交，又完全兼容自动化测试对隐藏输入框的访问。

**验证**：前端 `npm test` **98/98 全部通过**，`npm run build:e2e` 0 报错，Playwright `npx playwright test` **40/40 100% 全绿**，后端 `pytest -q` **271/271 全部通过**。

**适用场景**：复杂 CAD 属性面板三段式布局、图元悬停放大与端口提示、表单无缝原子持久化。

（已同步总库 2026-08-21）

## 2026-08-21 · 工业标准图元库扩充与智能磁吸等间距吸附体系（P055-PID-Agent）

**场景**：吸收 draw.io 优秀图例与交互算法体系，扩充化工与流程工业核心标准图元（如角阀、三通调节阀、减压阀、螺旋板换热器、精馏塔、旋风分离器、袋式过滤器、螺杆泵、罗茨风机、文丘里混合器），并增强管线跨线桥控制与画布智能磁吸对齐（Smart Guides / 等间距吸附 / 放置吸附）。

**结论做法**：
1. **标准图元库扩充（`standard_symbols.json`）**：
   - 提取并新增 10 个高频工业图元，严格遵循 `SymbolDefinition` 规范，所有闭合截面使用规范 `path`（`d="M ... L ... Z"`）而非非标准的 `polygon`，确保与 Quality Harness、DXF 分层导出、CairoSVG 渲染 100% 兼容。
   - 所有端口（`ports`）设置严格的方向性（`in` / `out` / `bidirectional`）与介质类型（`process` / `drain` 等）。
2. **智能磁吸与等间距吸附（`editorGeometry.ts`）**：
   - `snapSelectionToGuides` 新增多目标中心间的等间距候选计算（`source: "equidistant"`），当移动元件到两相邻元件的等距位置（`dist(A, B) == dist(B, C)`）时，自动触发磁吸并以翠绿色（`#10b981`）呈现等间距辅助参考线。
   - 新增 `snapPointToGuides(point, targetRects, tolerance)`，在图元拖入画布放置（`onCanvasDrop`）时即时磁吸到已有设备中心或边缘。
3. **踩坑点**：
   - AgentCAD 后端 `quality_harness.py` 对图元形状有严格的 `_SUPPORTED_SHAPES = {"line", "polyline", "rect", "circle", "path", "text"}` 静态白名单检查，图元形状切勿使用 `polygon`，应使用标准 SVG `path`。

**验证**：后端 `pytest -q` **271/271 全部通过**，`ruff check agentcad` 0 报错，前端 `npm test` **98/98 全部通过**，Playwright e2e `npm run test:e2e` **40/40 100% 全绿**。

**适用场景**：P&ID 标准图例扩展、CAD 智能参考线与等间距吸附算法、端到端图形质量门禁。

（已同步总库 2026-08-21）

## 2026-08-21 · 物项专属工程属性弹窗与下拉自填配置体系（P055-PID-Agent）

**场景**：用户拖拽或点击放置不同物项（如阀门、设备、管线、仪表、管件/跨图等）到 P&ID 画布时，需要弹出分类专属的工程属性配置对话框；涵盖出入口管径（DN50/DN100/1/4"等标准）、公称压力、材质、故障安全位置（FC/FO/FL/FI）、常态位置（NO/NC/CSO/CSC）、量程与信号制式、设计参数等；所有字段支持广域预设下拉与自由自填兼备（非必填，可一键跳过），并在右侧属性面板实时同步与修改。

**结论做法**：
1. **分类专属 Schema 与标准预设库**（`engineeringProperties.ts`）：
   - 基于 GB/T、HG/T 20559、ASME B16.5、ISA 5.1 标准，建立 5 大类专属 Schema（`valve` 阀门、`equipment` 过程设备、`connector` 工艺管线、`instrument` 过程仪表、`node_fitting` 管件/跨图）。
   - 预设涵盖公称通径（DN10 ~ DN500，1/8" ~ 20"）、压力等级（PN10 ~ PN100，Class 150 ~ 900）、材质（304/316L/碳钢/钛/哈氏合金/PTFE 等）、驱动与故障位置、信号制式（4-20mA+HART/总线）等。
2. **受控弹窗宿主与 Combo-box 交互**（`ItemPropertyDialogHost.tsx`）：
   - 拖拽与点选符号放置时唤起受控弹窗，展示分类 Badge 徽章、位号输入、专属参数双列网格。
   - 所有字段使用 HTML5 `<input list="...">` + `<datalist>` 兼顾模糊下拉预设与自由输入自填，支持「直接跳过」、「确认并放置」与「取消」。
3. **右侧属性栏双向同步与原子持久化**（`PropertyInspector.tsx`）：
   - 元素选中时根据类别自动渲染专属工程参数组，修改通过 `buildPropertyPatch` 将属性结构化存入 `element.properties` 与通用兼容 `element.metadata`。
4. **踩坑点**：
   - `<input list="...">` 元素在无显式 `htmlFor` 时，Playwright 默认角色为 `combobox` 而非 `textbox`，应使用 `getByLabel` 定位，并通过 `<label htmlFor="...">` 与 `<input id="...">` 建立显式关联以增强可访问性。
   - 弹窗确认按钮与取消按钮的 accessible name 避免包含相同子串（如「取消放置」包含「放置」可能引起 Playwright strict mode 冲突），分别命名为「取消」、「直接跳过」、「确认并放置」。

**验证**：前端单测 `npm test` 96/96 通过，Playwright 端到端测试 `npm run test:e2e` **40/40 100% 全绿**（含新增 `item-properties.spec.ts`），后端 `pytest` 271/271 全部通过，`ruff check agentcad` 0 报错。

**适用场景**：工程 CAD/P&ID 专属物项参数录入、HTML5 原生下拉与自填组合控件、前端受控表单弹窗体系。

（已同步总库 2026-08-21）

## 2026-08-21 · 取消超时硬顶与随时手动叫停机制落地（P055-PID-Agent）

**场景**：本地大模型（如 Ollama、LM Studio 或私有部署量化模型）推理与规划耗时较长，原有的 120s/600s 超时上限会导致本地大模型规划经常被系统截断中断；用户要求取消超时设置，改为默认一直持续，同时新增各操作的即时「停止 / 叫停」按钮供随时人工干预。

**结论做法**：
1. **取消超时硬顶，默认无限持续**：
   - 后端 `Settings` 将 `agent_timeout_seconds` 默认值设为 `None`（取消 `<= 600` 的强制硬编码检查，允许环境变量指定或留空表示无限等待）。
   - `ProviderConfig.timeout_seconds` 设为可选 `float | None`，`httpx.Client(timeout=provider.timeout_seconds)` 当 timeout 为 None 时默认不中断连接，满足本地大模型长生成需求。
   - 前端从 Agent 高级设置中彻底移除数字超时输入框与有效上限显示，不强加硬性截断。
2. **全链路 AbortController 与即时叫停交互**：
   - 前端 `api.ts` 的 `planSemanticAgent`、`replanSemanticAgent`、`testProvider`、`listProviderModels` 统一接收 `signal?: AbortSignal`，在 `authorizedFetch` 中监听并在捕获到 `AbortError` 时平滑转为用户友好的取消响应。
   - 手动模式生成中（`planningAgent`/`repairingAgent`）与自动执行中（`AutomaticAgentRunner`）均提供醒目的「🛑 停止生成」/「🛑 叫停」按钮，点击立即调用 `abortController.abort()` 释放连接，清空加载态并优雅提示「已手动停止生成」。

**验证**：后端 `pytest` 271/271 全部通过，`ruff check backend` 0 报错，前端 `npm test` 92/92 通过，`npm run build` & `build:e2e` 通过，Playwright e2e `npm run test:e2e` **39/39 100% 全绿**。

**适用场景**：本地慢速大模型接入、长时 Agent 规划任务、前端 fetch 实时取消（AbortController）与优雅状态恢复。

（已同步总库 2026-08-21）

## 2026-08-21 · 零个人配置商业化交付与厂商解耦纯净化（P055-PID-Agent）

**场景**：彻底完成商业化纯净化改造（零个人配置交付，任何用户部署/开箱即用，动态获取模型，彻底移除第三方私有域名、具体厂商名如 Kimi/DeepSeek/Groq 等硬编码 Preset 与默认模型名，源码与文档 100% 厂商中立），并修复存量 e2e 测试（effective timeout 180s 校验与 OPC 双击跳转）。

**结论做法**：
1. **零默认模型与 100% 厂商解耦标准**：
   - 彻底废除源码中的任何具体厂商命名（如 Kimi）与预设模型（如 `kimi-for-coding`），`providerPresets.ts` 仅保留标准「OpenAI 兼容端点」、「Ollama 本地服务」、「LM Studio 本地服务」、「自定义端点」，且 `defaultModel` 全部置空/移除。
   - 所有外部 LLM 端点、Token 限制、推理模型判定全部转为标准通用协议与环境变量配置（如 `PID_AGENT_REASONING_MODELS`），前端通过 `/models` 动态发现模型或用户手动输入。
   - 提供标准化 `.env.example`，文档中将专有厂商教程替换为通用的 OpenAI-compatible 规范。
2. **Playwright 双击事件在有副作用的单次 handler 下失效**：双击操作（`dblclick`）会在首次 click 时触发 `onClick`。如果 `onClick` 触发了局部状态改变（如选中元素导致侧边栏/属性栏展开，引起 SVG 画布容器 resize 或微位移），第二次 click 会落在屏幕不同坐标上，浏览器将无法聚合产生 `dblclick` 原生事件。**做法**：对于需要支持双击跳转或编辑的透明命中层（如 OPC jump target），单次点击不要触发改变布局的副作用，让双击与捕获监听器纯净触发；同时 JSX 文本中不要把 `&` 误写为 `&amp;`（React 会渲染字面量 `&amp;` 导致选择器失配）。
3. **Playwright webServer 环境变量注入**：`document-creation.spec.ts` 会校验服务端的有效超时配置，需在 `playwright.config.ts` 的 `webServer.env` 中显式注入 `PID_AGENT_AGENT_TIMEOUT_SECONDS: "180"`。

**验证**：后端 `pytest` 270/270 通过，`ruff check` 0 报错，前端 `npm test` 92/92 通过，`npm run build:e2e` 通过，全量 e2e 测试 `npm run test:e2e` **39/39 首次全绿**（含 10 张视觉快照回归），全局 `workspace-check.sh` 0 error。

**适用场景**：商业化项目交付纯净化、LLM 协议通用化与厂商解耦、Playwright e2e 双击交互排障、React SVG overlay 事件模型设计。

（已同步总库 2026-08-21）

## 2026-08-20 · 青创大赛路演 PPT 生成与"无视觉模型"验证法（P055-PID-Agent）

**场景**：依据项目计划书 docx 用 PptxGenJS 生成 18 页路演 PPT（深色科技风），嵌入氩气 P&ID、国标阀门图例与编辑器 e2e 截图；本会话模型（deepseek-v4-pro）无图像输入，且宿主 describe-image 未配置视觉模型 baseURL，无法直接看图。

**结论做法**：
- PPT 生成链路：pitch/deck.js（pptxgenjs + slides skill 的 helpers：imageSizingContain / warnIfSlideHasOverlaps / warnIfSlideElementsOutOfBounds）→ LibreOffice 渲染逐页 PNG（render_slides.py，注意本机 soffice 不在 PATH，需 PATH="/Applications/LibreOffice.app/Contents/MacOS:$PATH"）→ slides_test.py 溢出检测 → 用 macOS Vision 框架写 swift OCR 脚本逐页核验文字 → PIL 逐行像素高度验证 chip 单行渲染。
- 中文字号换行估算：CJK=1.0 单位、ASCII=0.62、空格=0.35，宽度=(units*pt/72)；chips 文本需留 0.42in 内边距并避免" / "空格连排，否则窄药丸内折行溢出。
- OCR 验证清单：每页标题/关键数字/里程碑标签（M1-M5）/底部技术栈 chips 全部命中；light 文字(>160 灰)与面板边框(<150 灰)用不同阈值区分行高。

**踩坑点**：
- **write 工具写 JS 时模板字面量会吃掉 \n 转义**：deck.js 内含 '\n' 的字符串被写成真实换行导致 SyntaxError，需事后 edit 修补或写入时用 \\n。
- **imageSizingContain 返回不带 path**，addImage 需自行拼 { path, ...contain }。
- **warnIfSlideHasOverlaps 对"文字压面板/圆点压✓"必报 severe**：属正常卡片设计，在代码处注释"有意设计"即可，真正的文字互压（声明盒相交）才需修。
- **describe_image 在本宿主不可用**（describe-image baseURL 未配置），read_image 因模型非多模态被拒；本机验证方案=OCR+像素统计，能覆盖"字在不在/是否折行/是否越界"，但不能审美判断，最终版式需人工过一遍 montage.png。
- **fonts**：全篇指定 Microsoft YaHei（Windows/WPS 命中）；macOS LibreOffice 渲染自动替代为冬青黑体，全角等宽版式不变。

**适用场景**：无视觉能力的会话里生成并自检 PPT/海报等图文产物；中文 PPT 换行与 chip 宽度估算；slides skill 的渲染/校验脚本在本机的 PATH 与字体坑。

（待同步总库）


# 本项目踩坑记录（REUSE_AND_PITFALL_LOG）

本项目专属的踩坑/可复用经验明细。总项目库 `/Users/joe/ai/Astra/踩坑日志.md` 为全局汇总。

规则：执行任务前先读本文件；任务完成后**双写**——先追加本文件，再同步追加总库（见 AGENTS.md）。

已有记录：

## 2026-08-19 · UI token 化重构与 e2e 环境坑（P055-PID-Agent）

**场景**：分支 `ui-polish-2026-08-19` 对前端做整体视觉重构（美观简洁大方），只改 CSS 不动 JSX/TS，并保持浅/深双主题与 e2e 视觉回归通过。

**结论做法**：
- 重构策略：`styles.css` 整体重写为设计 token 驱动——`:root` 定义浅色 token、`.app-shell[data-theme="dark"]` 覆盖为深色 token；各文件早已引用但从未定义的 `var(--border)/var(--panel-background)/var(--muted-text)` 等变量顺带生效。工程画布配色（#69778a/#9ba8b8 与 SVG 元素色）严格不动。
- 验收：临时 Playwright 截图脚本（浅/深/命令面板/Agent 面板四张）人工比对 → `test:e2e:update` 重生成 10 张快照 → 全量 e2e。

**踩坑点**：
- **Playwright webServer 端口冲突要杀子进程**：`kill` npm/uvicorn 包装进程后，vite preview 与 uvicorn 的子进程仍占着 4173/8000，`reuseExistingServer:false` 直接报错；必须 `lsof -nP -iTCP:8000 -sTCP:LISTEN` 找到真实 PID 再杀。
- **Playwright 浏览器版本严格绑定**：本机缓存有 chromium-1223/1234，但项目 @playwright/test 1.61.1 只认 1228，需 `npx playwright install chromium`；临时截图脚本可用 `executablePath` 指向其他缓存版本应急。
- 临时 node 脚本放 `/tmp` 会 ERR_MODULE_NOT_FOUND（ESM 从脚本所在目录解析依赖），必须放进 frontend/ 目录内。
- e2e 两个存量失败（基线同样失败，与 CSS 无关）：`document-creation`「effective timeout」期望上限 180s，但 playwright.config.ts 的 webServer env 未设 `PID_AGENT_AGENT_TIMEOUT_SECONDS`（后端默认 600）；`flow-runtime`「OPC double click」跳转失败根因未查。UI 改动验收前先跑基线对照，避免把存量失败算到自己头上。

**适用场景**：大型 CSS token 化重构、Playwright webServer/浏览器版本排障、UI 回归的基线对照方法。

（已同步总库 2026-08-19）

## 2026-08-06 · 全量 review + 修复后提交（P055-PID-Agent）

**场景**：接管 main 分支 63 文件未提交修改（+5118/−373，codex_handoff 称"已准备推送"但实际未提交），两轮 review 子代理 + 未跟踪新文件审查 + 人工验证，修复 4 中危 + 7 低危后分组提交。

**结论做法**：
- 中危修复：`diagram_quality.py` ① `_element_rect` 旋转符号用绕中心旋转的精确包围盒（0/180° 快速路径）；② `_segment_intersects_rect` 非正交段用 Liang-Barsky 裁剪（要求 t1-t0>EPSILON，保持"严格穿过"语义）；③ `route_connector_points` 交叉计数用按主轴排序的一维段索引 + 二分定位（预排除共享端点连接），`_port_direction`/`infer_flow_direction` 增加 element_map 参数复用；④ `svg.py` `embedded_off_page_label` 坐标由硬编码 (47,30) 改为按定义尺寸推导。
- 低危：`_expand_compact_cabinet_branches` 画布底部空间不足时整体上移组而非压缩高度（8 分支场景不再重叠溢出）；`_place_compact_nodes` 候选枚举上限=到画布边界最大距离；`_request_model_json` 用显式 `repair` 参数替代 `user_prompt.startswith("Schema repair attempt:")` 前缀判定（基类调用点传 repair=True）；compiler polish 异常 `pass` → `logging.warning`；`deleted_text_ids` 排序；前端 renameCurrentDocument 补 catch（`messageFromError` 从 store.ts 导出）。
- 提交分组：feat:quality+标准阀门图例 / feat:vision+SVG+agent runtime / feat:frontend / chore:规则与脚本。

**踩坑点**：
- **本机没有 vitest**，`npx vitest run` 会临时拉取 vitest 4 且与项目 `node:test` 风格测试不兼容 → 33 文件全报 "No test suite found"。项目前端测试必须用 `npm test`（`node --experimental-strip-types --test tests/*.test.ts`）。
- review 子代理环境无 git diff/pytest 权限，只能精读文件；未跟踪新文件（diagram_quality.py 等）review 工具看不到，需另开子代理审查。
- `svg.py` 元素 label 的旋转抵消 `rotate(-θ, anchor)` 以锚点为旋转中心时，位置跟随符号旋转且文本保持正立——绕自身抵消是正确模式；embedded label 旧硬编码 (47,30) 与定义中心 (50,25) 不一致导致旋转 180° 偏移 (6,−10)。
- 旋转包围盒测试用例几何要先手算验证（首版对角段 (50,50)→(400,400) 实际不穿过矩形 (200,100)-(260,140)，测试失败是用例错误而非实现错误）。
- 显式参数重构会破坏直接调用私有方法的测试（test_k3_schema_repair 用字符串前缀模拟契约），需同步更新测试。
- `multi_edit` 跨文件编辑（semantic_compiler_engine + annotation_layout 混在一起）因目标文件错误整体回滚——**multi_edit 只用于单文件**，跨文件用并行 edit_file。

**适用场景**：大型未提交工作批次接管、绘图质量检查模块几何正确性、前端 node:test 测试环境识别。

（已同步总库 2026-08-06）

## 2026-09-18 · e2e 套件会清库：不能用活的项目库跑验收（P055-PID-Agent）

- 场景：想在本机顺手跑 Playwright 验收新面板，`frontend/e2e/fixtures.ts` 的 `resetDocuments()` 会遍历 `GET /documents` 并逐个 DELETE，目标是"测试数据库"。
- 事实：`playwright.config.ts` 的 webServer 用固定的 8000/4173 且 `reuseExistingServer:false`；本机 8000 被另一个工作区的常驻后端占用，而那个后端连的是**共享的本机 dev 数据库**（35 张真实图纸）。一旦"临时改 baseURL 指向活服务"跑 e2e，就会把用户图纸清空。
- 结论做法：不要在共享/活数据库上跑 e2e；e2e 只在隔离 DB 的 CI 环境执行。本轮因此**未执行** e2e，改为在 Preview 里手工验证同一批 `data-testid`（面板、findings、trace、项目索引、跨图链接）并把结论如实写进 HANDOFF，而不是写成"e2e 通过"。
- 关键经验：验收脚本的破坏性要先读一遍（`resetDocuments`）再决定能不能跑；"我没跑"必须和"我没验证"区分开——手工在活界面点过并截图，与套件绿灯是两种证据，报告里要写清楚是哪一种。

## 2026-09-18 · 嵌套 subcommand 的 `--database` 必须写在子命令之前（P055-PID-Agent）

- 场景：`pid-agent project-index rebuild --database X` 报 `unrecognized arguments`，而 `pid-agent project-index --database X rebuild` 正常。
- 原因：`--database` 注册在父 parser（与既有 `audit` 命令一致），argparse 要求父级可选参数出现在子命令之前。
- 结论做法：沿用现约定不改 CLI 结构；在脚本/文档示例里固定写成 `pid-agent <group> --database <path> <subcommand>`；CI 用默认路径时不涉及。
- 关键经验：给嵌套命令写文档或写脚本时，先在终端实跑一次顺序，别凭直觉拼参数；这类失败出现在**演练脚本**里（而不是单测里），最容易被误判成代码 bug。

## 2026-09-18 · 稳定身份不能由可变 tag 兼任（推翻上一条身份规则）（P055-PID-Agent）

- 场景：M2 首版把 tag 当工程身份（`valve:hv-101`），测试只验证了“element id 变了但 tag 不变 → id 不变”。第二次验收直接指出这不是 Charter 要的稳定身份：**P-101 改名成 P-201 后，它还是不是同一台设备？** 按 tag 派生身份，答案是否。
- 结论做法：`engineering_id` 改为不可变的代理 id（`sha256("kind|anchor")` → `eq_…/vl_…/inst_…/sg_…/ln_…/jn_…/opc_conn_…`），anchor 优先取图纸里**显式声明**的稳定 id（`identity_basis="declared"`），否则取 element handle（`identity_basis="element"`）；tag 降级为可编辑属性（`tag` / `tag_key`），仍保留 tag 寻址能力；声明 id 冲突报 `IR_IDENTITY_COLLISION`，绝不合并。
- 关键经验：**“稳定”是对什么稳定，必须写清楚并可被测试证伪**。只写“element 变化不影响身份”会漏掉真正的考题（属性变化不影响身份）。判断一个身份方案是否合格，用反例问一句：**业务上允许改的那个字段改了以后，它还是同一个东西吗？** 允许改的字段就不能是主键。
- 连锁技巧：改了身份模型就必须同时处理**旧数据**——本项目把 `IR_BUILDER_VERSION` 从 1 升到 2，让旧索引行自动判 stale（而不是新旧图混用），且旧行在查询入口被跳过而非猜测；缺新 id 的老图纸降级为 element 身份而非报错。

## 2026-09-18 · 硬编码列数的 tab 条：加一个 tab 让整页位移，快照红在别处（P055-PID-Agent）

- 场景：M2 给右侧面板加了第 6 个 tab，本地肉眼看着“只是多一格”，但 CI 上 `blank editor dark theme` 快照相对基线**新增**失败，而报告里很容易写成“预期 UI 变化”。
- 根因：`.right-panel-tabs` 写的是 `grid-template-columns: repeat(5, minmax(0, 1fr))`。第 6 个 tab 自动落到**第二行**（条高 39px → 77px），面板内容整体下移 38px；在 960px 高的页面上这就是几百个像素的位移，足以越过 `maxDiffPixelRatio: 0.015`。
- 定位手法（可复用）：① 下载 CI 失败的 Playwright 产物（`*-expected.png` / `*-actual.png` / `*-diff.png`）；② 自己写 PNG 解码脚本做**逐像素 bbox / 行带 / 列带统计**和 ASCII 热力图——不靠肉眼看图也能判断“改动集中在哪个面板”；③ 在活页面里做 DOM A/B：注入旧 CSS 规则，直接量 `strip.getBoundingClientRect().height` 与下方第一个元素的 `top`，证明“换行 → 内容下移”而不是猜。
- 结论做法：列数改成与 tab 数量无关（`grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr)`），并新增 e2e 守卫断言“所有 tab 同一行且不超出 dock 右边界”——把这类回归从“靠像素快照偶然发现”变成“靠断言必然发现”。
- 关键经验：**像素快照是弱信号（阈值 + 渲染器差异），布局断言是强信号**。UI 里任何 `repeat(N, …)` 的 N 都是未来的 bug。

## 2026-09-18 · 视觉基线是 macOS 渲染器生成的，CI（Linux）长期红——不要用本地重生成去"修"（P055-PID-Agent）

- 场景：CI Browser job 长期 34 passed / 10 failed，其中 9 个是 screenshot。追查发现 `frontend/e2e/visual.spec.ts-snapshots/*.png` 最后一次更新在 UI token 化重构（`86710c0`，早于 T0.5/M2），由 macOS Chromium 渲染，而 CI 在 Linux 上渲染：字体度量不同 → 文字密集页面（左栏、右 dock、顶栏）逐像素判定超阈值。
- 判断依据：同一批 PNG 在基线上就红 8 张，且“本地渲染 == 提交的基线”是 0 像素差；CI 里新增失败的那张，diff 分布与本地一致但整体偏大。即：**基线漂移是既有问题，不是本轮引入**。
- 结论做法：**不从 macOS 重生成基线**（那只是把 macOS 字体烧进基线，复现同一个问题）。正确修法是“在 CI 渲染器里重生成基线”（容器/CI job 内 `npm run test:e2e:update`），作为独立任务；本轮只做归因 + 修真实回归，并在报告里写清“哪个是存量、哪个是新增”。
- 关键经验：跨渲染器的截图基线，必须**在同一个渲染器里生成与校验**；报告里写“快照通过/失败”之前先问“基线是谁生成的”。

## 2026-09-18 · 项目没有 @types/node：vite.config.ts 里用 process 会打断 tsc -b（P055-PID-Agent）

- 场景：为了让第二个 checkout 能改端口，`vite.config.ts` 读了 `process.env.PID_AGENT_API_TARGET` / `PID_AGENT_PREVIEW_PORT`，结果 `npm run build`（`tsc -b`）报 TS2591 `Cannot find name 'process'`。
- 原因：前端只装了 `@types/react` / `@types/react-dom`，没有 `@types/node`；`tsconfig.node.json`（`composite: true`）恰好包含 `vite.config.ts`。
- 结论做法：新增最小环境声明文件（`frontend/node-env.d.ts`，只声明 `process.env` 与 `process.cwd()`）并加入 `tsconfig.node.json` 的 `include`，而不是为一个环境变量引入整套 `@types/node`。
- 附加坑：改完 `tsconfig.*.json` 后仍报旧错时，是 `composite` 的 `*.tsbuildinfo` 增量缓存——**先删 `tsconfig.node.tsbuildinfo` / `tsconfig.app.tsbuildinfo` 再重跑**，否则你会以为改动没生效。
- 关键经验：给构建配置加 Node 全局变量前，先确认项目有没有 Node 类型环境；有 `composite` 增量缓存的构建，改配置后要清 buildinfo 再判断。

## 2026-09-19 · M4 工程校验系统五条可复用教训（P055-PID-Agent）

1. **“fail closed”配置意味着不允许“未知精确规则”后门。** 给 profile 里写错的 `rule_id` 留一个
   “先建个占位规则用着”的逃生口，等于让项目以为自己启用了某条规则而其实没有；拼错的规则必须
   直接抛 `profile_unknown_rule`。未知 **adapter 输出** 是另一回事：finding 不许丢，要标
   `registered=false` / `rule_source="unregistered"` 并让 release gate fail closed，绝不能
   伪装成 `built-in`。
2. **fingerprint 必须包含作用域，而不只是身份。** waiver 的 `object_ids`/`element_ids` 就是语义：
   只把 waiver_id/rule/actor/reason/时间纳入指纹，会让“只覆盖 A 设备”和“覆盖全部设备”的两份批准
   看起来是同一个规则包——审阅者从此无法从指纹看出批准范围变了。
3. **parity 测试必须保留“相关性”。** 把 `(code, severity)` 与引用 id 集合**分开**比较多重集，在
   两个 finding 互换了指向对象时仍然会绿。正确做法是每条 finding 一个关联 tuple
   `(code, severity, sorted(object_ids), sorted(element_ids))`；输出顺序则另用独立测试锁定。
4. **存在过期机制时，墙钟就是输入。** 带 `expires_at` 的 waiver 让校验变成时间相关，若结果不绑定
   评估时刻，同一份输入会出现两个结论且无从解释；`granted_at` 更不能在 profile 加载时用
   `now()` 自动生成——那是凭空制造审批证据，还会让同一份文件每次加载指纹都不同。实现：显式
   `as_of/evaluated_at`、拒绝 naive datetime、拒绝 `expires_at <= granted_at`。
5. **可配置阈值的规则必须由阈值“拥有判决权”。** 如果项目能把质量分门槛从 95 改到 97，canonical
   判定就必须用解析后的 97；否则配置只是展示字段，会出现“配置看起来生效、真实门禁仍认 95”的
   假配置——这比不给配置项更危险。

## 2026-09-18 · e2e 端口要可覆盖，且必须在隔离数据库上跑（P055-PID-Agent）

- 场景：本机 8000 端口被另一个工作区的常驻后端占用（连着共享的 35 张真实图纸 dev DB），而 `playwright.config.ts` 的 webServer 固定 8000/4173 + `reuseExistingServer:false`，于是“想跑 e2e”就变成“要么清活库、要么跑不了”。
- 结论做法：把端口改为环境变量可覆盖（`PID_AGENT_E2E_API_PORT` / `PID_AGENT_E2E_PREVIEW_PORT`），`vite.config.ts` 的 preview proxy 读 `PID_AGENT_API_TARGET`，`fixtures.ts` 的直连 API 根地址由同一组变量推导；CI 不传变量即用默认值。数据库仍然由 config 注入到 `test-results/*.db`，所以永远不会碰活库。
- 关键经验：**验收脚本的破坏性要写进它的接口设计里**——只要“目标库/端口”是硬编码的，下一个人就会在错误的库上跑它；让端口和库路径可参数化，是把“别这么做”变成“做不到”的唯一办法。
