# HANDOFF 历史归档（截至 2026-12-12） — E001-流程图引擎（P055-PID-Agent）

> 本文件由 `HANDOFF.md` 无损原样迁移生成（2026-10-12 至 2026-12-12 全部历史轮次一字未删改）。日常开工无需读取本归档；请按需使用 `rg <关键词> docs/archive/HANDOFF-history-through-2026-12-12.md` 检索。

## 上一状态（2026-12-12 —— 全 Phase 5 已合并 main、已推送，CI 全绿）

- **集成状态**：功能分支 `phase5-raster-reading` 已推送，PR **#97**（https://github.com/yichensunjoe/p055-pid-agent/pull/97）已自动标记 **MERGED**。main 已 fast-forward 至 `339cca2` 并推送，main 代码 CI run **48952853382** 与最终交接 CI **48955090849** 均四 job 全绿；未部署。
- **全阶段交付**：5A 完成 4,500 图/98,250 框/9,005 文件与严格映射/隔离/原子验证；5B 完成严格 packet、几何/OCR、M6 治理、真实 12 epoch MPS 与 900 图预测；5C 完成独立指标、报告和双进程字节复现。
- **终审与门禁**：whole-Phase-5 reviewer agent-50 判定可集成、无 Critical/Important；后端 **2834 passed / 0 failed**、前端 **185**、双 build、浏览器 **88+1**、shared **9/9**、secrets、Ruff、质量 **9/9** 全绿，独立 5,704 项一致性断言及 JSON/Markdown 字节复现通过。
- **真实身份**：best `ff53ecb324e97ce26b638b520e718a2c171b3a5f1a17d839c1ab4c2d96d4dbd7`，bundle `2a82708570cd6e8bc9f4c9df29abcbbda9e9abc24ce7af7607438f934d2a57dc`，detector manifest `9bada19f…d0429e`，synthetic manifest `a688d64b…e3944a`，均经只读复核未变。
- **真实指标与边界**：external mAP 0.1158147859、PIDQA 1472/12800=0.115；synthetic mAP 0.1496446259、Tag OCR F1 0.6282243658、Topology F1 0、PIDQA 2376/40000=0.0594。外部 OCR/topology 与校准继续 not_measured，低分与歧义全部公开，仅作 research baseline，不能冒充工程验收或 M6 Final Acceptance。
- **现场**：最近只读核对为 **173 图 / v17 / integrity ok / FK 0**，全部外部新增有 history/audit，Phase 5 零现场写入，全部保留；未恢复历史计数。
- **下一步**：研究读图质量改进与 deferred minors 后续单独排队；本阶段集成完成，不部署。

## 上一状态（2026-12-11 —— Phase 5A 完成并通过整体终审，待 Owner 选择集成方式）

- **实现**：完成 32 外部类/144 精确图例的显式稳定映射、两类严格源适配、四路隔离、原子混合构建器/CLI/验证器；外部粗类不获 exact key，自研样本保留真实 key。报告写入有 output/source/class-map 保护与原子替换，YOLO 量化前后均验正数/边界。
- **真实交付**：`research_examples/pid-detector-mixed/` 共 **4,500 图 / 98,250 框 / 9,005 文件**，根 manifest `9bada19f…d0429e`、tree aggregate `8026ddeb…f48bf7`；独立审计重算 38,503 源哈希，复玩 9,005 文件逐字节一致，21 overlay + 3 联系表实际目检。最终修复后全部文件字节不变。
- **最终门禁**：专项 **124 passed**；完整后端 **2549 passed / 0 failed**；Ruff、前端 **185**、双 build、浏览器 **88+1**、重建后 shared **9/9**、secrets、质量 **9/9** 全通过。临时前端链接/构建/浏览器产物已清理。
- **审查**：五个任务均独立批准；最终 whole-branch review 的两项 Important 以 RED→GREEN 修复并通过唯一 scoped re-review，无遗留 Critical/Important。COCO `file_name` 直接变异测试和历史 visual-status 文案两个 Minor 经 reviewer 裁定可延期，仍公开保留。
- **现场**：只读前后为 **168 图 / v17 / integrity ok / FK 0**；相对 148 的全部外部 Agent 新增均有 history/audit，Phase 5 零现场写入，未删除或修改任何文档。
- **交付位置**：分支 `phase5a-pid-detector-dataset`，工作树 `.freebuff/worktrees/phase5a-pid-detector-dataset`，基线 `dd00dcb`；实现和报告均未提交，未推送/部署。计划、报告、SDD 账本和审查包全部保留。
- **下一步**：Owner 选择本地合并 main、推送并创建 PR，或保留现状；未获明确选择不执行集成。Phase 5B/5C、训练/mAP/F1/PIDQA 和 M6 Final Acceptance 不在本次完成范围。

## 上一状态（2026-12-11 —— Phase 4C 自研五模态 P&ID 语料工厂完成）

- **交付**：`backend/agentcad/multimodal_pid_corpus.py` 与 `scripts/generate_multimodal_pid_corpus.py` 生成 500 张五模态语料；最终 Document 实际覆盖 **144/144** 图例，10 族各 50、train/val/test **250/150/100**，每图 6–14 实体、34–50 QA。`semantic/spec.json` 同时保存 `intent_spec` 与最终 Document；OPC 有真实对端，覆盖对象为合法短链，不陈列孤立设备。
- **审查**：独立 reviewer 初报 **4 Critical + 6 Important + 2 Minor**，val/test 重复、最终语义/覆盖、伪工艺附件、QA schema/digest、YOLO/COCO、源 PNG、真实 DPI、seed、原子恢复与 hermetic CI 全部 RED→GREEN 关闭；两项 Minor 延期记录。
- **全量证据**：两套语料各 **3.5 GiB、37,000 文件、9,000 PNG、4,000 变体投影**，独立审计一致；根清单及全目录逐字节一致，SHA-256 `a688d64b3e42d7301de32a84fed86d0133cbb83c5e99e8aba9f62c1624e3944a`；10 个抽样共 750 文件一致，10 族 × 8 变体 overlay 已目检。报告 `reports/multimodal-pid-corpus-summary.{md,json}`。
- **已验证**：后端全量 **2425 passed / 0 failed**；前端 185、双 build、浏览器 **88+1**、shared **9/9**、secrets、Ruff、质量 **9/9**、M5 dev **24/24**、acceptance **72/72**、scale **5/5**、coverage/readiness 通过；CPython 3.11.15 独立复算冻结身份。
- **现场与边界**：现场库 **schema v17、integrity ok、148 图、外键问题 0**，未写现场数据。生成目录、staging、恢复记录和 backup 均 git-ignored；合成研发语料不冒充人工 gold、校准证据或 M6 Final Acceptance。
- **交付状态**：实现 `f63405f` 已快进合入并推送 `origin/main`，CI run `48698278866` **4/4 全绿**。备份 `data/backups/pid-agent-pre-phase4c-20261211-100952.pidbak`（原生格式与 SQLite payload 均验证）后部署，PID `90831`；健康、148 图、v17、integrity ok、历史 SVG 哈希一致。Phase 4C 已收口，不提前进入 Phase 5 实施。

## 上一状态（2026-12-10 —— S2/S6 清零与 Phase 4A 可审查工程先验库完成）

- **S2/S6**：S2 以唯一联合端口分配 + 简单 SCC 真实边排序解决；S6 同设备不同端口交叉在检测、质量、材料化与 SVG 全链修复。冻结 S1–S6 **35/35 需求、107/107 QA、zero-touch 6/6、首稿 4/4、manual ops 0**。
- **Phase 4A**：版本化五类工程先验带指纹、显式触发、edit 限定 delta/点名宿主；`kind="prior"` 记录来源。CLI 只读蒸馏仅产 `candidate_draft`，禁止覆盖输入 SQLite；OPC 核验真实对端 Document/revision/反向连接并写入本地属性，原 `materialize_canonical_layout` 冻结签名不变。
- **审查**：独立 reviewer 初报 **1 Critical + 5 Important**（S2/S6 无问题），全部 RED→GREEN 关闭；两项 Minor 延期：独立审批状态核验与额外覆盖增强，未混入本轮。
- **验证**：后端全量 **2333 passed / 0 failed**；前端 185、production/E2E build、浏览器 **88+1**、shared **9/9**、secrets、Ruff、diff-check 通过；质量门 **9/9**、M5 dev **24/24**、acceptance **72/72**、scale **5/5**、冻结身份复算通过。
- **现场与边界**：真实泵模板与 OPC 提交、三格式读回、undo/redo 通过；现场库 **schema v17、integrity ok、148 图**，未写现场数据。
- **交付状态**：`6636770` 与基线补充 `1462301` 已推送 `origin/main`；CI run `48490972320` **4/4 全绿**。现场库备份 `data/backups/pid-agent-pre-phase4a-20261210.db` 后已重启部署，PID `35164`，健康、148 图与历史 SVG 复核通过。下一阶段为 **Phase 4B：矢量 SVG 的 M6 治理化摄取**。

## 上一状态（2026-12-04 —— Phase 3 PIDQA 生成→独立读回→问答核验→有界局部修复完成）

- **前置加固**：4 项 P1 与审查追加边界以独立提交 `1099af9` 推送，CI run `47117567378` **4/4 全绿**；DEXPI 九样本 231 候选、42 个可映射 symbol，目标全部 r0，现场保持 148 图。
- **3A 确定性出题**：`pidqa_verifier.py` 从 EngineeringGraph + Document 生成四类 PIDQA 题和精确 Ground-Truth，零 LLM、双进程字节一致；隐藏/重名/多路径保持保守，语义 digest 排除几何、路由与文字换行但捕获真实工程变化。
- **3B 双层读回**：`readback_verifier.py` 只解析真实 SVG/PDF/DXF，覆盖文本/拓扑/介质与 PDF 栅格、DXF audit；`visual_readback_judge.py` 仅发送 PNG + 无答案题面。VisualClarityFinding 在类型层锁死工程写与审批权限，未调用真实 VLM。
- **3C 有界修复**：`RepairOrchestrator.run_visual_repairs` 复用局部 DraftingEngine，最多两轮；每轮 shadow 验证 digest 不变、质量不降且独立 finding 减少后才走既有事务。文字裁切/重叠/跨线负例均检出并修复归零、digest 不变。
- **真实基准**：`reports/readback-qa-baseline.json` 双跑字节一致，S1–S6 **78/78 QA**、zero-touch **4/6**、manual ops **2**；S2 为明确端口歧义，S6 保留一个跨线余项，未粉饰成全场景零微调。A6/model acceptance 增加三项指标且 accepted 门槛不变。
- **验证**：最终后端全量 **2294 passed / 0 failed**；Ruff、质量 9/9、M5 dev/72-case/scale/coverage、前端 185、双 build、浏览器 88+1、shared 9、secrets、冻结身份均通过；现场 148 图 integrity ok。
- **审查**：3A/3B/3C 多轮独立 reviewer 终审无 Critical/Important；所有实质问题均以 RED→GREEN 回归闭合。
- **交付状态**：Phase 3 实现 `3185311` + 字体无关测试修复 `209e3de` 已推送；最终 CI run `47157924583` **4/4 全绿**。停在 Phase 3，待 Owner 确认再进 Phase 4。

## 上一状态（2026-12-03 —— Phase 2 Clean-Room DEXPI/Proteus XML 双向互操作完成）

- **导出**：`dexpi_mapping.py` + `dexpi_export.py` 按公开 DEXPI/Proteus 词汇 Clean-Room 生成 PlantModel/PlantInformation/Equipment/PipingComponent/ProcessInstrumentationFunction/PipingNetworkSegment/OffPageConnector；同文档双进程 byte-for-byte 一致，readback 核对对象/位号/符号键/连接端点；未知图例显式 Custom* + provenance，不静默丢弃。
- **只读面**：`GET /api/v2/documents/{id}/export.dexpi.xml` 返回 revision + SHA-256；MCP `export_document` 增加 `dexpi_xml`，与 REST 字节一致，均零工程写入。
- **M6 摄取**：`m6_dexpi_adapter.py` 将真实 XML 解析为 pinned source + m6reg 区域 + proposed 候选，全部走既有 `file_semantic_candidates` 单事务；支持标准 Connection FromID/ToID 与自有 GenericAttributes；unknown class、缺端点、无符号键仪表均 fail-closed 为 unresolved。payload 与 source SHA 强绑定；UTF-8/UTF-16 DTD/ENTITY 全部拒绝；confirm→compile→apply→revert 与审计链通过。
- **真实样例**：`scripts/eval_dexpi_roundtrip.py` 在临时库评测 9 份公开 DEXPI XML，报告 `reports/dexpi-roundtrip-eval.json` 连续两次运行字节一致；真实文件 SHA 可复算，目标库始终 r0。保守映射下只确认可证明的设备，未宣称全拓扑重建；未确认端点保持 unresolved。
- **审查**：独立 agent-5 初审 4 项 Important（报告哈希、UTF-16 DTD 绕过、反向映射猜测、pin/payload 脱钩）已全部修复并复核无 Critical/Important；未复制 openpidl/LGPL 代码。
- **验证**：DEXPI/M6 专项 11 passed；最终后端全量 **2236 passed / 0 failed**；ruff 通过；前端 **185 passed** 与 production/E2E build；隔离 E2E **88 passed + 1 skipped**；现场服务 DEXPI 导出 200，文档 148 张（较 Phase 0 多 1 张 2026-11-30 真实 DSH「方案 PFD-A03-B」制图，非本轮写入，未删除）。
- **下一步**：提交推送并确认 GitHub Actions 4/4；停在 Phase 2，待 Owner 确认再进入 Phase 3（PIDQA 式生成→读回→问答核验→定向修复闭环）。

## 上一状态（2026-11-30 —— Phase 1B-2 宏观布局走廊、G4、自动分幅完成；LAYOUT_RULES_VERSION=/7）

