# 确定性整理引擎（M3 Deterministic Drafting Engine）

本文件描述 Charter `§15 / §34（Priority 3）/ §48（M3）` 的落地：**layout、routing、
collision、annotation、regional repair、quality gate 达到稳定可重复结果**。

一句话定位：**它不是一个“让图变好看”的启发式，而是一条可复现、可回滚、可解释、只读的
确定性整理流水线**——它产出一份事务，由人（或受治理的 Agent 通道）决定是否落地。

## 1. 为什么需要它

项目里已经有三个“会动几何”的组件：

| 组件 | 职责 | 现状 |
|---|---|---|
| `auto_layout.py` | 拓扑感知排布（rank / 分层 / 正交走线） | 已有，本次接入“锁定集”作为锚点 |
| `annotation_layout.py` | 标签摆放与打分 | 已有，被整理流水线复用 |
| `diagram_quality.py` | 图面规则（斜线 / 微小线段 / 穿设备 / 文字重叠 / 评分） | 已有，是整理引擎的**评分与错误码来源** |

单独跑其中一个都会留下缺口：排布改了位置但管线不跟随；管线绕开了但标签压在符号上；标签
挪开了但走线穿过图例。**M3 增加的是把它们串成一条带统一判据（monotone）与统一门禁（gate）
的确定性流水线**，并且明确“谁都不许改拓扑”。

## 2. 引擎契约（七条）

这七条既是实现约束，也是测试与文档的对照表。

1. **只读（preview-only）**：引擎永不写文档。`preview` 返回一份
   `TransactionRequest`，落地必须走唯一受治理写通道（`POST /documents/{id}/transactions`
   或 Harness 的 `apply_deterministic_drafting`），因此权限、revision 校验、审计、undo
   一个都不少（Charter §7 / P0-2）。
2. **可复现（reproducible）**：所有 pass 在 id 规范序快照上运行，操作按规范序输出；结果
   带 `input_content_hash` / `output_content_hash` / `transaction_digest`。**同样的图纸内容
   永远得到同一个摘要**，与元素存储顺序、运行次数无关。
3. **不改工程连接（connectivity-preserving）**：只产出 `UpdateElementOperation`，且
   patch 永不包含 `source` / `target`；一旦出现即报 `DRAFT_TOPOLOGY_CHANGED` blocker。
4. **锁定优先（lock-honouring）**：锁定元素不被移动、不被重路由、不被改标签；它反而成为
   其余几何的锚点与障碍物。
5. **范围受限（scope-confined）**：`region` / `element_ids` 之外的元素不得改动，越界即报
   `DRAFT_OUT_OF_SCOPE_CHANGE` blocker。
6. **单调（monotone）**：每个阶段只有在**不使任何硬性图面指标变差**时才被接受，否则整阶段
   回滚并记 `DRAFT_STAGE_ROLLED_BACK`；结果里仍有回归则记 `DRAFT_RESULT_REGRESSION`。
   整理可以收拾图面，不能损坏图面。

   比较的**参照点是“上一个已被接受的状态”**，不是整轮开始时的输入：pass 之间本来就互相
   干扰（挪一个设备会作废原先最优的走线），所以“最终比输入好”是不够的——那会允许后面的
   阶段把前面刚赢得的改善吐回去。上面的 `DRAFT_RESULT_REGRESSION`（最终结果 vs 输入）
   是**第二层保险**，不是全部保证。`backend/tests/test_drafting_engine.py` 里有两道回归：
   一道用 5 → 1 → 4 证明 B 阶段必须回滚，一道逐次检查比较参照点只能是最近接受态。
7. **如实（honest）**：修不了的就报出来（悬空连接点、落在连接点上的跨线、锁在图例里的
   设备、无法绑定的端口），绝不猜、绝不删除、绝不静默美化分数。

## 3. 流水线

`DraftingEngine.preview_document` 按固定顺序执行，并重复到不动点（`pipeline_rounds`，默认
3 轮，有限且可复现）：

```text
锁定解析 → 区域排布(首次或被回滚后重试) → 端口感知重路由 → 标签摆放
        → 跨线桥接 → 保留空间驱逐 → 碰撞松弛        （循环到不动点）
```

| 阶段 | 做什么 | 明确不做什么 |
|---|---|---|
| 锁定解析 | 三种来源合成一个冻结集（见 §4） | 不写文档、不改元数据 |
| 区域排布 | 让已有的拓扑排布引擎在这个冻结集下工作；首次被回滚时，可在后续修复后重试 | 成功后不重复排布；`relayout=False` 时完全跳过 |
| 端口感知重路由 | 按端口外法线 / 障碍物 / 跨线约束重新生成正交路径 | 不重绑端口；锁定的管线不动 |
| 标签摆放 | 长文本先按确定性的字符宽度规则换行，再把整块文字作为碰撞对象摆放 | 不删文字；SVG/浏览器/DXF 均保留逐行位置 |
| 跨线桥接 | 每条合法跨线恰好在**次要线**上打一个桥 | 落在连接点上的跨线只报告（`DRAFT_CROSSING_ON_JUNCTION`） |
| 保留空间驱逐 | 把未被锁定的符号/连接节点移出声明保留区 | 锁定的不动，改为 blocker |
| 碰撞松弛 | 一次只分离一对重叠节点，逐次接受 | 不创建/删除拓扑元素 |

