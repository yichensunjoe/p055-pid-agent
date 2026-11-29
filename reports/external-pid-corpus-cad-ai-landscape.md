# 外部 P&ID 语料与 CAD-AI 开源版图调研评估

> 2026-11-29 · 应 Owner 要求：①大量下载 P&ID 图纸供引擎学习读图/理解图；②评估 ArchiAI-LAB/ArchCAD 及其他 GitHub 项目对「底层 harness 少人工调整输出工程级 CAD」的帮助。
> 语料落盘位置：`research_examples/external-pid-corpus/`（按 M6 治理约定：第三方原料只进研究目录，不进 golden corpus / catalogue / fixtures）。

## 一句话结论

- **读图语料**：真正能批量下载的公开 P&ID 图纸 ≈ Digitize-PID 500 张合成扫描图（图像+YOLO 标注）+ Wikimedia Commons 85 个文件（含 SVG 矢量）+ PIDQA 6.4 万条问答对。真实工程图纸没有公开 bulk 源（涉及厂方保密），"真实感"路线 = 合成渲染 + 脱敏历史项目（Charter Golden Drawings 第 10 类已预留）。
- **ArchCAD**：不能直接商用（HF 数据集 gated + CC-BY-NC-4.0 + 建筑图纸域），但它的「五模态严格对齐」数据构建方法和 DPSS 双路符号检测架构，是我们给 import-cad 做符号检测时可以直接照搬的方法论。
- **最有移植价值的项目不是 ArchCAD，是 openpidl**：ISA 5.1 校验规则集 + DEXPI/Proteus XML 双向互操作，正好补我们 validator 的规则交叉核对与交付互操作两块。
- text-to-CAD 明星项目（Text2CAD/CADAM/Zoo 系）全是**机械 3D**，对我们 2D 原理图引擎几乎没有可搬代码，但其「契约驱动 + 闭环验证」架构理念与我们 Charter 的 semantic-first/tool-mediated/deterministic validation 完全一致——说明我们的底层路线已经是社区验证过的正确方向。

## 1. 已下载语料清单

| 来源 | 内容 | 规模 | 许可证 | 引擎用途 |
|---|---|---|---|---|
| `dataset-pid-500/`（Digitize-PID，PAKDD 2021） | 500 张合成扫描 P&ID 图纸（.npy 逐图结构化标注） | 500 sheets | 论文声明公开使用 | 图像+YOLO 标注已由 yolo 镜像覆盖；.npy 结构化标注待补（Drive 通道已放弃，见 SOURCES.md） |
| `digitize-pid-yolo/`（yunwoong7 镜像） | 同一 500 张的图像 + YOLO 检测标注（32 类） | 2.1GB / 500 图 | 跟随上游 Dataset-P&ID 公开声明 | 直接微调目标检测器；零预处理 |
| `PIDQA/`（mgupta70） | 64,000 条 P&ID 问答对（计数/空间/连接/数值 4 类）+ Cypher 图查询 | 500 图 × 128 问 | CC0 | 训练/评测「理解图纸」的多模态问答与验收 judge |
| `wikimedia-commons/` | 85 个文件，多为 SVG 矢量 P&ID + 部分实景照片 | 76MB | 逐文件记录在 LICENSES.tsv（多为 PD/CC） | SVG 矢量图可直接进引擎语义层做对照解析 |
| `openpidl/`（参考实现） | PIDL DSL 编译器 + ISA 5.1 校验器 + DEXPI 转换器 | ~千行级 | 见仓库（GPL+商用双许可文件并存，引用需注意） | 校验规则交叉核对；DEXPI 导出互操作参考 |
| `Programmatic_PID/`（参考实现） | YAML→DXF/SVG 的 P&ID 生成器 | 轻量 | MIT | 符号集与版面对照；不构成技术领先参考 |

## 2. ArchCAD（ArchiAI-LAB/ArchCAD）评估

- **是什么**：NeurIPS 2025，ArchCAD-400K 建筑 CAD 数据集 + DPSS（双路全景符号检测）基线，HF 托管，40K 样本、5 模态对齐（矢量/栅格/标注/文本/问答）。
- **对我们的帮助**：
  1. 方法层面：「矢量 CAD 原生标注 + 严格多模态对齐」正是我们构建自己 P&ID 多模态语料该抄的作业（我们引擎天生产矢量，比他们有优势）；
  2. DPSS 双路架构（几何结构路径 + 视觉路径）可直接用于 import-cad 的符号检测器设计。