- **功能带与并行机组**：新增 `layout_bands.py`，泄放/回流顶部带、自由仪表带、主工艺脊柱、公用工程/排液带；共享同源/同目标汇管的同类 A/B 设备做同 x 垂直等距对称。hosted 与带工艺连接的仪表不被搬离宿主/工艺链，主链 flatten 不触碰任何仪表；重叠分阶段回退，不产生节点重叠图。
- **G4 路由**：普通候选失败时，仅 relief/vent/flare/recycle 或几何逆序边可使用顶部正交走廊；多连接按 corridor_index 分层，避免共 y 叠线；普通连接仍 fail-closed。无穿越设备、无伪 T-junction，恒真正交断言已验证。
- **自动分幅**：新增 `sheet_pagination.py` 只读密度评估，按 rank 确定性均衡切分并生成对称 `OPC-...-OUT/IN` 配对；不直接写工程模型，后续可接 Agent/preview。
- **兼容**：`LAYOUT_RULES_VERSION` 从 /6 升 /7，digest 结构未动；replace 局部修复、inline 多段、A3/A2、比例审计均保持；独立复核 agent-4 无阻断，C1/C2/I1/I2/I3 全部闭合，step-2 原断言未改。
- **验证**：最终后端全量 **2225 passed / 0 failed**；ruff 通过；前端 **185 passed** 与 production/E2E build；隔离 E2E **88 passed + 1 skipped**；并行泵组真实 SVG/PDF/DXF readback 通过；现场库精确 **147 图**。
- **下一步**：提交推送并确认 GitHub Actions 4/4；停在 Phase 1B-2，待 Owner 确认再进入 Phase 2（Clean-Room DEXPI/Proteus XML 双向互操作）。

## 上一状态（2026-11-30 —— Phase 1B-1 局部标注重定位、inline 多段、统一工程图幅与比例审计完成）

- **局部 replace**：仅在真实碰撞时重定位被替换符号的标注（8 方位 + 短引线），无碰撞保持原操作序列；virtual label override 已被质量测量与 SVG 渲染共同遵守，未涉及对象逐项不变，replace 场景零 ANNOTATION_OVERLAP 且质量分 ≥98。
- **inline 多段**：`_insert_inline_symbol` 支持严格正交 L/Z/U 折线，最长且无碰撞段优先、段序/旋转序决胜；拐点、流向、介质、管径、样式、系统、图层与 main_route_id 全保留；斜线/过短/锁定/碰撞 fail-closed 零写入；旧单段兼容，undo/redo 与审计链通过。
- **图幅**：新增 `engineering_sheet_composer.py`，A3/A2 图框、A-D/1-6 分区、右下标题栏；legacy DSH 输出不变，`agent_drawing_sheet.py` 仅为薄封装；宽度统一 `annotation_text_width`；A3/A2 纵横向溢出 fail-closed；签审默认空，非空必须绑定真实 approved/consumed ToolApproval 且批准人一致，verified.svg 审计重建包含 paper_size/title_block。
- **比例审计**：`symbol_proportion_audit.py` 只读输出离群项与 migration_required；目录字节、geometry digest 与现场 147 图均不变，未原地改几何。
- **验证**：相关回归与独立审查 3 项 Important 全部闭合；最终后端全量 **2213 passed / 0 failed**；ruff 通过；前端 **185 passed** 与 production/E2E build；隔离 E2E **88 passed + 1 skipped**；DSH 16/16；A3 SVG/PDF/DXF 真实 readback 通过；现场库精确 **147 图**。
- **下一步**：提交并推送 Phase 1B-1、确认 GitHub Actions 4/4 后停在 Phase 1B-1，待 Owner 确认再进 Phase 1B-2（宏观布局走廊、G4 泄放、并行机组、自动分幅，另需按契约升版）。

## 上一状态（2026-11-29 —— Phase 1A Clean-Room ISA-5.1 与工艺工程校验规则包完成）

- **Phase 0 与收尾**：Phase 0 最终推送 `32bfa77`；测试现场库隔离 `4a444b9`、4 张 Linux 视觉基线 `842748b`、Kimi CLI 单测 hermetic 修复 `159d38d` 已分别推送，远端 CI run `46272614424` **4/4 全绿**。
- **新规则**：`process-engineering` 新增 7 条规则（ISA 位号、回路测量变量一致性、容器压力测点、容器泄放保护、泵出口止回阀、止回阀三层方向冲突、管线号格式）。实现为 `process_validation.py` 纯函数，全部 Clean-Room，未复制 openpidl/LGPL 源码。
- **M4 兼容**：既有 38 条规则默认 severity 与冻结 JSON 未改；7 条规则显式登记 `DECLARATION_EXTENSIONS`；新 validator 不进入冻结 built-in required validators；fixture 投影保持历史结论。profile 可升降 severity、配置 ISA/管线号正则，waiver 只标注不删除 finding。
- **四面契约**：REST/MCP/CLI 共用 canonical validation engine，既有全量 payload 等价测试增加 process-engineering 断言；REST/MCP `inspect_validation_profile` 自动展示 7 条规则、pattern 与规则包指纹；UI 继续只消费 REST。
- **验证**：专项 **21 passed**（含真实符号三角形尖端负例）；M4/validation 相关 **116 passed**；quality-harness **8/8**；最终后端全量 **2194 passed / 0 failed**；ruff 通过；前端 **185 passed** 与双 build；隔离 E2E **88 passed + 1 skipped**；现场库精确 **147 图**。独立审查的第三层方向校验问题已修复：规则现读取止回阀 closed triangle 真实尖端与 outlet 端口向量，不再复述 connector 声明。
- **下一步**：提交并推送 Phase 1A；停在 Phase 1A，待 Owner 确认后进入 Phase 1B（确定性制图最后一公里与统一工程图幅）。

## 上一状态（2026-11-29 —— Phase 0 项目区治理与单一 main 收口完成，已推送 origin/main@7247a0a）

- **唯一真相源**：`E001-流程图引擎` 已是唯一 main 工作树；`E001-流程图引擎-main/-m7-nl-remediation/-q1r` 与 4 个 prunable worktree 已移除，48 个非 main 本地分支已删除；archive tag `archive/m7-semantic-first-synthesis-20261129`、`archive/r51-handoff-20261129` 保留旧历史。
- **成果并入**：m7-nl-remediation 的 A0–D5/Kimi C6 分三笔提交并合并；DSH `13a73ab`+`e9e2966` 已移植为 `3295349`（含 agent_drawing/sheet、draw-spec、drawing-guide、verified.svg）；26+ 份历史报告、AI-first 文档、外部语料调研与总实施方案已并入 `bb7683c`。未带入退役 OpenCAD 代码。
- **数据与迁移**：原 147 图库已备份至 `data/backups/pid-agent-pre-main-v11-20261129.db`；备份副本离线 v11→v17 演练通过（147 docs、integrity ok、FK 0、registry 147），现场原库随后由服务自动升级至 v17。
- **验收**：ruff 通过；后端全量 **2171 passed / 0 failed**；前端 **185 passed** 与 production/E2E build 通过；隔离 8011/4174 Playwright **88 passed + 1 skipped**；DSH 测试 15/15。首跑 3 个失败由陈旧 pyc 与旧 SDD key 文本导致，清理后全量复跑全绿。
- **现场**：8000 服务已重启；v17、integrity ok、147 图；`drawing-guide` 返回 `e001-flow-drawing/2`；历史图 `doc_c96c0521fa91` SVG 导出 200 且 XML 有效。两张测试 Grid 残留已按 expected_revision=0 受控删除。
- **下一步**：Phase 0 已全部验收并 push（本地与 origin/main 均为 `7247a0a`）；待 Owner 确认再进入 Phase 1A，严禁提前启动 Phase 1–5。

## 2026-11-29 · 外部 P&ID 语料下载与 CAD-AI 版图调研

- Owner 要求：批量下载 P&ID 图纸教引擎读图 + 评估 ArchCAD 等 GitHub 项目对「harness 直出工程级 CAD」的帮助。全程调研用 agent-reach（gh/HF API/Jina），报告在 `reports/external-pid-corpus-cad-ai-landscape.md`。
- 语料落 `research_examples/external-pid-corpus/`（M6 治理：第三方原料不进 golden corpus）：Wikimedia 85 文件（含 SVG 矢量，LICENSES.tsv 逐文件记许可证）、PIDQA（CC0，6.4 万问答）、digitize-pid-yolo（500 张合成扫描图+YOLO 标注，git 通道）；openpidl/Programmatic_PID 作参考实现克隆。
- gdown 拉 Google Drive 目录两次失败（目录树遍历极慢且静默 0 落盘）——教训已记 REUSE_AND_PITFALL_LOG；数据改走 GitHub 镜像通道。
- 评估结论：ArchCAD 数据集 gated+CC-BY-NC+建筑域→只能借鉴方法（五模态对齐/DPSS）；最有移植价值的是 openpidl（ISA 5.1 校验清单对拍 + DEXPI 导出）；text-to-CAD 明星项目全是机械 3D，代码不可搬但「契约驱动」理念与 Charter 一致。建议动作 5 条见报告 §4。

## 2026-11-21 · 完整流程图标注与预检

- 外部制图现行指南为 `e001-flow-drawing/2`。设备名、短编号、实际端口、管线说明和 OPC 对端须齐备。仪表须通过真实端口连到设备或管线。图纸由 E001 排布图名、名称、图例、接口及对应管线的说明。
- 试画只在内存预检。在已有工艺文件、审核和校签规则下核验同一张新图，既有 v1 原始 SVG 仍可按旧版导出，隔离复验字节一致。
- 合成图验证 4 根真实线，其中测点接到三通支路。E001 画布、原尺寸 Chrome 检查和 DSH 送审通过。已在现场零租约时启用；当时 116 张原图及图纸库核对一致。

## 2026-11-20 · 外部 Agent 制图与端口直连

- E001 提供唯一的[外部 Agent 制图指南](docs/agent-drawing-guide.md)。结构化入口核对 OPC、符号和端口关系，使用确定性布局和走线，并按指定版次核验后导出。
- 新入口先按真实端口配齐可直连的单链，再走正交路由。以入口 OPC、罐体和出口 OPC 的合成图验证，两个连接均为两个端点且共用同一水平线。
- E001 已在现场通过 DSH 启动入口重新加载。合成检查通过，51 张现有图纸及 SQLite 逻辑内容一致。DSH 端独立校核照常排队，A03 保持原断点。
- 后端 1579 项通过，旧工作记录的凭据扫描仍有一处报错。前端构建、隔离浏览器画布和 E001 → DSH 交图验证通过。后续仍由设计人员和独立 QC 核对真实工程内容。

## 2026-11-19 · DSH 制图启动入口修复

DSH 自动启动使用本目录的 `.venv/bin/pid-agent`。旧入口的解释器与可编辑源码映射都指向已失效的 P055 路径。使用本目录 Python 重新安装 `pid-agent` 可编辑包，实际加载 `backend/agentcad`，其余依赖版本一致。用 DSH 的同一启动入口在临时端口和 SQLite 中验证文档列表、合成图纸创建和 SVG 导出，均成功。冒烟进程已退出。

## 上一状态（2026-11-20 —— 当前本地仪表语义下 Kimi C6 复验完成，C7 待真实工程试点）

- **当前正式资格**：K2.8 Preview 使用 `kimi-for-coding`、`thinking_level=max`，通过受管 Kimi CLI 在当前引擎语义下完成真实最小 completion 与全部规划/重规划；最终报告 `reports/model-matrix-kimi-k28-preview.json` 为 **18/18、repetitions=3、failed=0、blocked=0、pass_rate=1、convergence_rate=1、accepted=true**。三个复杂整图均经 1 次重规划通过，图面 **98/97/97** 且质量问题为 0。
- **用户修正已固化**：`instrument_tap` 固定输出本地 PI/TI/FI 指示仪，显式 pressure/temperature/flow transmitter 会按测量类型归一化，不能产生右侧信号线或悬空 signal 端口；`V101/V102` 确认为模型选择的 `separator_vessel`（立式分离/缓冲容器），不是阀门。修正图在 `reports/kimi-k28-complex-local-instruments/`，47 图元、拓扑通过、图面 97.5、质量问题为 0，PNG 已实际打开核对。
- **矩阵闭环修复**：结果断言先在内存 staging 上验证，通过后才写 revision；事务合法但拓扑/图面断言失败会返回 `topology_assertion_failed / drafting_quality_assertion_failed` 并继续消耗有界 replan。provider 瞬时故障默认有 1 次有界重试，不计入模型 replan。
- **历史证据**：首轮 15/18、旧语义 18/18、结果断言缺口 17/18、provider 瞬时 blocked 的报告均单独保留；当前报告只代表当前语义，不回改历史结论。
- **回归**：完整后端 **2156 passed，5 warnings**；前端 **185 passed**、production/E2E build、浏览器 **88 passed + 1 skipped**、shared **9/9**、secrets、ruff 与 `git diff --check` 均通过。局部 `replace` 第 3 轮仍有 ANNOTATION_OVERLAP、94 分非阻断警告。
- **下一步与边界**：C7 仍需真实工程师、真实项目、外部意见闭环和 Owner 人工批准；整体 AI-first 目标不自行恢复。继续未提交工作区，未 commit/merge/push/deploy。

## 上一状态（2026-11-15 —— 紧凑阀体比例修复与完整回归完成）