为什么需要“重复到不动点”：这些 pass 天然互相影响——碰撞松弛挪动了一个节点，就让刚算好的
最优路径失效。**`settled` 是结果的属性，不是期望**：把上一次结果再喂回引擎，若 `transaction`
为 `None` 即表示已收敛。

## 4. 手动锁定（manual lock）

锁定是**图纸数据**，不是某次调用的参数。三种来源会被合成一个集合，并逐条记录来源：

| 来源 | 载体 | 语义 |
|---|---|---|
| `request.locked_element_ids` | 本次请求 | 一次性的临时冻结 |
| `element.metadata["drafting_lock"]` | 元素元数据 | 工程师在编辑器里钉住的对象，跨会话、跨调用方 |
| `metadata.layout_regions` 中 `kind="lock"` 的区域 | 图纸元数据 | “这块已确认，请绕着它排” |

`DraftingLocks` 会分别回报 `request_element_ids` / `metadata_element_ids` /
`region_element_ids` 及区域标签，`skipped_locked_element_ids` 记录“想动但因锁定而跳过”的
对象。前端的“锁定/解锁”就是一次**普通的受治理事务**（写元数据），因此它同样有 revision
校验、审计记录与 undo。

同一条锁定语义也接进了 `auto_layout`（`_locked_element_ids`）：排布引擎与整理引擎不会对
“什么算锁定”有两种理解。

## 5. 端口、走线与跨线/连接点语义

**端口**：`resolve_ports()` 输出每个可寻址端口的 `direction` / `side` / `outward_normal` /
`medium` / 当前负载（连接的元素与管线）。端口的绝对坐标只有一份实现
（`drafting_geometry.symbol_port_point`），`DocumentService._symbol_port_point` 直接委托到
它——**算出来的点和绑定的点不可能不一致**。绑定到不存在端口的管线不是被静默跳过，而是
`DRAFT_PORT_UNRESOLVED`。

**走线评分**是一个字典序元组，最重的放最前：

```text
(端口契约违背, 障碍物命中, 正交性/微小线段/折点数, 绕行长度)
```

因此引擎不会为了少一个折点而让管线穿过设备。重路由分两类：

* **forced**：本轮的移动改变了符号位置，挂在上面的管线**必须**跟上（与 `reroute_connectors`
  开关无关——“不要顺路整理”不等于“把你刚挪走的管子留在原地”）；
* **opportunistic**：该管线自己的走线质量严格变好时才重排。

**跨线 vs 连接点**：几何相交但工程上不相连的是跨线，需要跨线桥；`junction` 元素是显式
拓扑。桥只打一次、只打次要线（优先级：声明流向优先 → 折点少 → 更短），双桥会被收敛为单桥；
与锁定/范围外管线相关的跨线只报告（`DRAFT_CROSSING_UNBRIDGED_LOCKED`）。悬空连接点报
`DRAFT_JUNCTION_DANGLING`，**引擎永不删除或补接拓扑**（Charter P0-4：连接性是语义，不是样式）。

## 6. 保留空间（legend / 标题栏 / 禁布区）

声明在 `metadata.layout_regions`（`kind` 非 `lock`）的区域是**图纸数据**，因此：

* 走线把它们当障碍物参与评分（不会“先穿过去，再抱怨”）；
* 标签优先不落在里面；
* **未被锁定**的设备/连接节点若已经在里面，会被确定性地移出（`reserved_eviction` 阶段）；
* 被锁定的侵入者留在原处，并在门禁里如实成为 blocker
  （`DRAFT_RESERVED_REGION_OVERLAP`）——这是“工程师的决定 vs 系统的建议”的正确优先级。

## 7. 质量门禁（quality gate）

`DraftingGate.passed` 需要同时满足三件事：

1. 没有 drafting blocker（`DRAFTING_BLOCKER_CODES`，如越界变更、拓扑变更、未桥接跨线、
   保留区重叠、结果回归）；
2. 没有图面规则 error（来自 `diagram_quality` 的 issue，如穿设备、文字重叠、微小线段）；
3. 评分 ≥ `policy.target_score`（默认 95）。

门禁同时回报 `checked_codes`（它到底检查了哪些码）、`blockers`、`drawing_issues` 与
`waived_codes`。**豁免（waiver）不是删除**：被豁免的 finding 仍然出现在报告里，只是不阻断
门禁——项目可以接受某个既有缺陷，但必须看得见它。

