# Phase 4C · 自研五模态 P&ID 语料工厂验收

## 结果

已在 `research_examples/synthetic-multimodal-pid/` 生成 **500/500** 张样本，alignment failures 为 **0**。根清单 SHA-256：

`a688d64b3e42d7301de32a84fed86d0133cbb83c5e99e8aba9f62c1624e3944a`

每图包含：

- `semantic/`：`intent_spec`、去除时间戳的最终 Document、EngineeringGraph；`spec.json` 使用 `pid-agent.multimodal-semantic/2` 同时保存意图与最终真值。
- `vector/`：原生 SVG、DXF、DEXPI XML。
- `raster/`：真实 150/200 DPI clean PNG，以及 rotate、gaussian、salt_pepper、jpeg、monochrome、linewidth_paper 变体。
- `annotations/`：YOLO 0–143、COCO 1–144、端口、管线掩码、OCR、邻接边、逐变体仿射与源 PNG SHA-256。
- `qa/`：每图 34–50 个来自最终 Document/EngineeringGraph 的 PIDQA；alias schema 可读回，digest 覆盖实际交付题集。

## 数量与隔离

| 项目 | 实测 |
|---|---:|
| 样本 | 500/500 |
| train / val / test | 250 / 150 / 100 |
| 每家族 | 50 |
| 最终 Document 实际图例 | **144/144** |
| 实体数 | 6–14 |
| QA 数 | 34–50 |
| semantic/content/QA/raster 唯一摘要 | 各 500 |
| 文件 | 37,000 |
| PNG | 9,000 |
| 对齐变体标注集 | 4,000 |
| 总字节 | 3,718,785,377 |

`multi_sheet_opc` 是真实 OPC 入口/出口与并联泵链，和 `heat_exchanger_utility` 不再共用图纸。覆盖样本由已审查泵主管链加一个合法短链覆盖对象组成；无方向端口或零端口附件保留合法例外，不陈列孤立设备。

## 独立审计与复现

- 两份独立审计均通过：37,000 个文件的 SHA-256/字节数、格式、最终语义、实际类别、QA schema/digest、源 PNG、YOLO/COCO 映射及 4,000 个变体投影。
- 根清单字节一致，**两个完整目录递归比较逐字节一致**。
- 确定性子集 `[1,4,7,9,25,50,125,250,375,500]` 的 **750 个文件**直接读回比较一致。
- 已目检全部 **10 家族 × 8 栅格变体**，未发现图例框、端口或管线偏移；该目检只覆盖对齐与可读性，不等于工程批准。

审计证据：`.superpowers/sdd/2026-12-10-phase4c-multimodal-corpus/full-audit.json` 与 `replay-audit.json`，二者一致。

## 独立审查收口

独立 reviewer 初报 **4 Critical + 6 Important + 2 Minor**。全部 Critical/Important 已用 RED→GREEN 回归关闭，包括：

- val/test 重复与规范化去重；
- 最终 Document 语义、实际图例覆盖和合法覆盖拓扑；
- QA schema、均衡截断和交付 digest；
- YOLO/COCO 类别与真实图像路径；
- 同尺寸错图、裁切和陈旧标注拒绝；
- 真实 DPI、有效 seed、崩溃恢复与 hermetic CI 烟雾测试。

延期 Minor：

- 用合法五实体 fixture 替换已 vacuous 的 `el_aux_` 测试。
- 增加 ±1.5°、embedded instrument/OPC 手算 OCR/仿射及损坏掩码专项。

## 工程验证

- 后端：**2425 passed / 0 failed**；Ruff、质量门 **9/9**。
- 前端：**185 passed**，production/E2E 双 build。
- 浏览器：local **88 passed + 1 skipped**、shared **9/9**、secret scan 通过。
- M5：dev **24/24**、acceptance **72/72**、scale **5/5**、coverage 与 release-readiness 通过；真实模型 qualification 仍按既有记录处于外部 pending。
- CPython **3.11.15** 独立复算 corpus v2/v3 与全部 57 个冻结定义身份。

## 使用边界与下一步

生成目录、staging、恢复记录和 backup 均 git-ignored。这里是**合成研发语料**，不是人工 gold、校准证据或 M6 Final Acceptance；未复制 ArchCAD/openpidl 代码，未使用外部受限图纸或客户数据。

实现 `f63405f9f2657514ee03b1fe3e81bd60dc10cfe8` 已合入并推送 `origin/main`，CI run `48698278866` **4/4 全绿**。备份 `data/backups/pid-agent-pre-phase4c-20261211-100952.pidbak` 后部署，PID `90831`；健康检查通过，现场库保持 **148 图、schema v17、integrity ok、外键问题 0**，历史 SVG 哈希一致。停在 Phase 4C，不提前进入 Phase 5。