- **用户复核成立**：先前所有部件都按最长边 120 单位归一化，调节阀被放大到与吸附床、过滤器同宽。这是图例尺寸策略错误，不能用预览缩放掩盖。
- **原生比例修复**：气路目录升级为 `2026.11-B`，主要设备最长边 120，阀体最长边 60；矢量形状、宽高、圆弧和端口同步缩放。6Q1C15 实际尺寸 **60.002 × 41.2539**，约设备半宽，保留 0.002 曲线边界余量，其他设备尺寸不变。
- **真实出图**：同一原句、真实 TypeSafe `jev-1.14.0`、隔离数据库与本地测试审批生成 **`doc_4187724d9178` r1**。四个阀均为紧凑尺寸，完整设备名、滞留盘管、PT、DN50 保留；8 条主管段为直线，另一条内部接点折线，未改变正确拓扑。PNG 已目检，中文与标注无重叠。
- **证据**：`.freebuff/compact-pid-acceptance/` 保存输入、预览、提交、文档、SVG、PNG、工程报表、图例质量门和 `run-summary.json`。预览为 `http://127.0.0.1:4176/`（后端 8031）。
- **回归现状**：最终完整后端 **2144 passed，0 failed**；紧凑尺寸与布局关联 **202 passed**；前端 **185 passed**、production build 通过；真实浏览器 **88 passed + 1 conditional skip**、shared **9/9**、secrets 通过；图例质量门 **9/9，144 个可见图例**；ruff 与 `git diff --check` 通过。
- **边界**：未知介质、管线号和其他管径仍保留警告；紧凑比例是当前气路图例规则，不冒充全行业统一尺寸。未提交、未部署、未恢复整体 AI-first 目标。

## 上一状态（2026-11-15 —— 原生 P&ID 出图修复与真实局部验收完成）

- **原生名称与图例**：布局和材料化共用 `engineering_label_text`，按完整 `name + tag` 测量，不再先摆位号再换文字。气路目录为 **59 类**：46 类命名设备、9 类原始块、3 类完整装配及 1 个源压力圆语义派生；选择别名恢复规范设备名，重复展开使用确定性唯一 `GEN-` 位号，不冒充原图正式位号。
- **源拓扑与真实附件**：`gas_system_topology.json` 只按精确 symbol key 对展开已审查局部关系，含源 SHA、实际端口与句柄。氧捕集床与粒子过滤器之间补入滞留盘管，四个 6Q1C15 阀全部保留；缓冲罐 `tap_pt` 到压力变送器 `process` 是实际连接，不是孤立圆圈。
- **路由与标注**：`deterministic-layout-rules/6` 复用端口外法线质量检查，连续无分支工艺链先对齐再选最简正交路径，不能用 direct-L 穿越设备或违反进出线方向。顶部取压附件靠近宿主。文字被设备、管线或其他文字挡住时均尝试下方/侧方/上方；DN 是绑定连接器的独立文字，缺失可见标注即拒绝。
- **真实自然语言结果**：同一原句、真实 TypeSafe `jev-1.14.0`、隔离数据库和本地测试审批生成 **`doc_480af737d22f` r1**，共 33 图元：11 设备、9 条工艺连接、1 条取压连接、12 个文字对象。9 项原始需求全部 fulfilled；8 条主连接为直线，另一条为单折 L，PT 为短直线，DN50 可见且绑定实际管段。
- **事务链修复**：需求账本按最终图查找原始设备间真实路径并记录展开连接 ID，不再把补全后的连接误报未兑现。材料化与 writer 对约 `1e-13` 的端口浮点残差采用同一 `1e-9` 判定，消除重复端点；失败文档保持 r0，审批不重放。
- **验收现场**：`.freebuff/native-pid-acceptance/` 保存 `input/prepare/apply/document/drawing.svg/drawing-1x.png/engineering-report/run-summary/nl-source`。SVG 与中文 PNG 已目检，无文字重叠；PNG 使用本机 PingFang 回退，PDF 共用字体规则。最终页面为 `http://127.0.0.1:4176/`（后端 8031）。
- **工程边界**：报表保留 9 条未知管径、9 条未知介质、10 条未知管线号及 2 个局部边界端口 warning。只有 DN50 有文字证据，其他属性未编造；局部验收不等于全行业标准、完整模型矩阵、外部工程师试点或 IFC/AFC 批准。
- **已完成的回归**：最终代码完整后端 **2142 passed，0 failed**；前端 **185 passed** 且 production build 通过；真实浏览器 **88 passed + 1 conditional skip**；shared **9/9**；secrets 通过；图例质量门 **9/9，144 个可见图例**。ruff、production/E2E build 和 `git diff --check` 通过。
- **工作区与目标边界**：继续 `m7-nl-remediation@8429ab0` 及既有未提交修改，未 commit/merge/push/deploy，未改冻结 benchmark/历史 DI-1 证据。完整 provider 矩阵、Linux/远端 CI 和人工正式批准未做；AI-first 整体目标仍不自行恢复。

## 上一状态（2026-11-15 —— 自然语言技术实跑完成，工程复核未通过）

- **工程复核结论**：用户指出设备名称与管线组织不对，复核成立。`doc_4ebc2e7693d8` 的 5 个设备 `label` 全为空，仅有本次生成的位号；每条连接均两次转向。原图同段有设备间阀门、PT、DN50 和水平主管线，且氧捕集床与粒子过滤器之间有滞留盘管。该图只能作为技术小样，不能按原图工程复现验收。
- **必须修正的输入与验收**：氧捕集床之后应接滞留盘管再接粒子过滤器；完整设备名称和位号都要保留。主流向应简洁，直角转折只在必要接管/分支/避障/跨页时采用，不能为了 100 分删掉关键内容。`run-summary.json` 已补记 `rejected_engineering_semantics`，不再将技术通过等同于工程正确。
- **真实自然语言试跑已完成**：使用真实 TypeSafe 最小检查与页面生成，模型返回 `jev-1.14.0`。隔离文档 `doc_4ebc2e7693d8` 为 r1，含 5 台专用设备、4 条真实端口连接和 5 个独立标签，共 14 个图元；不是 mock 或手写图纸。
- **自然语言修正过程**：首次 `missing_selector`、第二次缓冲罐 `selector_no_match` 均保持 r0；最终按真实端口 ID 连接，预览 5 设备/4 连接、需求已兑现 9、待确认 0，再经本地测试审批写入。
- **质量与边界**：图面检查 100 分、0 阻断，导出 SVG 目检无文字重叠；工程检查仍有 14 条 warning（4 管线号、4 管径、4 介质、2 个边界端口未连接），不冒充正式工程批准或完整施工图。
- **现场与证据**：`.freebuff/dwg-natural-language/` 保存最终自然语言、文档、SVG、drafting report、validation 和 run-summary。8027/4175 已在后台时限到时停止，文件仍可复核；没有改动旧图库、未提交/部署，密钥未写入请求或日志。AI-first 整体目标仍不自行恢复。