CLI 与 CI 直接复用这个判定：`pid-agent drafting report|preview ...` 在门禁失败时退出码 **2**。

## 8. 接口面

| 面 | 入口 | 说明 |
|---|---|---|
| REST | `POST /api/v2/documents/{id}/drafting/report` | 只读测量：端口、跨线、连接点、碰撞、保留区、锁定来源、门禁 |
| REST | `POST /api/v2/documents/{id}/drafting/preview` | 只读：返回可复现事务 + before/after 指标 + 未被修复的 finding + 摘要 |
| MCP | `get_drafting_report` / `preview_deterministic_drafting` | 同上（只读） |
| MCP | `apply_deterministic_drafting` | 输入含可选 `session_id`；经 Harness allow 策略与审计落地，返回 typed `applied + preview + TransactionResult` |
| CLI | `pid-agent drafting report\|preview <document_id>` | `--region` / `--element` / `--lock` / `--no-relayout` / `--target-score` / `--waive` / `--summary` / `--output`；门禁失败退出码 2 |
| Registry | `tool_registry.py` 三个 ToolDefinition | 与 `surface_contract.py` 的 HTTP/MCP 绑定同步登记，未登记即测试失败 |
| 前端 | 右侧「整理」tab（`DraftingPanel.tsx` + `drafting.ts`） | 分析/预览/落地/丢弃/锁定/解锁，展示门禁解释、指标 diff、findings 与摘要 |

两个 REST 路由都登记为 **read**：整理引擎没有私有写路径。这也意味着它能被安全地放进
只读环境（例如 CI 门禁）而不需要任何写权限。

## 9. 可复现性的具体含义

* `canonical_document()` 在任何 pass 之前按 id 排序元素；digest 只对规范投影计算，样式字段
  不参与。
* 操作按 `canonical_operations()` 输出，因此事务的字节级内容与发现顺序无关。
* `DRAFTING_ENGINE_VERSION` 在算法语义变化时必须提升；`transaction_digest` 把引擎版本、
  请求、输入/输出内容哈希与操作一起摘要，因此“同一摘要”= 同一算法 + 同一输入 + 同一结果。
* 版本历史：**v1** 首个确定性整理流水线；**v2** 单调接受判据改为阶段局部（参照最近接受态）；
  **v3** 加入确定性的多行标注与越界指标，并允许首次被回滚的排布在后续修复后重试。
  版本提升意味着同一张图在不同版本下的摘要**不保证相同**，这是刻意的——摘要必须能区分
  不同的排版与接受语义。
* 幂等性有测试：把引擎的输出再喂回引擎，`settled=True` 且 `transaction=None`。

## 10. 老图纸与“不可用元素”的降级契约

真实项目数据库里存在**引用了当前图例库已经不存在图例**的图纸（例：`pressure_transmitter`
不是图例 key，是历史生成器/旧版本留下的）。`DocumentService` 对这类元素会**正当地拒绝**
计算端口坐标，因此整理引擎必须能绕过它们，而不是在某个 pass 中途抛异常。

规则（`unresolvable_element_ids`）：

* 未定义图例的符号，**以及绑定到它的管线**，一起从所有 pass 的候选集中排除；
* 报告里给出一条 `DRAFT_SYMBOL_DEFINITION_MISSING` 警告（它**不**阻断门禁，因为“这张图
  是否合格”属于图面规则与 IR findings 的判断）；
* 锁定来源保持干净：这类元素**不会**被写成“被锁定”，否则锁定取证就在骗人；
* 即便仍有个别元素让某个阶段失败（例如服务端拒绝写入），该阶段也会被跳过、记
  `DRAFT_STAGE_UNAVAILABLE` 并停在**最后一次成功提交**上（每个阶段都在副本上工作，
  只有完成的阶段才提交），而不是让只读请求 500。

也就是说：**一张有历史缺陷的图纸仍然能拿到报告和可复现事务，只是报告会明说哪些部分
它动不了**。这条是真实数据发现的，不是设想：补丁前 24 张非空图纸里有 2 张让 `/drafting/preview`
返回 500。

## 11. 真实数据上的实测（本地活库，只读）

对本地活项目库中 **24 张非空图纸**（元素数 19 → 448）逐个跑 `POST /drafting/preview`：

| 指标 | 结果 |
|---|---|
| HTTP 200 | **24 / 24**（修复前 22 / 24 ，2 张 500） |
| 产出事务 | 17 张 |
| 已收敛（0 操作） | 7 张 |
| 分数提升 | 11 张 |
| 报告的回归 | **0**（单调门禁在真实数据上成立） |
| 写入 | 0（两个路由都是只读） |
| 耗时 | 中位数 ≈ 4.2 s；最慢 ≈ 45 s（448 图元，v1/v2 同量级） |
| 每张图两次运行摘要一致 | **24 / 24**（v1 与 v2 均成立） |

