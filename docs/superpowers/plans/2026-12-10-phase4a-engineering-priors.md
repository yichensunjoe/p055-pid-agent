# Phase 4A 可审查工程先验与标准接管模板库实施计划

> 依据：Owner 2026-12-10「先修复 S2 和 S6，再进入 Phase 4」指令，以及 `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` §6.1。本文只展开既定设计，不扩大 Phase 4B/C 范围。

## 目标与边界

建立模型无关、版本化、带指纹的工程先验库。只有用户显式要求标准接管/标准阀组/安全附件，或未来项目 profile 显式启用时，才把已审查模板展开到 `DiagramSpec`；未触发、匹配冲突或证据不完整时不得静默添加设备。

- 复用 `DiagramSpec`、现有符号注册表、确定性布局与既有治理写入链，不新增数据库 schema 或第二写路径。
- 先验只表达已登记的局部模板，不冒充全行业标准，不自动批准、发布或提升工程确认状态。
- 离线蒸馏仅生成 `candidate_patterns.draft.json`；生产先验文件只能由人工审查后显式更新。
- 所有行为先 RED 后 GREEN；冻结 DI-1/M4/M5/M6 语料和历史报告不改写。

### Task 1: 版本化先验包与严格加载

**文件**
- 新增 `backend/agentcad/engineering_priors.py`
- 新增 `backend/agentcad/data/engineering_priors/process_hookup_patterns.json`
- 新增 `backend/tests/test_engineering_priors.py`

**接口**
- `load_engineering_prior_library(path=None, *, registry) -> EngineeringPriorLibrary`
- `library.fingerprint`：对去除指纹字段后的 canonical JSON 计算 SHA-256；文件声明值必须逐字节匹配。
- 五类模板均含 `pattern_id/domain/provenance/review_status/applies_to/sub_topology/port_bindings/default_layout_hint`。

**验证**
- 五类模板全部可加载，符号和端口真实存在，指纹可复算，顺序确定。
- 非 `approved_template`、未知字段、重复 ID、坏指纹、未知符号/端口、非法拓扑均 fail closed。
- 记录模板来源为已审查工程惯例模板，非通用强制标准；每个展开端口都有明确角色。

### Task 2: 显式触发、按需展开与透明记账

**文件**
- 修改 `backend/agentcad/m7_text_planner.py`
- 修改 `backend/agentcad/m7_requirement_ledger.py`
- 修改 `backend/agentcad/engineering_priors.py`
- 修改 `backend/tests/test_engineering_priors.py`

**接口**
- `expand_engineering_priors(spec, *, source, registry, library=None, utility_peer_targets=None) -> (DiagramSpec, list[EngineeringPriorUse])`
- 只在显式触发短语存在时匹配；同一连接/宿主多个模板可匹配时返回稳定歧义错误，不按声明顺序取第一个。
- 新对象使用确定性 ID 和唯一 `GEN-` 位号，继承原系统；原连接的介质、管线号和管径按模板证据传播，不编造缺失属性。
- 需求证据增加 `source="approved_engineering_prior:<pattern_id>"`、`prior_fingerprint` 与展开对象 ID。
- `text-plan` 与 `text-edit` 在各自合并后的 spec 上调用同一纯展开器；edit 保留原 base_spec 作为变更对账基线。

**验证**
- 未触发时 `spec` 逐项不变、无证据、无新增需求对象。
- 离心泵标准接管、并联双泵、控制阀旁路、容器仪表/安全附件、换热器公用工程各有真实展开用例。
- 多匹配、标签冲突、未知宿主和禁用模板不静默通过；重复展开幂等，fresh-process 结果字节一致。
- 至少一个泵模板经 `_finalize_spec_layout` 和真实 governed write 提交，拓扑、端口、审计和 undo/redo 通过。
- 换热器公用工程 OPC 必须绑定真实对端；没有项目对端证据时明确拒绝，不生成空 `target_document_id`，不为追求模板可提交而伪造跨页连接。

### Task 3: 离线候选蒸馏脚本

**文件**
- 新增 `scripts/distill_pid_patterns.py`
- 新增 `backend/agentcad/prior_distillation.py`
- 修改 `backend/tests/test_engineering_priors.py`

**接口**
- 从指定临时/审查库中的已确认文档统计相同局部符号序列，输出频次、源图 provenance、子图和常见位号形式。
- CLI 必须显式提供输入和输出路径；默认输出 `candidate_patterns.draft.json`，绝不覆盖生产先验库。

**验证**
- 未确认或缺证据输入不升级为候选；重复来源只计一次；输出双跑字节一致。
- 草案带 `review_status="candidate_draft"`，不能被生产加载器误收；生产目录指纹不变。
- 现场 148 图库只读；测试使用临时 SQLite。

### Task 4: Phase 4A 验收

- 相关新测试与 M7/NL/治理回归全绿，Ruff 和 `git diff --check` 通过。
- 重跑冻结 S1–S6，保持 35/35、107/107、zero-touch 6/6、manual ops 0。
- 后端全量、前端 185、production/E2E build、浏览器 88+1、shared 9、secrets 通过。
- 真实先验出图的 SVG/PDF/DXF readback 通过，语义 digest 只包含声明并审查过的展开，不包含文字或几何噪声。
- 更新项目/总库 HANDOFF 和踩坑记录；Phase 4A 独立提交，下一阶段为 Phase 4B 矢量 SVG 的 M6 治理化摄取。