- **气路图例任务已完成**：`backend/agentcad/data/gas_system_symbols.json` 新增 58 类可复用图例：46 类命名设备、9 类实际使用原始块、3 类完整未封块阀门装配；不是整张 CAD 导入。每项含源 SHA、实体句柄、归一化规则与端口证据，标签/位号不嵌入图例。
- **AI 选型保护**：专用图例通过 `metadata.match_terms` 精确选择；通用“塔、缓冲罐、仪表”等不再被专用图例抢占，原通用候选池和缺失回执保持不变。没有隐式别名或猜测迁移。
- **共享几何修复**：修正 `symbol_paths.py` 圆弧圆心 Y 项符号，采样与包围盒两处一致；真实风机大圆弧、四组方向/大小弧、全图例边界和 SVG/DXF readback 已验收。
- **最终验证**：后端 2125、前端 185、完整浏览器 88+1、shared 9/9、图例质量门 9/9（143 个可见图例）通过；ruff、production/E2E build、secrets 和 diff-check 通过。未更新视觉基线，未运行 Linux/远端 CI，未调用真实 provider。
- **来源边界与下一步**：原图 128 个不可读 hatch 边界、7 个图案 hatch、104 个旋转文字限制已在文档保留；`source_boundary` 不冒充工程拓扑。后续做用户实际图面验收；AI-first 的 C6/C7 外部资格/人工试点仍按 blocked 状态等待，不自行恢复目标。
- **既有工作区与基线**：当前为 `m7-nl-remediation@8429ab0`，基于 `origin/main@c469c0f` 的 8 个既有修复提交，另有全部未提交的 A2、A6、治理与布局改动。未 commit/merge/push/deploy；后端命令使用 `PYTHONPATH=backend`，运行时导入已确认位于本工作树。
- **C6 离线预检已完成**：模型矩阵 CLI 可用，关联 8 项测试通过。旧 DeepSeek 报告只有 15 个局部场景且缺 typed `minimum_completion`，当前 `ModelMatrixReport` 校验失败，不能作为当前 18 场景正式资格；不得离线补写字段。本次应用户明确要求已做真实 TypeSafe 最小检查和局部生成，完整模型矩阵与正式资格仍未完成。
- **对账失败账本补齐**：postcommit reconciliation failure 不再清空需求证据；优先保留 exact approved intent 的 requirements，否则读取失败回执中的合法账本。需求状态与对象证据仍显示在警告旁，committed revision 与语义源同步行为不变。
- **换行空白规范化回归已补齐**：现有换行器已在测量前折叠 tabs、连续空格与 NBSP，并清理首尾空白；新增字符级宽度与幂等测试证明无需修改生产实现，后端全量 2108 通过。此前 defer 的空白测试债已关闭，布局规则未变。
- **D5 长任务进度与恢复已完成**：自然语言生成显示服务端有效超时，支持停止等待并按请求代际丢弃迟到结果，revision 不变。普通 Agent/模型探测停止、真实 completion 状态、失败零写入与提交中断精确回读均有回归。停止不冒充服务端撤销，写入中断不盲目重试。
- **D4 选中语言修改与手动微调已完成**：新增真实浏览器验收，证明选中设备与直连管线进入语言规划范围，未选设备不变，精确审批后写入并可撤销；属性批量修正、局部拖动、路由微调、锁与分组沿用现有事务。没有新增生产代码、第二套工具栏或撤销栈。
- **D3 检查点与治理边界已完成**：历史面板新增“创建检查点”，以低层 `checkpoint` 操作复用同一事务、revision、历史、审计与 undo/redo，不新增存储或第二撤销栈。纯 checkpoint 保留当前 NL 语义源，ghost 预览零几何变化；检查点创建、后续编辑恢复、redo 与语义源保留均先 RED 后 GREEN。精确审批、工程变更确认及 agent 不得自行 Approved/IFC/AFC 的既有回归通过。
- **D1 自然语言默认主工作区已完成**：右栏默认打开 Agent；自然语言出图/改图、需求账本、歧义回执、审批、质量证据与结果整体移出“模型服务与高级设置”，不再默认折叠。模型和 TypeSafe 配置仍留在高级设置。默认入口回归先 RED 后 GREEN，NL 18/18、TypeSafe 4/4 通过；四张 macOS 视觉基线经实际图像审查后更新，Linux 基线未改。
- **A2 requirement ledger**：代码从 plan/edit、base/final spec、真实 receipts 推导 `fulfilled / undelivered / needs_confirmation / rejected`；稳定 reason code、真实对象证据、attachment/host/tap、端口 binding 与 fallback 枚举/嵌入声明均覆盖。dry-run、prepare、committed response、exact intent 和 session `nl_receipt` 使用同一份账本；apply 不重规划。
- **完整性硬边界**：重复位号不再误报 fulfilled；无变化替换为 partial 且不能提交；committed 响应模型拒绝 malformed/重复 ID 和任何非 fulfilled 项。前端 legacy 缺字段可读，但坏行/重复 ID 会整份显式报错，不静默过滤。
- **A6 真实完成度基准**：`reports/a6-completion-baseline.json` 由冻结 S1–S6、本地 mock、两个全新后端进程、实际提交文档回读和受控修复探针生成。当前需求覆盖 28/35（80%）、false-complete 0、静默遗漏 7（均为明确拒绝的 S2）、首稿质量通过 **3/4**、确定性文字重叠修复 5/5、人工修正 0、replay 6/6。S3 已提交且质量 100；S4 首稿恢复通过。人工 usability 仍 `PENDING_OWNER`，该报告不是正式达标宣称。
- **Wave 2 当前改善**：水平相向端口小幅错位先对齐再路由，归一化端口保留源精度并有移动碰撞守卫。派生仪表 tap 在标注前进入统一 `plan.routing`，材料化复用同一绕行并精确回绑；路由回退只允许首/末段进入所服务节点，与最终画布校验一致。`LAYOUT_RULES_VERSION=deterministic-layout-rules/5`，`SYMBOL_GEOMETRY_CATALOG_DIGEST_VERSION=m7-symbol-geometry-catalog-digest/2`。
- **长文本布局修复**：Unicode 宽字符与多行高度共用同一测量规则；polish、drafting、M7 几何和材料化均在摆放前换行。换行宽度持久化，重复处理幂等；远端引线复用、更新或删除，不再累积。SVG `tspan`、DXF 逐行实体、前端画布与选择框一致；drafting 引擎为 v3。前端选择框不再使用独立的 CJK 正则，而使用与后端 Unicode 15.0.0 W/F 等价的区间表；全码位对拍 1,114,112 项、0 差异。
- **越界与 CAD 根因**：文字无法容纳时先选择画布内候选，仍有越界则产生 `ANNOTATION_OUT_OF_BOUNDS` error、硬指标与前端可见行。新规则通过 M4 显式增量声明登记，历史冻结 JSON 未改；同时修正 CAD 文字基线上/下方包围盒写反的问题。
- **选择器与治理回归**：shared 真实后端 NL prepare→本地测试审批→exact-intent apply→撤销/重做通过。修复组合选择器“侧面出口”词尾破坏，同时保留“侧面进口”的名称区分能力；A6 的本地测试审批不构成正式工程批准。
- **既有治理与生命周期**：保留 selector remap、precommit、selected-only、terminal closeout、approval replay 拒绝、postcommit committed 事实、切图竞态处理与 undo/redo semantic source；普通 Harness session 不受一次性 NL closeout 影响。
- **真实浏览器证据**：真实 drafting preview→apply 以 `getBoundingClientRect()` 检查长中文标签、边界注释两两不重叠且不越界，并验证二次整理无新增操作。shared 无 NL route interception，真实后端 + 本地 mock provider 完成出图 r1 → 改图 r2 → 撤销 r3 → 重做 r4。
- **D5 断线恢复**：NL apply 响应丢失后，前端回读目标文档与当前 semantic source；仅当 revision 恰好为 `expected_revision + 1` 且 source revision/spec digest 与批准 intent 完全一致时恢复为已提交并同步画布。无法证明时明确报告结果未知，不重放审批、不伪造成功。
- **C4 局部修复已完成**：直接对比回归中，人工标注漂移触发 `redraw_target_drift`，整图重绘安全拒绝且不写 revision；精确审批后的局部修复仅改变目标标注、其他元素逐项不变，最终越界消失。审批消费、session 完成、undo/redo 和审计链通过；未改冻结 corpus，未把单场景证据冒充全领域 coverage promotion。C4 按任务表证据关闭。
- **D2 审查证据已完成**：NL 预览、待审批与提交回执复用同一 semantic-diff 引擎，ghost 画布显示 before/after；`nlImpactScope` 分离直接与一跳关联对象，截断明确提示。非 dry pending 通过 `preview_transaction_evidence` 对同一内存 after 运行 `DraftingEngine`，质量回执绑定目标 revision、分数与阻断项；提交后读取真实 revision。需求账本、视觉预览、影响范围和质量证据均已进入真实 shared 出图/改图/撤销重做，自动检查不冒充正式批准。D2 已关闭。
- **启动与表单时序修复**：`loadWorkspace` 过期响应不再覆盖用户已选 document，但仍更新共享 documents/symbols/settings；影响分析逐版本合并 before/after 连接，避免退化 after 擦除旧端点。放置表单以 `name` + `FormData` 在确认/跳过时读取当前 DOM，不再依赖可能过期的 React state；空新字段省略、初始字段清空保留。临时 trace/debug 日志未留在代码中。
- **B2 MCP 高层入口**：`draw_text_plan` / `edit_text_plan` 现有 REST 请求、响应模型已抽到 `nl_surface_models.py`，registry 改为真实 typed schema 并声明 MCP；MCP 复用同一路由处理函数与 governed writer，session/audit surface 为 mcp。真实新进程 stdio + 本机 System One mock 验证 dry-run 保持 r0、测试审批后出图 r1、改图 r2、审计链有效；重放与 stale source 拒绝。新增 `get_nl_source` 复用 REST 同一 handler/typed model；stdio 新进程重连后读取 r1/digest，驱动下一编辑 dry-run 且文档不变，读取本身零审计。`apply_deterministic_drafting` 新增 `DraftingApplyToolInput`（显式可选 session_id）与 `DraftingApplyResult`（applied、preview、真实 TransactionResult），stdio 已验证实际修复 r2、两项操作、session 绑定和审计链；权限与写路径未变。`apply_auto_layout` 同型接入可选 session_id 与 `AutoLayoutApplyResult`；真实 stdio 节点去重叠为 0、r2、两项操作和审计链均通过。`apply_agent_transaction` 显式要求 session_id/approval_id，并以 `AgentTransactionApplyResult` 返回 assessment 与真实 TransactionResult；stdio 精确审批消费、session 完成、真实 out→suction 连接和审计均通过。`apply_compiled_agent_transaction` 对应的 MCP `apply_transaction_v2` 已显式登记 session_id/approval_id，并复用 `TransactionResult`；stdio 审批消费、session 完成、r1 和审计均通过。`repair_finding` 未授权写入已封住：orchestrator 新增可选 RepairWrite，MCP 用 Harness 原子提交并消费审批；Registry/实际 schema 均要求 session_id/approval_id，preview 不写，重放拒绝。`create_document` 复用 `CreateDocumentRequest`，stdio 名称/尺寸/metadata 与审计通过。B2 高价值工具契约终审已完成。
- **B1 语义边界复核完成**：既有 `DiagramSpec` 在原始 payload 上递归拒绝 x/y、宽高、canvas 和 waypoints，并以 `extra=forbid` 防止未知字段绕过；adapter 前后 semantic digest 相等，连接缺失会改变 digest。124 项关联回归通过，因此关闭 B1，未重复新增实现。
- **B2 PDF/DXF 导出**：新增只读 `export_document`，复用 REST handler，返回真实字节的 base64、源 revision、SHA-256、文件名与 page/entity/layer 元数据；不接收输出路径、不写工程状态。REST 响应以 `X-PID-Agent-Revision` 绑定实际源版本。MCP 会话验证 PDF readback、DXF 与 REST 字节一致、稳定错误和零写入，stdio 新进程 PDF 一页 readback 通过。B2 终审已完成。
- **B2 项目 ZIP 导出**：新增只读 `export_project_package`，输入带时区 evaluation 与完整成员 pins；复用 M12 打包器和漂移拒绝，返回前独立 `verify_project_package`。MCP 与 REST ZIP 字节一致，stale pin 拒绝且审计不变；真实 stdio 新进程导出 2 成员包、SHA-256 与 package verifier 均通过。项目 readiness 仍只是证据，不是正式批准。
- **B3 布局质量已完成**：回流排名与仪表走廊缺陷已修复，规则版本 `deterministic-layout-rules/5`。全部可提交冻结场景无图面 issue，双新进程 digest、结果与元素一致；冻结 corpus SHA-256 未变。终审另验证元素/区域/请求锁、锁定连接器、分支 junction 与跨线处理，227 项关联回归通过；B3 按任务表证据关闭，未为继续开发而改算法。
- **B4 直线管段局部插入已完成**：新增 `insert_inline_symbol`，复用语义事务与精确审批，不建立第二条写路径。按真实 in/out 端口而不是图例外框居中，生成两段真实端口连接并保留原流向、介质、样式、系统、图层和 `main_route_id`；共享 normalizer 仅对操作推导的新 connector ID 保留已验证直线。成功场景未涉及对象逐项不变；锁定、斜线、过短和无清晰路由均拒绝且零写入。真实 stdio 验证 r2、四项低层操作、审批消费、session 完成、审计有效与人工备注保留。首版不支持多段折线或任意形状；既有 NL redraw 及其 `redraw_target_drift` 保护保持不变。
- **C1 required_loops 对账切片完成**：需求账本新增 `kind="loop"`，按声明顺序检查相邻连接和最后一个节点回到第一个节点的闭合边。真实断环 fixture 输出 `loop_not_closed` 与缺失的 `el_recycle → el_ar_tank`，只补该边后输出 `loop_closed` 和 `cn_1/cn_2/cn_4`；真实 `TypesafeSpecEditor` 第二句编辑仍保留闭环回执。无定义、重复节点等无效定义为 `loop_definition_invalid`。
- **C1 双端口 utility 对账切片完成**：新增 `kind="utility"`，只对图例同时具有 in/out utility 端口且 spec 至少使用一个的设备生成要求。完整链路必须为 `OPC IN → utility_in → 设备 → utility_out → OPC OUT`，逐边核验真实端口角色、off-page 图例方向和介质；`utility_incomplete / utility_boundary_invalid / utility_medium_missing / utility_medium_invalid` 均阻止 complete。完整、缺侧、错边界、空/process 介质及真实第二句编辑均通过回归。
- **C1 取压连接度对账完成**：`AgentTransactionAssessment` 新增 typed `requirements`，与 NL ledger 共用 `RequirementLedgerEntry`。每个 `instrument_tap` 在最终内存文档上按真实 `node` 端点验收度数 3，证据只含实际触碰 junction 的连接，不误计根阀到仪表后段；后续删除支管会返回 `connection_degree_mismatch`、assessment invalid 且 revision 不变。MCP compile 同步返回该回执。
- **C1 主工艺边界对账完成**：`system_boundary` 按 flow direction 遍历 process-compatible、非仪表连接，要求每个 OPC IN 到达某个 OUT、每个 OUT 能从某个 IN 到达；直接缺边与互不相连分别返回 `system_boundary_invalid / system_boundary_incomplete`，失败不写 revision。utility-only OPC 被排除在主工艺规则之外，完整 cooling-air 链不再误报。C1 的设备/类型/位号/端口、度数、utility、loop 与主边界证据齐全，按任务表关闭。
- **C2 跨文档与断引用校验完成**：语义编译复用 canonical validation 与 `project_index`，在候选文档及实时 target 文档上检查 critical endpoint/IR identity、重复 tag、空或不存在 target、缺失反向 OPC、同向及歧义配对；typed issue 带真实 element/object IDs，拒绝且零写入。双向 target、相反方向和双方相同且唯一的 `connection_id` 可显式消歧，catalog 与修复建议已同步。重复位号负例继续由低层 governed writer 构造；曾误入 benchmark AST 的 fallback 已完全撤回，V3 digest 恢复 `96b999fa…c10f`，corpus SHA 保持 `5a2450d9…93742`。显式 `SafeDelete(detach)` 保持冻结契约，read-only 仍报 dangling；改变它需独立 Design Gate/corpus migration。C2 按任务表关闭。
- **B5 报表共享工程身份切片完成**：设备表、管线表和仪表索引通过 `object.element_ids` 映射同一 `EngineeringGraph`，每行新增 `engineering_id / identity_basis`，不从 tag 反推或新建第二套对象身份。重复 tag、隐藏图元、declared ID 改名稳定性、visible/all scope、JSON/CSV 和前端按工程 ID 筛选均覆盖；管线 element ID 是单段图元，工程 ID 可对应多段聚合管线。生成报表不写工程状态，前端类型同步。B5 整体仍在进行，项目规则、端口约束和其余权威查询待继续。
- **B5 显式图例迁移切片完成**：新图例可在 `metadata.migrations` 声明旧 key 与端口映射，`migration_for` 只读返回 `SymbolMigration`，`get/exists` 不把旧 key 当隐式别名。重复/活跃来源以 `SYMBOL_MIGRATION_CONFLICT` 拒绝，未知目标端口以 `SYMBOL_MIGRATION_PORT_INVALID` 拒绝。迁移复用 `replace_symbol`，真实历史图验证连接端口重映射、连接 ID、属性、SVG 和 undo/redo；关联 222 项通过，历史 `pressure_transmitter` 仍缺失，隐藏图例语义不变。未为内置目录添加猜测性映射。
- **B5 目录感知的项目索引 freshness 完成**：`EngineeringGraph` 与 `ProjectIndexEntry` 新增 `symbol_registry_fingerprint`，复用现有 `graph_json`，不新增数据库列。cheap listing 同时比较 revision 与已存目录指纹，verified 再核对文档 hash/builder；目录变化即使 revision 不变也触发 `symbol_registry_changed` 和重建。缺指纹旧行只能 stale，显式 rebuild 后 verified_fresh，工程 revision 不变；关联 191 项、项目索引 23 项通过，列表每次只计算一次目录指纹。
- **B5 终审完成**：项目规则分层与来源、端口方向/选择/歧义、迁移、共享身份、跨文档和历史缺失语义均有真实证据，178 项关联测试通过。真实 MCP `inspect_validation_profile` 返回 38 条内置规则、64 位规则包指纹及 release policy；无参数，不能改规则或 waiver。`validate_document` 已绑定文档、规则包、目录指纹和评估时刻。B5 按任务表关闭，未为关闭而新增功能。
- **C3 语义 + 图面双检查完成**：`get_drafting_report` 返回 typed `pid-agent.drafting-report`、gate/findings/ports/crossings/junctions/locks；`validate_document` 同时运行 diagram-quality、EngineeringGraph 与工程报表。真实 MCP 负例检出文字重叠/越界、穿设备、非桥接交叉及悬空端点，正例 `gate=100`、validation errors=0、drafting findings=0，revision 均不变；关联 239 项通过。Agent 文档明确按 issue code/element IDs 局部修复，不看总分代替检查，不新建重复检查器。
- **C5 导出与 readback 完成**：真实 A3 PDF 一页经 pypdf/liteparse 与 120dpi `pdftoppm` 检查，可见文字、P-100-001、图框、标题栏与设备图形完整，隐藏内容未泄漏，无裁切/重叠/黑方块；DXF 14 实体/2 图层、Unicode 和管线 LWPOLYLINE 通过独立 ezdxf audit。项目 ZIP 5 成员与 readiness 经独立 verifier，stale pins/状态漂移拒绝成立。关联 103+9 项通过，临时产物已删除，未新增导出代码。
- **C6 模型矩阵绑定最小 completion**：矩阵开始先复用 `test_provider`，typed `minimum_completion` 记录方式、可用性、耗时与消息；preflight 失败时不执行任何场景，accepted 还需重复 3 次全通过。两个本地候选各通过 18 个场景，含 49 元素复杂图，corpus/结果一致，证明可替换与工具契约，不冒充真实模型能力认证。外部真实候选模型正式资格待执行，C6 保持进行中。
- **最终验证**：后端 **2108 passed**；ruff 通过；前端 **185 passed**；production 与 E2E build 通过；本地全量浏览器 **88 passed + 1 conditional skip**；shared **9/9**；MCP stdio 出图/重连读源/改图/修复与布局 apply 审批审计链、inline 插入、PDF 与项目 ZIP 导出通过；E2E secrets 与 `git diff --check` 通过。默认 8000 被既有进程占用，浏览器验收使用文档化端口覆盖 8011/4174，没有停止该进程。未运行 Linux/远端 CI，也未调用真实 provider。
- **复核**：A2 与布局 reviewer 的 Important 均已用 RED→GREEN 测试关闭；S3、断线恢复、越界文字修复、Unicode 对齐、D2、MCP NL 接线与导出由作者以失败回归和完整测试自审，没有额外委派 reviewer。C2 由作者自审，三个断引用场景与多候选消歧均先 RED 后 GREEN，定向 134 项及完整回归通过。B5 共享身份切片由作者自审，三个 JSON/CSV/declared provenance 用例先 RED 后 GREEN，关联 135 项通过；声明的外部 ID 不被误当作最终代理 engineering_id。图例迁移切片由作者自审，四个迁移/冲突/端口用例先 RED 后 GREEN；目录 freshness 两个用例先 RED 后 GREEN，缺指纹旧行不会冒充 verified_fresh。原附件文档 ID 在两个本地库均不存在，因此不宣称对历史附件原位修复。完整浏览器曾暴露 `item-properties` 与 delayed open 的偶发竞态；本轮用 trace 定位并修复共享启动代际、before/after 端点合并和表单提交旧状态，调试日志已移除，最终全绿。
- **交付现场**：除既有 A2 文件外，必需的新文件还包括 `backend/agentcad/a6_completion.py`、`backend/agentcad/nl_surface_models.py`、`backend/agentcad/export_surface_models.py`、`backend/tests/test_a6_completion.py`、`reports/a6_completion_benchmark.py`、`reports/a6-completion-baseline.json`、`frontend/e2e/annotation-layout.spec.ts` 与 `docs/superpowers/` 下实施计划。不能只交付 commit range。
- **下一步（外部恢复条件）**：B2/B3/B4/B5/C1/C2/C3/C4/C5 与 D1–D5 已关闭，C6 与 C7 无法由本地 mock 或文档操作完成。恢复 C6 需要明确的真实 provider 调用授权及目标 endpoint/model/凭据；恢复 C7 需要真实工程师、真实项目试点、外部意见与人工批准，A6 人工 usability 仍需 Owner 评价。B4 首版仅覆盖单条水平/垂直管段；S2 端口角色默认不得猜测。冻结语料与历史 DI-1 证据不得改写，Linux/远端验收另行验证。

