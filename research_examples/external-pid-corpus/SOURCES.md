# 外部 P&ID 语料来源总账（SOURCES）

> 2026-11-29 收集。治理约定：本目录全部是**研究原料**，不是真值语料；进入 golden corpus 必须走 M6 治理链（SemanticCandidate → review → confirmed → apply-v2）。评估报告见 `reports/external-pid-corpus-cad-ai-landscape.md`。

## dataset-pid-500/ — Dataset-P&ID（Digitize-PID, PAKDD 2021）

- 来源：论文 "Digitize-PID: Automatic Digitization of Piping and Instrumentation Diagrams"（arXiv:2109.03794）随文发布的公开数据集；原始托管于 Google Drive（文件夹 `1gMm_YKBZtXB3qUKUpI-LF1HE_MgzwfeR`）。
- 内容：500 张合成扫描 P&ID 图纸，每图 .npy 结构化标注（symbols / lines / lines2 / words / Table / KeyValue / linker）。
- 许可证：论文声明 "made available for public use"（首个公开 P&ID 数据集）；未见单独 LICENSE 文件，商用前建议邮件确认作者。
- 状态：~~gdown 下载中~~ 已放弃（Drive 大目录遍历 40+ 分钟仅落 76KB，两次尝试均失败）；该批图纸的图像+YOLO 标注已由 `digitize-pid-yolo` 镜像完整覆盖。若日后需要 .npy 结构化标注（lines/words/表格），建议在浏览器人工打包下载或联系作者。

## digitize-pid-yolo/ — Dataset-P&ID 的 YOLO 镜像（yunwoong7/digitize-pid-yolo）

- 来源：https://github.com/yunwoong7/digitize-pid-yolo
- 内容：同一批 500 张图的 PNG 图像 + YOLO 格式检测标注（32 类符号），`data.yaml` 类别清单。
- 许可证：仓库未附独立 LICENSE，权利跟随上游 Dataset-P&ID 的公开使用声明。
- 状态：已克隆。

## PIDQA/ — P&ID 问答数据集（mgupta70/PIDQA）

- 来源：https://github.com/mgupta70/PIDQA ，配套 Demo：PID-KnowledgeGraph-demo。
- 内容：500 张 Dataset-P&ID 图 × 128 问 = 64,000 条 QA（Simple/Spatial Counting、Spatial Connections、Value-Based），每条附 Cypher 查询；按图号引用 0–499。
- 许可证：CC0 1.0（自由使用）。

## wikimedia-commons/ — Wikimedia Commons 散图

- 来源：Commons API 搜索 "Piping and instrumentation diagram" / "P&ID" 及分类 `Category:Piping and instrumentation diagrams`。
- 内容：85 个文件（SVG 矢量为主 + 少量照片/PNG）。
- 许可证：逐文件见 `wikimedia-commons/LICENSES.tsv`（Public domain / CC0 / CC-BY 等混合）；CC-BY 族商用需署名。

## openpidl/ — 参考实现（openpid-com/openpidl）

- 用途：ISA 5.1 校验规则对拍、DEXPI/Proteus XML 双向转换参考。
- 许可证：仓库同时含 LICENSE 与 LICENSE.GPL，引用其代码前须先确认有效许可（双许可并存，以仓库声明为准）。

## Programmatic_PID/ — 参考实现（D-sorganization/Programmatic_PID）

- 用途：YAML→DXF/SVG 生成实现对照。
- 许可证：MIT。