- **红线**：HF 数据集 **gated（人工审批）+ CC-BY-NC-4.0（非商业）**；且是**建筑平面图**域，符号体系与 P&ID 完全不同。结论：代码可读、方法可抄、**数据不能进我们的任何交付链**。

## 3. 其他 GitHub 项目逐项

- **openpidl**（openpid-com/openpidl）——「Terraform for P&IDs」：YAML DSL（auto/fixed/guided 三种布局模式）、ISA 5.1 校验器（tag 格式、悬空连接、控制阀规则、仪表回路完整性）、NetworkX 图引擎、**DEXPI/Proteus XML 双向转换**。与我们的 semantic-first + deterministic validation 同构。可直接借鉴：①ISA 5.1 规则清单与我们 validator 逐条对拍；②DEXPI 导出可大幅提升「工程级交付」的互操作含金量。
- **mgupta70/PIDQA** + Dataset-P&ID：首个公开 P&ID 数据集与配套问答集（见上表）。CC0 可自由用。
- **D-sorganization/Programmatic_PID**：YAML→DXF 生成器（ezdxf），功能远弱于我们（无治理/审计/版本），MIT，可当符号/版面参考，无需深入。
- **Text2CAD（SadilKhan，NeurIPS'24 Spotlight）/ CADAM（5.5k★）/ earthtojake/text-to-cad（27.7k★）/ Zoo 系**：全部面向机械 3D CAD，与 P&ID 原理图不同域，代码不可搬；理念一致（NL→参数化→确定性执行→验证闭环）。
- **MLYengineering/Text2CAD**：契约驱动 + FreeCAD headless + 闭环评估，「engineering pipeline not a prompt demo」——与我们 Charter 同一哲学，可作为对外表述的参照。
- **U-C4N/Autocad-MCP**：AutoCAD 的 MCP server（240+ 工具）。思路是把 CAD 当 agent 的工具面；我们是「自有引擎即工具面」，不依赖 AutoCAD，无需引入，但其工具粒度划分有参考价值。
- **Digitize-PID 生态**：rcplanttalk/Digitize-PID-Viewer（500 图 YOLO 标注的 Web 查看器）、yunwoong7/digitize-pid-yolo（同上数据 git 化）——我们已通过后者拿到数据。

## 4. 建议的落地动作（按价值/成本排序）

1. **用 digitize-pid-yolo 微调一个 P&ID 符号检测器**，挂到 `import-cad` 管线做「扫描图→符号框→候选语义」，走 M6 治理链（candidate→review→confirmed→apply-v2），不让它直写工程模型——完全符合既有 M6 契约，零架构改动。
2. **引入 PIDQA 式问答对做读图验收**：用 500 图+问答格式做模板，对我们自己引擎生成的图纸自动出题（设备数/连接关系/位号数值），形成「生成→读回→问答校验」的闭环 judge，替代部分人工审图。
3. **与 openpidl 的规则集对拍**：把 ISA 5.1 校验清单与我们 validator 逐条比对，缺哪条补哪条（低成本高确定性收益）。
4. **DEXPI 导出**：参考 openpidl 的 DEXPI writer 增加导出，让交付包直接被 AVEVA/Intergraph 生态读取——这是「工程级」最直观的外化证据之一。
5. **自建矢量多模态语料**（学 ArchCAD 方法）：用引擎本身批量渲染 DiagramSpec 变体（加噪声/退化）→ 矢量+栅格+标注+QA 四模态对齐，形成可持续再生的 in-domain 语料，弥补 500 张合成图与真实图纸的域差。

## 5. 治理与许可证注意

- `research_examples/` 内一切数据**不是真值**：进入 golden corpus 必须经过 M6 治理链（SemanticCandidate → review decision → confirmed finding → apply-v2）。
- ArchCAD 数据集（CC-BY-NC + gated）**禁止**进入本项目任何代码/测试/交付物；仅方法层面的借鉴。
- Wikimedia 逐文件许可证见 `wikimedia-commons/LICENSES.tsv`；商用前需复核 CC-BY 族署名要求。