## 近期轮次

### 2026-12-12 · 全 Phase 5 已合并 main、推送并 CI 全绿

- `phase5-raster-reading` 已推送，PR #97 已自动 MERGED；main fast-forward 至 `d48bf73` 并推送，main CI `48952853382` 四 job 全绿。
- 合并结果后端 2834/0、前端 185、双 build、浏览器 88+1、shared 9/9、secrets、Ruff、质量 9/9 全绿；5,704 一致性断言和 JSON/Markdown 字节复现通过。
- 5A 数据、5B 真实 12 epoch MPS/900 图预测、5C 分域指标全部交付；低指标、未解析和研究边界公开，不作工程验收或 M6 Final Acceptance。
- 现场最近只读 173 图/v17/integrity ok/FK 0，全部外部新增有审计，Phase 5 零写入；功能分支、工作树、数据集、checkpoint、predictions 与审查证据保留，未部署。


### 2026-12-12 · 全 Phase 5 整体终审通过，待集成

- 5A 数据、5B 双路光栅/M6/MPS 与 5C 独立基线全部完成；whole-Phase-5 reviewer 判定可集成，无 Critical/Important 遗留，deferred minors 不阻塞 research baseline。
- 真实 12/12 MPS epoch 与 900 图 frozen bundle 哈希复核不变；5C external mAP 0.1158148/PIDQA 0.115，synthetic mAP 0.1496446/Tag 0.6282244/Topology 0/PIDQA 0.0594，全部低分/歧义公开。
- 后端 2834、前端 185、双 build、浏览器 88+1、shared 9/9、secrets、Ruff、质量 9/9 全绿；5,704 一致性断言和 JSON/Markdown 字节复现通过。
- 现场最近只读 173 图/v17/integrity ok/FK 0，全部外部新增有审计，Phase 5 零写入；下一步先推送并创建 PR，再合并 main/推送验证，不部署。


### 2026-12-12 · Phase 5C Task 5 真实独立基线与执行收口

- 以冻结 900 图 bundle 完成 100 external + 800 synthetic 评分；真实 `schema_name` 源适配 bug 经 RED→GREEN 修复，focused 98、完整后端 2834 全绿。
- external mAP 0.1158148、QA 1472/12800；synthetic mAP 0.1496446、Tag F1 0.6282244、Topology F1 0、QA 2376/40000；外部 OCR/topology 和校准保持 `not_measured`。
- 1,372 Butterfly QA、162 blank Value、exact-symbol ambiguity、四类/五态/trivial baselines/逐类/变体/family/support/失败例全部公开，未隐藏低分或把未解决转成功。
- 独立 5,704 断言复算通过，真实双进程 JSON/Markdown 逐字节一致；MPS 与 scoring replay 分开。
- Ruff、前端 185、双 builds、浏览器 88+1、shared 9/9、secrets、质量 9/9 通过；现场前后 173 图/v17/integrity/FK 与全部哈希不变，Phase 5 零写入。
- 14 项 deferred minors 逐项保留；完整报告为 `.superpowers/sdd/2026-12-11-phase5c-independent-reading-benchmark/task-5-report.md`。下一步仅 controller 全 Phase 5 终审，未 push/merge/deploy。

### 2026-12-12 · Phase 5B Task 6 非回归、只读现场与文档交接

- 复核 exact-final 后端 2693、前端 185、双 builds、隔离浏览器 88+1 与 Ruff 日志；仅补跑缺失的 shared rebuild→9/9、secrets 和质量 9/9，全绿。
- 架构与交接记录 packet/M6、可选 ML、真实 12 epoch MPS、best/last/bundle/source-index 身份及 unresolved 边界；5C 指标仍未产生。
- 现场 HTTP/SQLite 只读同为 173 图/v17/integrity ok/FK 0；相对 168 的 5 张外部新增 provenance 完整，Phase 5 零写入且全部保留。
- 低置信/OCR/几何和目检限制按研究证据保留，未转写成实现失败；5A/5B 全部 deferred minors 明示待审。
- 完整证据见 `.superpowers/sdd/2026-12-11-phase5b-dual-path-raster-reading/task-6-report.md`；下一步 controller whole-5B review，未 push/merge/deploy。

### 2026-12-11 · Phase 5A 实现、真实数据与整体终审完成

- 完成 149 个稳定检测类、32 外部映射与 144 精确图例映射；两类严格适配、四路隔离、原子构建/CLI/验证器和文档全部落地。
- 实交付 4500 图/98250 框/9005 文件；独立审计重算 38503 源哈希、完整复玩逐字节一致，21 overlay + 3 联系表实际目检。
- 五任务均独立复核；最终审查的报告路径与量化标签两项 Important 经 RED→GREEN 和一次 scoped re-review 关闭，无 Critical/Important 遗留。
- 最终专项 124、后端 2549、前端 185、双 build、浏览器 88+1、shared 9/9、secrets、Ruff、质量 9/9；交付字节未因修复改变。
- 现场 168 图/v17/integrity ok/FK 0，所有外部新增有 history/audit，Phase 5 零写入；两个 Minor 经批准延期。
- 分支 `phase5a-pid-detector-dataset` 和工作树保留，未提交/推送/部署；下一步由 Owner 选择合并、PR 或现状。


### 2026-12-11 · Phase 5A 最终审查两项 Important 修复与全门禁重跑

- 修复 `--report` 保护/原子替换和 YOLO 量化/install 前拒绝；新增 output/source/class-map/symlink、已有报告、写失败、tiny/boundary 与 emitted-row 回归，专项 RED 14 失败后最终 **124 passed**。
- 实际 9,005 输出文件/root manifest/tree aggregate 前后一致，未重建数据集或重跑独立 audit/replay；完整后端 **2549 passed**，前端 185、双 builds、浏览器 88+1、shared 9/9、secrets、Ruff、质量 9/9 通过。
- 现场只读前后均 168/v17/integrity ok/FK 0，size/mtime 稳定；3 张新增均先于本轮且有 external-agent provenance，未做任何现场写/删。
- 两个 approved deferred minors 不变，HEAD/权限不变；最终 scoped re-review 待 controller，报告为 `final-fix-report.md`。

### 2026-12-11 · Phase 5A Task 5 非回归与文档收口（现场 165 图按裁定接受）

- 完整后端 **2534 passed**，Ruff、前端 185、双 build、浏览器 88+1、shared 9/9、secrets、质量 9/9 均通过；未删改既有测试或冻结断言。
- 更新 Phase 5A 架构说明与外部 SOURCES：真实平铺 JPEG、59,498 框、research-only、四组隔离、原子构建与可复现证据均按实记录。
- 现场只读检查为 v17/integrity ok/FK 0/165 图；17 张 Task 5 前新增均有 external-agent 的 create history 与 revision.created/applied audit，Phase 5 零写入。controller 接受显式 variance，Step 4 已勾选，不删除外部工作恢复旧 148 数。
- 报告见 `.superpowers/sdd/2026-12-11-phase5a-pid-detector-dataset/task-5-report.md`；三个既有 Minor 保留，最终全分支独立审查由 controller 继续且尚未发生，未提交/推送/部署。

### 2026-12-11 · Phase 5A Task 1 审查两项 Important 修复

- 移除 Pydantic `populate_by_name=True`，JSON 缺少 `schema` 而改用 `schema_` 时硬拒；`model_dump(by_alias=True)` 仍输出 `schema`。
- 新增模块级 autouse fixture 清除两个 symbol-path 环境变量；新 fresh-process 测试先证明 ambient override 改指纹导致 RED，再由统一隔离转 GREEN。
- 最终专项 warnings-as-errors **26 passed**，changed-file Ruff 通过；未提交、未改映射数据/源语料/现场，修复证据追加到 Task 1 报告。

### 2026-12-11 · Phase 5A Task 1 版本化检测类别契约

- 新增显式 JSON 映射、严格 Pydantic 加载器和专项测试，固定 149 类、32 个外部来源、144 个可见图例及 registry 指纹。
- 外部类始终无 exact symbol；合成专用图例保留真实 exact key。ID 14 留空，Butterfly alternate 共享类 4 且保留来源名。
- 未知/重复/缺失/隐藏/额外键均 fail closed；修正两个负例夹具，确保它们实际命中 registry 可见性检查而非提前命中 relation 检查。
- RED 为缺少 `agentcad.pid_detector_dataset`；最终专项 warnings-as-errors 24 通过、关联共 147 通过、backend Ruff 通过。
- 报告见 `.superpowers/sdd/2026-12-11-phase5a-pid-detector-dataset/task-1-report.md`；未提交、未改语料/现场、未训练或部署，下一步 Task 2。

### 2026-12-11 · Phase 5A 数据对齐与混合检测语料实施计划

- 完成 `docs/superpowers/plans/2026-12-11-phase5a-pid-detector-dataset.md`，只覆盖 5A；5B 双路读图与 5C 独立基准另行计划。
- 明确 32 外部类与 144 精确图例的显式稳定映射，外部 val 不参与训练/模型选择，自研 test 留出；输出 4500 张并原子化、可复现。
- 核实 Phase 4C 已提交推送至 `f63405f`，更正过期交接；未重新核验远端 CI 或部署。
- 实测外部镜像 400/100、47658/11840 框、500 唯一图像哈希；记录 README 数量与目录声明漂移，外部数据按 `research_only` 从严使用。
- 本轮无生产代码、训练、模型调用或现场写入；纯文档仅做内容/引用/diff 检查。下一步等待 Owner 复核计划并选择执行方式。

### 2026-12-10 · Phase 4B 矢量 SVG 的 M6 治理化摄取

- 完成安全 SVG 解析、空间/文字候选、方向连接和 M6 confirm→apply→revert；未确认目标保持原 revision。
- 33 份真实输入 22 份入队，10 HTML + 1 DTD 明示拒绝；报告双跑一致，微标签仅 2 条，不宣称全语料精度。
- 独立审查 9 项 Important 全部 RED→GREEN，4 项 Minor 延期；M6 关联 238 项通过。
- 前端 185、浏览器 88+1、shared 9、质量 9/9、M5 24/72/5、coverage/身份通过；最终后端全量 **2392 passed / 0 failed**。
- 现场 v17、integrity ok、148 图；`c924f55` 已推送，CI `48513264098` 4/4 全绿；备份后部署 PID `83316`，历史 SVG 字节一致。

### 2026-12-10 · S2/S6 清零与 Phase 4A 工程先验库完成

- S2 联合唯一端口分配 + 简单 SCC 排序，S6 同设备交叉全链跳桥；冻结基线 **35/35、107/107、zero-touch 6/6、manual ops 0**。
- Phase 4A 完成五类先验、指纹、显式作用域、透明需求来源和只读候选蒸馏；CLI 输入库覆盖被硬拒。
- OPC 以真实对端 Document/revision/反向连接闭环，材料化写入本地属性且保留原冻结签名；真实泵/OPC 提交与 undo/redo 通过。
- 独立 reviewer 的 **1 Critical + 5 Important** 全部 RED→GREEN 关闭；两项 Minor 延期记录。
- 后端 **2333 passed**，前端 185、浏览器 88+1、shared 9、质量 9/9、M5 dev/72/scale 与冻结身份全通过。
- 现场 **v17 / integrity ok / 148 图**；`6636770` 与 `1462301` 已推送，CI run `48490972320` **4/4 全绿**；备份后部署 PID `35164`，健康与历史 SVG 通过，下一步 Phase 4B。

### 2026-12-04 · Phase 3 独立读回与有界视觉修复完成

- 前置 4 项 P1 以 `1099af9` 独立提交推送且 CI 4/4；DEXPI 嵌套/旧格式回退、边框刻度、功能带/走廊、连接密度分页均以 RED→GREEN 闭合。
- 3A 四类确定性 Quiz 与语义 digest、3B SVG/PDF/DXF 独立读回及 Blind VLM 权限硬锁、3C 最多两轮 shadow 排版修复均完成，终审无 Critical/Important。
- 真实基线 78/78 QA、zero-touch 4/6、manual ops 2；文字裁切/重叠/跨线负例全部修复归零且 digest 不变，报告双跑字节一致。
- 前端 185、双 build、浏览器 88+1、shared 9、质量/M5/冻结身份通过；最终后端 **2294 passed**，现场 148 图。
- 交付：最终实现与修复提交至 `209e3de`，CI run `47157924583` **4/4 全绿**；停在 Phase 3，不提前进入 Phase 4。

### 2026-11-20 · 当前本地仪表语义下 Kimi C6 最终复验完成

- 最终报告 `reports/model-matrix-kimi-k28-preview.json` 为 **18/18、三轮、零失败/阻塞、accepted=true**；三个复杂整图图面 **98/97/97** 且零质量问题，本地仪表语义已绑定真实模型资格。
- 结果断言失败改为内存 staging 校验后继续有界 replan；provider 瞬时故障默认 1 次重试且不计入模型 replan。17/18 与 blocked 历史报告保留，未改写失败证据。
- 完整后端 2156、前端 185、浏览器 88+1、shared 9/9、secrets、ruff、build、diff-check 通过；局部 replace 第 3 轮仍有 94 分标注重叠非阻断警告。
- C7 仍需真实工程师试点和 Owner 人工批准；未提交、未部署、未恢复整体 AI-first 目标。