### 11.1 v1 → v2 的实测差异（同一活库快照，两个 git worktree 各跑一遍）

接受语义从“与输入比”改成“与最近接受态比”之后，同一张 448 图元图纸：

| | v1（参照输入） | v2（参照最近接受态） |
|---|---|---|
| 提交的操作数 | 179 | **81** |
| 耗时 | 45.7 s | **40.4 s** |
| 最终回归（vs 输入） | 0 | 0 |
| 仍能拿到的改善 | crossings 7→0、text_connector 27→0、pipe_obstacle 89→64 … | crossings 7→0、text_connector 27→0、text_symbol 29→0、duplicate_label 25→17 |

差额 98 个操作就是旧实现放行过的“相对上一接受态恶化”的阶段。代价要说清楚：
**硬指标之间不再允许此消彼长**，所以冲突图纸上 v2 比 v1 保守（400+ 图元的这张图
`pipe_obstacle_intersections` 不再下降，因为它只能与 crossings 三选一）。这是单调契约要求
的语义，不是性能或质量退化；要让两者兼得，需要让后续 pass **部分接受**（只落地不冲突的
那部分改动），而不是整阶段二选一——这是后续任务，不是 M3 遗留 bug。

两点必须诚实写下：

* **大图性能是已知债务**。`commit()` 每接受一个阶段都要对整张图重新做一次图面质量分析，
  而流水线最多跑 3 轮 × 多个 pass，所以开销随图元数明显上升。448 图元 ≈ 48 s 属于“能用但
  不可接受”。应急手段是 `policy.pipeline_rounds=1`（或 `relayout=false` 只做局部整理）；
  正确修法是把硬性指标做成增量计算/缓存，属于后续任务，不应在下游功能里藏起来。
* **老图纸的“不可用元素”边界**（上节）与**声明式稳定标识缺失**（不同层职责）都会持续出现在
  真实数据里；它们被如实报告，但没有被“修好”——修它们需要上游数据质量或其它里程碑的能力。

## 12. 明确边界（不在 M3 内）

* **不修语义缺陷**：重复位号、错误位号、缺端口的管线可以被**报告**，但引擎不改标签文字、
  不改编号——那属于工程内容，不是排版。
* **不造拓扑**：不新增/删除设备、管线、连接点，不做“自动补一条支路”。
* **不做工程规则校验**：ISA 位号结构、SIS 联锁、cause-and-effect、回路正确性属于
  Charter M4（Engineering Validation System）与 Priority 2 Validator Framework，本引擎只
  消费 `diagram_quality` 的图面规则。
* **不代替人做决定**：锁定元素的侵入、无法绕开的保留区、范围外的跨线都以 finding 形式
  交回给人。
* **不产生声明式稳定标识**：`identity_basis="element"` 的老图纸仍然只有图元级标识；让
  创建/导入层写出 `equipment_id` / `line_id` 等声明标识是**后续层的职责**（M2 已把机制备好，
  边界如实标注，见 `docs/engineering-semantic-graph.md`）。

## 13. 离线验收与回归

* `backend/tests/test_drafting_geometry.py`：几何/端口/跨线/连接点/保留区/摘要、以及
  “未知图例 → 警告 + 不可用集合”的降级契约。
* `backend/tests/test_drafting_engine.py`（27 例）：可复现、幂等、只读、拓扑不变、锁定三来源、
  区域/选择范围、route-only 模式、跨线单桥、悬空连接点、保留区驱逐（**未锁定被移出 / 锁定
  如实上报**）、门禁与豁免、硬性指标单调。
* `backend/tests/test_drafting_api.py` / `test_drafting_cli.py`：REST 与 CLI 面（含退出码），
  并使用真实数据里的同一形状（引用了未知图例的历史图纸）回归“两个只读路由不得 500”。
* 离线质量 Harness 新增 `deterministic_drafting_contract`：在一张**故意脏**的图上验证
  “可复现 + 只读 + 锁定优先 + 单调 + 拓扑不变 + 绕开图例并驱逐侵入者 + 再次运行即收敛”，
  并要求残留项只有引擎**不允许**修的语义缺陷（重复标签），门禁如实拒绝签字。
* 前端 `frontend/tests/drafting.test.ts`（纯函数）与 `frontend/e2e/drafting.spec.ts`（浏览器：
  预览不写、落地推进 revision、锁定是普通事务、API 只读且可复现、过期 revision 409）。

跑一次完整验收：

```bash
source .venv/bin/activate
ruff check backend
python -m pytest backend/tests -q
pid-agent quality-harness
cd frontend && npm test && npm run build && npm run test:e2e
```