### 2026-11-16 · 仪表支路改为本地指示仪

- 用户复核指出 PT/TE 不应显示右侧带信号线的 transmitter；确认 `V101/V102` 是 `separator_vessel`（立式分离/缓冲容器），不是阀门。`instrument_tap` 现在固定输出本地 PI/TI/FI 指示仪，显式 transmitter 输入由编译器归一化，不能产生右侧信号线或悬空 signal 端口。
- 压力、温度、流量三组显式 transmitter 回归先 RED 后 GREEN；关联 53 项通过。修正图在 `reports/kimi-k28-complex-local-instruments/`，47 图元、拓扑通过、图面 97.5、质量问题为 0，PNG 已实际打开核对。
- 前端 185、production/E2E build 与浏览器 88+1 已通过；完整后端与 shared 验收进行中，未提交、未部署。

### 2026-11-16 · Kimi C6 正式验收完成

- 最终真实报告为 18/18、三轮、零失败/阻塞、pass_rate=1、convergence_rate=1、accepted=true；K2.8 Preview（`kimi-for-coding`）与 max 思考强度、真实最小 completion 均已绑定，C6 关闭。
- 三个复杂整图均经 1 次重规划通过，图面 97.5/97/97.5 且零质量问题；首轮 15/18 报告保留，未改写历史。
- 完整后端 2151、前端 185、浏览器 88+1、shared 9/9、secrets、ruff、build、diff-check 通过。replace 第 2/3 轮各有 94 分标注重叠警告，作为非阻断余项保留。
- 下一步仅为 C7 真实工程师试点和 Owner 人工批准；未提交、未部署、未恢复整体 AI-first 目标。

### 2026-11-16 · Kimi C6 首轮失败定位与复杂场景复验

- 首轮真实矩阵完成，15/18、accepted=false；局部三轮全过，复杂整图三轮均失败，原始报告另存为 `reports/model-matrix-kimi-k28-preview-initial.json`。
- 根因包括真实矩阵缺 OPC peer/连接身份和固定 ID 不完整；已在规划前补齐，回归先 RED 后 GREEN。最小节点重叠接入既有 DraftingEngine，整图重排方案已撤回。
- 修正后的复杂单场景经 1 次重规划通过，图面 97.5、质量问题为 0；最终完整 18 场景三轮矩阵已启动，C6 未关闭。
- 完整后端 2151、前端 185、浏览器 88+1、shared 9/9、secrets、ruff、diff-check 通过；未提交、未部署。

### 2026-11-16 · Kimi C6 后端接入与真实冒烟

- 通过 Kimi CLI 受管登录接入 K2.8 Preview（`kimi-for-coding`）与 max 思考强度，不导出密钥；新增后端/思考参数、planner factory 和报告审计字段，接入回归 31 项通过。
- 真实最小 completion 与 5 个局部场景全部通过；单次 repetitions=1 不接受为正式资格。完整 18 场景三轮矩阵运行中，C6 尚未关闭，C7 仍需真实工程师与 Owner 验收。
- 静态检查通过；完整后端/浏览器回归进行中，未提交、未部署、未恢复整体目标。

### 2026-11-15 · 紧凑阀体比例修复

- 用户指出阀门过大，核对发现所有部件统一归一化为最长边 120，导致调节阀与主设备同宽。改为主要设备 120、阀体 60，圆弧和端口同步缩放，目录版本 `2026.11-B`。
- 同一原句真实生成 `doc_4187724d9178` r1，四个阀均为 60.002 × 41.2539；完整名称、PT、DN50 和正确拓扑保留，PNG 与实际页面均已复核。
- 后端 2144、关联 202、浏览器 88+1、shared 9/9、secrets、图例质量门 9/9（144）、前端 185/build/ruff/diff-check 均已通过。未提交、未部署、未恢复整体目标。

### 2026-11-15 · 原生 P&ID 出图与真实局部验收

- 完成 name+tag 统一测量、59 类图例、局部源拓扑展开、真实 PT/DN50、唯一生成位号、端口方向保护、连续工艺链对齐与全方向标注候选；未依赖提示词补全。
- 修复需求路径血缘、重复生成位号、材料化浮点重复端点和 Cairo 中文 PNG 字体。实际失败均先保留，再以回归证明修复，不改冻结证据。
- 同一原句真实 TypeSafe 生成 `doc_480af737d22f` r1，33 图元、9 需求 fulfilled；SVG/PNG 目检无重叠。证据在 `.freebuff/native-pid-acceptance/`。
- 后端 2142、前端 185、浏览器 88+1、shared 9/9、secrets、图例质量门 9/9（144）已通过；ruff/build/diff-check 通过。未知工程属性和边界仍明示，未提交、未部署、未恢复整体目标。

### 2026-11-15 · 用户工程复核与 P&ID 画法对照

- 对照原 DWG 与生成结果：5 个设备 `label` 全空，4 条连接各两次转向；原图有设备间阀门、PT、DN50 和水平主管线，且氧捕集床与粒子过滤器之间有滞留盘管。技术小样不能作为原图工程复现。
- 查阅 ISO 10628-1 与 PIP PIC001 示例：P&ID 要保留设备功能/类型、标识和管道信息，主流向清楚，并 `Minimize dog legged lines`；直角转折只在必要接管、分支、避障或跨页时使用。
- `run-summary.json` 已补记 `rejected_engineering_semantics`，修正“图面 100 分即画对”的错误口径。后续先补拓扑与可见名称，再按原图和工程画法验收，不继续追求分数掩盖信息缺失。
- 复核文件与图片保存在 `/tmp/pid-references/`；未提交、未部署，原在线验收服务已到时停止。

### 2026-11-15 · DWG 自然语言真实引擎试跑

- 从原图连续净化段形成自然语言，使用真实 TypeSafe（`jev-1.14.0`）和隔离后端/代理，不调用 mock、不写旧图库；先通过最小真实调用检查。
- 首次连接缺 selector、第二次曲面罐方位不匹配均保持 r0；最终用真实端口 ID 完成预览与本地测试审批，生成 `doc_4ebc2e7693d8` r1：5 设备、4 连接、14 图元。
- 图面 100 分、0 阻断，SVG 目检无文字重叠；另有 14 条工程属性/边界 warning，明确不作为施工级完成。
- 证据在 `.freebuff/dwg-natural-language/`：输入、最终文档、SVG、drafting report、validation、run-summary。保留本地服务 8027/4175 供用户查看，未提交、未部署、未泄露密钥。

### 2026-11-14 · 气路 DWG 部件图例逐项提取与接入

- 高保真转换用户 DWG（9757 个原生图元），逐项保留 46 类命名设备、9 类原始块和 3 类完整未封块阀门装配，共 58 类；源 SHA、块名/标签、实体句柄和端口证据均可追溯。
- 图例文字、位号、长管线与邻近仪表不固化进 shape；真实端口保留来源类型，未证明方向不写成 in/out。未封块碎片不冒充独立部件。
- 专用目录使用 `match_terms` 避免泛称抢占；完整后端曾因此出现 7 个选型回归，已通过精确选择修复，不是隐藏图例或改写历史证据。
- 修复共享 SVG 圆弧圆心 Y 项符号及风机弧向，覆盖四种组合、真实源弧和 DXF readback；冻结旧路径点集逐项保留。
- 最终后端 2125、前端 185、浏览器 88+1、shared 9/9、图例质量门 9/9 通过；ruff/build/secrets/diff-check 通过，未提交、未部署、未调用真实 provider。

### 2026-11-14 · AI-first 目标外部阻塞审计

- A、B、D 与 C1–C5 已有完成证据，C6 外部资格和 C7 真实项目试点仍未完成；本地已无可诚实代替这些验收的开发动作。
- 最近完整证据为后端 2108、前端 185、浏览器 88+1、shared 9/9，ruff/build/secrets/diff-check 通过；未调用真实 provider。
- 多轮复核后确认阻塞不是代码失败，而是缺少真实 provider 授权/配置、真实工程师试点与 Owner 人工评价；目标标记 blocked 而非 complete。

### 2026-11-14 · 换行空白规范化回归补齐

- 现有实现已在测量前折叠 tabs、连续空格与 NBSP，并清理首尾空白；新增字符级测试验证逐行宽度不越界、二次换行幂等。
- 无生产代码缺口，未改布局规则；后端全量 2108、ruff 与 diff-check 通过，未调用真实 provider。
- 本轮由作者自审，无额外 reviewer；该项已知 Minor 已关闭，C6 外部资格与整体目标继续。

### 2026-11-14 · postcommit 对账失败需求账本补齐

- 对账失败恢复优先保留 exact approved intent 的需求账本，否则读取失败回执中的合法 requirements；不再随 pending/result 一并清空。
- 新断言先证明账本不可见，修复后已兑现 3、需求文本和 `el_V_101/el_P_101/cn_1` 对象证据均可见；committed revision 与语义源同步行为不变。
- 前端 185、全量浏览器 88+1、shared 9/9 通过，production build/secrets/diff-check 通过；后端生产代码未变，未调用真实 provider。
- 本轮由作者自审，无额外 reviewer；该已知 Minor 已关闭，C6 外部资格与整体目标继续。

### 2026-11-14 · C6 外部资格离线预检

- `model-matrix --help` 可用，关联模型矩阵 8 项测试通过；CLI 支持 3 次重复、复杂整图、密钥环境变量引用与 JSON 输出，文档已给出获授权后的命令。
- 旧 DeepSeek 记录 `accepted=true`，但只有 15 个局部场景且缺 typed `minimum_completion`，当前 `ModelMatrixReport` 校验失败，不能替代当前 18 场景资格，未离线补写字段。
- 未调用真实 provider、未读取或输出密钥；C6 保持进行中，正式资格仍需明确授权与目标配置后重新执行。

### 2026-11-14 · D5 长任务进度、取消与恢复

- 自然语言生成显示服务端有效超时；停止等待会 abort 请求并推进代际，迟到结果不落图、不产生审批面板或 revision，普通 Agent 与模型探测原有停止能力保持不变。
- 新增回归先证明无停止入口、再证明超时未显示，最后均转绿；关联浏览器 25 项、后端 27 项通过。取消不冒充服务端撤销，提交响应丢失仍按 revision/spec digest 精确回读。
- 前端 185、全量浏览器 88+1、shared 9/9 通过，build/secrets/diff-check 通过；后端生产代码未变，沿用同代码全量 2107 证据；未调用真实 provider。
- 本轮由作者自审，无额外 reviewer。D5 按任务表关闭，下一步 C6 外部资格；整体目标继续，未提交。

### 2026-11-14 · D4 选中语言修改与手动微调证据复核

- 新增真实浏览器验收：选中设备与直连管线进入语言规划上下文，未选设备不变；精确审批后写入并撤销恢复，规划本身不写 revision。
- 属性批量修正、局部拖动、路由微调、锁与分组复用现有事务；关联 15 项通过，无生产代码缺口，未新增第二套工具栏或撤销栈。
- 前端 185、全量浏览器 87+1、shared 9/9 通过，build/secrets/diff-check 通过；后端生产代码未变，沿用同代码全量 2107 证据；未调用真实 provider。
- 本轮由作者自审，无额外 reviewer。D4 按任务表关闭，下一步 D5；C6 外部资格与整体目标继续，未提交。

### 2026-11-14 · D3 检查点与治理边界

- 历史面板新增“创建检查点”，低层 `checkpoint` 复用同一事务/revision/历史/审计/undo；纯 checkpoint 保留 NL 语义源，ghost 预览零几何变化，不新增数据库结构或第二撤销栈。
- 检查点创建与恢复、语义源保留和预览三条回归均先 RED 后 GREEN；关联后端 102+37 项、浏览器工作区 6 项与正式发布 2 项通过。
- 全量后端 2107、前端 185、浏览器 86+1、shared 9/9 通过，ruff/build/secrets/diff-check 通过；冻结 corpus SHA 未变，未调用真实 provider。
- 裁定：检查点是显式 revision 标记，不建立任意版本分支；恢复使用现有 undo/redo。D3 按任务表关闭，下一步 D4；C6 外部资格与整体目标继续，未提交。

### 2026-11-14 · D1 自然语言默认主工作区

- 右栏默认 Agent；自然语言出图/改图、需求账本、歧义回执、审批、质量证据与结果整体移出高级设置，模型与 TypeSafe 配置仍保留在高级设置。
- 默认入口回归先 RED 后 GREEN；NL 18/18、TypeSafe 4/4，后端 2105、前端 184、全量浏览器 85+1、shared 9/9 通过，ruff/build/secrets/diff-check 通过。
- 四张 macOS 视觉基线经实际图像审查后更新，Linux 基线未改；冻结 corpus SHA 保持 `5a2450d9…93742`，未调用真实 provider。
- 本轮由作者自审，无额外 reviewer。D1 按任务表关闭，下一步 D3；C6 外部资格与整体 AI-first 目标保持未完成，未提交。

### 2026-11-14 · C6 模型矩阵绑定最小 completion

- 矩阵开始先复用 `test_provider`，typed `minimum_completion` 记录生成方式、可用性、耗时与消息；preflight 失败时零场景执行，accepted 还需重复 3 次全通过。
- 两个本地候选各通过 18 个场景，含 49 元素复杂图，corpus 与结果一致，证明可替换及工具契约，不冒充真实模型能力认证。
- 两个新用例先 RED 后 GREEN，关联 52 项通过；后端 2105、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，corpus SHA 未变，未调用真实 provider。
- 本轮由作者自审，无额外 reviewer。C6 外部正式资格待执行，保持进行中；下一步 D1，整体 AI-first 目标不关闭，未提交。

### 2026-11-14 · C5 导出与 readback 终审完成

- A3 PDF 一页经 pypdf/liteparse 和 120dpi `pdftoppm` 检查，文字/图号/图框/标题栏完整，隐藏内容未泄漏，无裁切、重叠或黑方块；临时产物已删除。
- DXF 14 实体/2 图层及管线 LWPOLYLINE 通过独立 ezdxf audit；项目 ZIP 5 成员经 verifier，pins/状态漂移拒绝成立。
- 关联 103+9 项通过；全量后端 2103、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，corpus SHA 未变，未调用真实 provider。
- 本轮由作者自审，无额外 reviewer。C5 按任务表关闭，下一步 C6；整体 AI-first 目标继续，未提交。

### 2026-11-14 · C3 语义与图面双检查终审完成

- 复用既有 `get_drafting_report` 与 `validate_document`，真实 MCP 负例检出文字重叠/越界、穿设备、非桥接交叉和悬空端点，返回 stable issue code/element IDs，未新建检查器。
- 正例 `gate=100`、validation errors=0、drafting findings=0；负例 gate 拒绝且 revision 不变。两次探针假设错误均先查实际端口/输出，不改生产代码。
- 关联 239 项通过；全量后端 2103、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，corpus SHA 未变，未调用真实 provider。
- 本轮由作者自审，无额外 reviewer。C3 按任务表关闭，下一步 C5；整体 AI-first 目标继续，未提交。

### 2026-11-14 · B5 终审与关闭

- 既有项目规则分层/来源、端口方向/选择/歧义、迁移、共享身份、跨文档与历史缺失语义均有证据，终审 178 项通过，无新增实现。
- 真实 MCP `inspect_validation_profile` 返回 38 条内置规则、64 位规则包指纹与 release policy；无参数，不能修改规则或 waiver，已接入 Agent 文档。
- 全量后端 2103、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过；corpus SHA 未变，未调用真实 provider。
- 本轮由作者自审，无额外 reviewer。B5 按任务表关闭，下一步 C3；整体 AI-first 目标继续，未提交。

### 2026-11-14 · B5 目录感知的项目索引 freshness 完成

- `EngineeringGraph` 与 `ProjectIndexEntry` 绑定 `symbol_registry_fingerprint`，复用 `graph_json`，无数据库 schema 迁移；缺指纹旧行只能 stale。
- cheap freshness 同时比较 revision 与目录指纹，verified 再核对文档 hash/builder；目录变化即使 revision 不变也触发 `symbol_registry_changed` 和重建，工程 revision 不变。
- 两个新用例先 RED 后 GREEN，关联 191 项通过；后端 2103、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，corpus SHA 未变，未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。下一步项目规则与端口约束终审及 B5 关闭评估；整体 AI-first 目标继续，未提交。

### 2026-11-14 · B5 显式图例迁移切片完成

- 新图例通过 `metadata.migrations` 声明旧 key 和端口映射，`migration_for` 只读返回迁移证据；`get/exists` 不生成隐式别名，未添加内置猜测映射。
- 冲突/活跃来源、无效声明和未知目标端口在加载时拒绝；迁移复用 `replace_symbol`，真实历史图验证连接 ID、属性、端口重映射、SVG 和 undo/redo。
- 四个新用例先 RED 后 GREEN，关联 222 项通过；后端 2101、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，corpus SHA 未变，未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。历史缺失/隐藏语义不变；B5 的项目规则、端口约束补齐和其余权威查询继续，整体目标不关闭，未提交。

### 2026-11-14 · B5 报表与工程图共享身份切片完成

- 设备/管线/仪表报表按真实图元映射同一 `EngineeringGraph`，新增 `engineering_id / identity_basis`；不以 tag 关联，不建立第二套对象模型。
- 重复 tag、隐藏图元、declared ID 改名稳定性、visible/all scope、JSON/CSV 和前端按工程 ID 筛选均覆盖；管线单段 element ID 与聚合 engineering_id 明确区分。
- 三个新后端用例先 RED 后 GREEN，关联 135 项通过；后端 2097、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，corpus SHA 未变，未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。B5 的图例升级迁移、项目规则、端口约束和其余权威查询继续；整体 AI-first 目标不关闭，未提交。

### 2026-11-14 · C2 跨文档与断引用校验完成

- 语义编译复用 canonical validation 与 `project_index` 新鲜候选/对端图，critical endpoint/IR identity、重复 tag、空或不存在 target、无反向 OPC、同向和歧义配对均返回对象定位并拒绝且零写入。
- 双向 target 与相反方向可正常配对；多个候选由双方相同且唯一的 `connection_id` 消歧，不用伪造标签或唯一候选猜测，catalog/修复建议同步说明。
- 误改 benchmark AST 的 fallback 已撤回，V3 digest 与 corpus SHA 均恢复/保持冻结值；`SafeDelete(detach)` 未被顺手改契约，后续禁用须独立 Design Gate。
- 定向 134 项、后端 2094、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过；未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。C2 按任务表关闭，下一步 B5；整体 AI-first 目标继续，未提交。

### 2026-11-14 · C2 重复位号写路径校验切片完成

- 语义编译复用 canonical `TAG_DUPLICATE`，返回真实 element IDs、assessment invalid 且零写入；MCP compile 同步可见，未另写重复位号规则。
- 8 个 intentional duplicate-tag 负例基线改由低层 compiler + 同一 annotation polish + governed apply 构造，生产拒绝未放宽，frozen conclusions 未改变。
- 关联 27 项及负例 32 项通过；后端 2089、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets 通过，未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。critical topology、broken off-page 与其他 invalid reference 待完成，C2 与整体目标继续，未提交。

### 2026-11-14 · C1 需求满足对账完成与浏览器焦点竞态修复

- `system_boundary` 按 flow direction 验证主工艺有向路径，直接缺边与互不相连分别拒绝，MCP compile 同步返回真实路径证据；utility-only OPC 不误报。
- 完整路径、断链、删除直接边界、utility-only 四类回归通过；失败均不写 revision。C1 的设备/类型/位号/端口、度数、utility、loop 与主边界验收关闭。
- 浏览器偶发错误标签定位到 50ms 延迟 focus/select 抢走正在填写的字段；改为挂载时 `autoFocus`，原断言不变，诊断日志/hook 全部移除。
- 原属性用例连续 32 次通过；后端 2088、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。下一步 C2 与 B5，整体 AI-first 目标继续，未提交。

### 2026-11-14 · C1 取压连接度对账完成

- `AgentTransactionAssessment` 新增 typed `requirements`，与 NL ledger 共用同一 `RequirementLedgerEntry`，没有第二套证据模型。
- 每个 `instrument_tap` 在最终内存文档上只统计真实 `node` 端点，期望度数 3；不误计根阀到仪表后段，后续删除支管返回 `connection_degree_mismatch` 且零写入。
- 成功/删除支管回归先红后绿，MCP compile 响应同步证明 `connection_degree_satisfied` 和真实连接 IDs；关联 22 项通过。
- 后端 2084、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets 通过；未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。主工艺/其他系统边界仍待完成，C1 与整体目标继续，未提交。

### 2026-11-14 · C1 双端口 utility 对账切片完成

- 只对同时具有 in/out utility 端口且实际使用至少一个的设备生成要求，不向无关设备强加公用工程连接。
- 按 `OPC IN → utility_in → 设备 → utility_out → OPC OUT` 核验真实端口角色、off-page 图例方向和非空非 process/instrument 介质。
- 完整、缺侧、错边界、空/process 介质均产生明确对象证据和稳定非完成码；原成功/缺侧回归先红后绿，真实第二句编辑保留 `utility_connected`。
- 关联 42 项、后端 2082、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets 通过；未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。连接度和主工艺/其他系统边界仍待完成，C1 与整体目标继续，未提交。

### 2026-11-14 · C1 required_loops 对账切片完成

- 发现真实 `loop_cover_gas` 只有前向链，缺少 `el_recycle → el_ar_tank`；spec/adapter 保留 loop 声明不等于闭环已兑现。
- 需求账本按有序相邻边及首尾闭合边生成 `loop_closed / loop_not_closed / loop_definition_invalid` 回执，列出真实 connection IDs 和缺失边。
- 原断环回归先红后绿，只补回流边后闭环；真实 `TypesafeSpecEditor` 第二句编辑保留回执，关联 265 项通过。
- 后端 2079、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets 通过；未调用真实 provider。
- 本切片由作者自审，无额外 reviewer。C1 的 utility、连接度和系统边界仍待完成，整体目标继续，未提交。

### 2026-11-14 · B4 直线管段局部插入完成

- 新增 `insert_inline_symbol`，复用 `apply_agent_transaction` 和精确审批，一次编译为新设备与两段真实端口连接，不整图重画。
- 失败回归定位到图例外框中心与真实端口不一致、共享 normalizer 二次绕行；改为按端口中点定位、方向点积/叉积验收，并仅保留本操作推导的直线 ID。
- 锁定、斜线、过短与无清晰路由拒绝且零写入；成功场景其他对象逐项不变。真实 stdio 验证 r2、审批消费、session 完成、审计有效和人工备注保留。
- 后端 2077、前端 184、浏览器 84+1、shared 9/9、关联 130 项通过，ruff/build/secrets/diff-check 通过；未调用真实 provider。
- 本切片由作者自审，没有额外委派 reviewer；未发现遗留 Critical/Important。B4 按单条水平/垂直管段范围关闭，整体 AI-first 目标继续，未提交。

### 2026-11-14 · B3 macro layout 终审完成

- 冻结全部可提交场景无图面 issue，双新进程 digest/outcome/元素一致，冻结 corpus 未改。
- 回流排名与仪表走廊缺陷已修复；元素/区域/请求锁、锁定连接器、junction 与跨线行为均有直接验证。
- 227 项关联回归通过，完整后端 2073 项通过；B3 按证据关闭，不再为继续开发而改算法。
- 下一步 B4 人工改动保护，整体 AI-first 目标继续，未提交。

### 2026-11-14 · C4 局部修复与整图重绘的直接对比

- 人工移动 M7 标注造成越界，`apply_redraw` 按 `redraw_target_drift` 拒绝且不写 revision；没有绕过人工改动保护去做对比。
- 精确审批后的局部修复只改目标标注、其他元素逐项不变，越界消失，r5 的 undo/redo 与审计链通过；审批消费、session 完成。
- 既有 bounded repair 与关联 172 项回归通过；后端 2073、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets 通过。
- C4 按任务表证据关闭；不宣称全领域 coverage promotion。下一步 B3 终审和 B4 人工改动保护，整体 AI-first 目标继续，未提交。

### 2026-11-14 · B2 高价值工具契约终审完成

- `create_document` 复用 `CreateDocumentRequest`，stdio 名称、画布尺寸、metadata 与审计通过；泛型输入不再掩盖可用字段。
- 终审已覆盖创建、NL 重连读源、语义/低层事务、自动布局、确定性整理、受控修复和 PDF/DXF/项目 ZIP；审批参数与真实事务结果均可消费。
- 后端 2072、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过，未调用真实 provider；B2 按证据关闭。
- 后续转 B3/C4 图面与局部修复、B4 人工改动保护和其余 AI-first 任务；不关闭整体目标，未提交。

### 2026-11-14 · 修复 MCP 未授权写入的治理闭环

- 实测无 session/approval 的 `repair_finding` 可直接修复到 r4；根因是 orchestrator 绕过 Harness 直接写 DocumentService。
- 新增可选 `RepairWrite` 注入，MCP 先按 finding intent 授权，最终写入通过 `harness.apply_authorized` 原子提交并消费审批；Registry/实际 schema 均要求审批参数。
- 未批准保持 r1，preview 零写，批准后修复提交 r2、undo/redo 到 r4，审批消费、session 完成、重放拒绝；关联 151 项回归通过。
- stdio 最终签名全流程与审计链通过，未调用真实 provider。B2 继续剩余契约终审，整体目标不关闭。

### 2026-11-14 · B2 低层受控事务 MCP typed apply 契约

- `apply_compiled_agent_transaction` 对应的 `apply_transaction_v2` 已显式登记 session_id/approval_id，返回复用真实 `TransactionResult`，无额外包装。
- 失败回归先因审批参数缺失而红；修复后 r1、单项操作、结果解析与审批消费通过，关联 38 项回归通过。
- stdio 完成精确审批、session 完成、r1 和审计校验；未调用真实 provider。B2 继续剩余契约终审，整体目标不关闭。

### 2026-11-14 · B2 语义事务 MCP typed apply 契约

- `apply_agent_transaction` 输入显式包含必需的 session_id/approval_id，输出为 `AgentTransactionApplyResult(applied, assessment, TransactionResult | None)`；审批和编译链未改。
- 失败回归先因缺少两个审批参数而红；修复后真实 out→suction 连接、r2、结果模型解析通过，关联 37 项回归通过。
- stdio 完成精确 intent 审批、审批消费、session 完成、r2 和审计校验；未调用真实 provider。B2 继续剩余契约终审，整体目标不关闭。

### 2026-11-14 · B2 自动布局 MCP typed apply 契约

- `apply_auto_layout` 的输入新增可选 session_id，输出收敛为 `AutoLayoutApplyResult(applied, preview, TransactionResult | None)`；原布局算法、allow 权限与写路径不变。
- 失败回归先因 schema 缺 session_id 而红；修复后真实节点去重叠、r2、TransactionResult 解析通过，关联 35 项回归通过。
- 真实 stdio 验证 schema、session 绑定、重叠 0、r2 两项操作和审计链；未调用真实 provider。B2 继续剩余契约终审，整体目标不关闭。

### 2026-11-14 · B2 确定性整理 MCP typed apply 契约

- 审计发现 apply 输入漏登记 session_id、输出仅为泛型 object；新增 apply 专用输入与 `DraftingApplyResult`，保持原 Harness、allow 权限和唯一写路径不变。
- 失败回归先因 schema 缺 session_id 而红；修复后真实文字重叠整理、r2 和 TransactionResult 解析通过，关联 61 项回归通过。
- 真实 stdio 完成 schema 发现、session 绑定、r2 应用、两项操作与审计校验；未调用真实 provider。B2 继续核查自动布局等剩余契约，整体目标不关闭。

### 2026-11-14 · B3 相向仪表取压的宏观走廊

- S4 的罐右出、液位计左入在当前位置需要四折线；纯几何证明把仪表移到宿主外侧两个 stub 后，原路由器可稳定形成两折线。
- 材料化新增 attachment-aware 水平对齐，复用 governed 端口解析，保持 `tap_level → lower` 和拓扑；新增完整材料化与碰撞负例，均先红后绿，规则版本 `/5`。
- 冻结双新进程全部 digest/outcome/元素一致；所有可提交场景无图面 issue，S3 100、S4/S6 99.75。
- 后端 2066、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过；B3 与整体 AI-first 目标继续，未提交。

### 2026-11-14 · B3 回流环后继排名与多余绕行修复

- 真实 S6 证明两节点回流环的第二个节点与后继 V-102 同 rank，触发换 lane/reflow 和四折线；改为按前驱 SCC 节点数推进后继 rank。
- 新排名回归先红后绿；`LAYOUT_RULES_VERSION=deterministic-layout-rules/4`。S6 保持真实端口与四连接，99.75、图面 issue 0，cn_4 warning 消失；S4 既有 tap warning 不混改。
- 冻结 S1–S6 双新进程 digest/outcome/元素完全一致；后端 2064、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets/diff-check 通过。
- 验收曾误并行写共享 `dist`，已停止无效运行、确认并清理其测试子进程，再串行验收；未改应用代码掩盖测试问题。整体 AI-first 目标继续，未提交。

### 2026-11-14 · B2 MCP 语义源重连读取

- 新增只读 `get_nl_source`：共享 `NlSourceResult`，复用 REST 同一 handler，登记 registry/surface；不猜 revision/digest，不以历史源替代当前源。
- 失败回归先证明工具缺失，再验证空源、真实出图、新 MCP server 读取坐标并准备下一编辑；读取前后文档、历史、审计不变。
- 真实 stdio 双进程完成 r1 出图、重连读取、含 V-102 的 dry-run 改图预览，文档保持 r1、审计链有效；未调用真实 provider。
- 撤销/重做未直接暴露 MCP：现有人工 undo/redo 未把审批消费与历史写入原子合并，避免新增可重放的治理旁路。

### 2026-11-14 · B3 S6 回流端口朝向误报修复

- 以真实三步出图读取端口、法线和路由，定位 `cn_2` 并非端口/流向错误，而是质量规则把折线端点总位移误当进出方向。
- 新增先红后绿的 S6 几何回归与直线反向端口负例；仅水平直线检查相向端口，折线仍验实际首末段，没有删规则或降阈值。
- 冻结 S1–S6 真实复核：S6 四连接完整、revision 3、99.25 且通过；S2 仍明确拒绝端口歧义；冻结 corpus 未改。
- 后端 2062、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets 通过；B3/C4 与整体 AI-first 目标继续，未提交。

### 2026-11-14 · D2 精确 after 质量证据闭环

- `preview_transaction_evidence` 让 semantic diff 与内存 after 共用同一事务；非 dry pending 对 after 运行 DraftingEngine，质量回执绑定目标 revision、分数、gate 与阻断项。
- 待审批和提交结果均展示自动图面检查证据，明确不等于正式批准；格式异常显式报警，dry-run 空质量契约不变。
- 后端回归证明 pending 读取含 V-101/P-101 的 after 而真实文档仍为 r0；真实 shared 展示、审批、出图、撤销/重做通过。
- 后端 2060、前端 184、浏览器 84+1、shared 9/9、ruff/build/secrets 通过；D2 已关闭，整体 AI-first 目标不关闭，未提交。

### 2026-11-14 · D2 影响范围与启动/表单时序修复

- 待审批页新增直接/一跳关联影响范围，复用真实 semantic diff 与 ghost after；逐版本合并连接端点，截断明确提示，未关联对象不误报。
- 修复 `loadWorkspace` 过期响应覆盖显式切图及共享图例丢失；表单确认/跳过改为 `FormData` 读当前 DOM，保留空字段与清空语义。
- 新增纯函数退化回归和真实浏览器影响范围用例；属性用例重复 8 次、最终前端 184、浏览器 84+1、shared 9/9，构建/secrets 通过；未提交。
- D2 保持进行中：验证证据展示待补；整体 AI-first 目标不关闭。

### 2026-11-13 · B2 MCP 项目 ZIP 导出

- 新增 `export_project_package`：显式 evaluation_as_of + 完整成员 pins，复用 M12 打包/漂移守卫，返回前独立 verifier；不新增写路径。
- 回归证明 MCP/REST ZIP 字节一致、stale pin 拒绝、审计不变；真实 stdio 新进程导出 2 成员包，SHA-256 与 package verifier 通过。
- 后端 2059、前端 183、浏览器 83+1、shared 9/9、ruff/build/secrets 通过；未提交。B2 与整体 AI-first 目标继续保持进行中。

### 2026-11-13 · B2 MCP PDF/DXF 导出与字节身份

- 新增只读 `export_document`：复用既有 PDF/DXF handler，返回 base64、实际源 revision、SHA-256、文件名和 renderer 元数据；不写文档、不接收输出路径。
- MCP 会话验证 PDF 解码、DXF 与 REST 字节一致、无效 viewport 稳定拒绝和零工程写入；真实 stdio 新进程完成一页 PDF readback。
- 后端 2058、前端 183、浏览器 83+1、shared 9/9、ruff/build/secrets 通过；首轮一次 `item-properties` 偶发失败在原样单用例与全量重跑中通过，未改代码/测试；未提交。
- B2 保持进行中：项目包等剩余能力仍需核查；整体 AI-first 目标不关闭。

### 2026-11-13 · B1 模型语义输出边界复核

- 确认既有 raw-payload 几何拒绝、strict models、adapter 无损语义 digest 与负方回归已满足 B1，无需重复开发。
- `test_m7_diagram_adapter.py`、`test_m7_deterministic_placement.py`、`test_m7_layout_identity.py` 共 124 项通过；任务表关闭 B1，仅更新文档，未改生产代码。

### 2026-11-13 · B2 外部 Agent MCP 自然语言出图/改图

- 新增 MCP `draw_text_plan` / `edit_text_plan`，共享 REST typed request/result 与同一路由执行链，不复制规划、不新增写入旁路；registry 与 surface contract 同步登记。
- 四条失败回归先红后绿：工具/schema、dry-run 零写、精确审批提交与重放拒绝、第二句改图及 stale source 拒绝。
- 真实 stdio 新进程 + 本机 mock 验证 dry-run r0、审批后出图 r1、改图 r2、审计链有效；后端 2057、前端 183、浏览器 83+1、shared 9/9、ruff/build/secrets/diff-check 通过；未提交。
- B2 保持进行中：其余设备、连接、布局、检查、导出工具的一致性尚未因此自动完成；整体 AI-first 目标不关闭。

### 2026-11-13 · D2 待审批 NL 画布 before/after 预览

- 将待审批 exact-intent transaction 接入既有 ghost preview；新增/删除/更新对象直接叠加到画布，可定位受影响对象，提交后撤下。
- 模拟器补齐 NL `clear_document`、系统删除/重建和新增系统内对象支持；全部只在内存中执行，原图不改变。
- 真实浏览器验证待审批时出现“待审批自然语言预览”、r1 尚未同步，确认后 ghost 消失。前端 183、浏览器 83+1、shared 9/9、构建通过；后端本轮无改动；未提交。

### 2026-11-13 · D2 NL 审批接入真实 semantic diff

- 复用现有 preview/history diff，NL dry-run、pending 和 committed 均带同一事务的工程变更证据；不改变 approval intent，不新增写入面。
- 前端以中文新增/删除/修改/重排展示位号；M7 `properties.tag` 成为显示名回退。改图回归证明未涉及的 V-101/P-101 不被误报为新增。
- 后端 2053、前端 182、本地浏览器 83+1 skip、shared 9/9 通过。D2 保持进行中：visual diff 与更完整影响范围仍待补；未提交。

### 2026-11-13 · 前后端 Unicode 文字宽度对齐

- 用 `A⌚🙂` 暴露前端手写 CJK 正则低估 W/F 字符的问题；前端改为内嵌后端 Unicode 15.0.0 的 W/F 区间表，多行高度公式不变。
- 全码位对拍 1,114,112 项、0 差异；新增回归先红后绿。没有引入依赖或修改全局 TypeScript 配置。
- 前端 181、production/E2E build、本地浏览器 83+1 skip、shared 9/9 通过；后端本轮无改动，沿用当前树 2051 全量证据；未提交。

### 2026-11-13 · C4 越界文字的局部确定性修复

- 补齐 `ANNOTATION_OUT_OF_BOUNDS` 的真实对象 ID；M5 planner 新增单文字处理器，以最小网格位移移回画布，过大则拒绝。
- 真实 repair/oracle 验证只改变目标文字，保留其它文字，apply/undo/redo 证据完整；关联 123 项、后端全量 2051 项通过。
- 冻结 corpus 未改，未注册新 operator，不宣称 coverage promotion；C4 在任务表中保持“进行中”。B4 的整份 redraw 边界需另案设计，不直接换成元素补丁。

### 2026-11-13 · NL 写入断线后的真实状态恢复

- 真实浏览器用 `route.fetch()` 让后端提交 r1，再 `abort()` 丢弃响应；修复前页面只有 `Failed to fetch`，修复后恢复正常提交结果、画布和语义源。
- 仅接受当前 revision=`expected_revision+1` 且 source revision/spec digest 与批准 intent 完全一致；其它情况报告结果未知，不重放审批。
- 前端 180、production/E2E build、本地浏览器 83+1 skip、shared 9/9 通过；后端本轮无改动，沿用当前树 2050 全量证据；未提交。

### 2026-11-13 · S3 派生引线与标注统一几何

- 将 resolved attachment tap 在标注前送入统一正交路由；标注读取包含 tap 的全部线段，材料化复用已校验路径并精确回绑，缺路径直拒。
- 修复路由回退与最终校验不一致：仅首段可离开 source、末段可进入 target，中间段不得穿回本体；未知路由仍报错。
- A6：S3 真实提交、质量 100、无文字压线/端口出口错误；S4 首稿通过；首稿质量从 1/4 升至 3/4，覆盖仍 28/35，false-complete 0，修复 5/5，replay 6/6。
- 全量证据：后端 2050、前端 179、浏览器 83+1 skip、shared 8/8；S2 不猜 vessel 默认端口，留独立 Design Gate。

### 2026-11-13 · Wave 2 端口对齐与精度修复

- 用真实 A6 S1 复现 12 单位微段；在材料化阶段按相向水平端口对齐，而非用短折线掩盖。
- 修复归一化端口过早舍入导致的写入器精确锚点误差；新增对齐后碰撞守卫，会撞其它节点时放弃移动。
- A6 首稿质量通过从 0/4 提升到 1/4，false-complete 0、修复探针 5/5、replay 6/6；S3/S4/S2 仍待处理。
- 最终证据：后端 2045、前端 179、本地浏览器 83+1 skip、shared 8/8；所有改动未提交。

### 2026-11-13 · A6 冻结完成度基准

- 复用冻结 S1–S6，不改语料和历史 DI-1 报告；新增纯指标投影、真实 HTTP runner、本地 mock 和受控文字重叠修复探针。
- 当轮基线：覆盖 80%、false-complete 0、静默遗漏 7、首稿质量通过 0/4、修复 5/5、人工修正 0、replay 6/6。
- 修复 mock 候选选择、pending approval exact-intent 重发与组合端口选择器问题；所有评测仅 loopback。
- 当轮证据：后端 2042、前端 179、本地浏览器 83+1 skip、shared 8/8；所有改动未提交。
- 下一步进入 Wave 2；人工 usability 评价仍待 Owner，整体目标不完成。

### 2026-11-13 · 长文本布局复核收口

- 关闭重复 polish 改行/移动、leader 累积、drafting/M7 未换行、垂直裁切和浏览器证据不足五项 Important。
- 修复首次 relayout 回滚后要等下一次请求才重试的问题；仅在被回滚时重试，成功排布不重复执行。
- 新增画布内候选与 `ANNOTATION_OUT_OF_BOUNDS` 错误；M4 采用显式增量声明，不重写历史基线。
- 当轮证据：后端 2030、前端 179、本地浏览器 83+1 skip、shared 8/8；所有改动未提交。
- 下一步恢复 A6 frozen 完成度基准，不把本次布局修复当作整体目标完成。

### 2026-11-13 · A2 requirement ledger 与长文本布局

- 完成逐要求状态、原因码、对象证据、API/intent/session/UI 闭环； reviewer 的 5 个 Important 均已用测试关闭。
- 修复长中文标签与自由注释的宽度低估、无换行、重叠和越界；多行文本仍是单一可编辑对象。
- 当轮完整证据：后端 2021、前端 178、本地浏览器 82+1 skip、shared 8/8；全部改动未提交。
- 下一步是 A6 frozen 完成度基准，不把 A2 或本轮布局修复当作整体目标完成。

## 上一状态（2026-10-12 —— DI-1 技术阶段 CLOSED，人工评价仍待 Owner）

- DI-1 D1–D5（#91–#95）已合 main@8edd806，main CI 四绿；自然语言 text-plan/text-edit 为主力 NL 前门，plan-v2 为 experimental-only。冻结语料 S1–S6 replay 6/6，双一致，延迟阈值 median≤2000ms、max≤5000ms（实测 870/1972）。
- 当时未解除：drawing usability 人工评价槽位 PENDING_OWNER；WS3B / M9 Closeout / M10 FINAL ACCEPTANCE 挂起；DEPLOY 未授权；G4 泄放支路与 vessel 端口角色默认需独立 Design Gate。
- 历史 Gate 会话与过程证据以 `reports/di1-*` 为准，不因本轮 AI-first Wave 1 收尾而改写。
