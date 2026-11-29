# 内置标准 P&ID 图例库

P&ID-Agent 的内置图例库以工程语义为主：每个图例必须同时具备稳定 `key`、清晰中文名称、
声明式矢量图形和可验证的真实端口。图例不是截图贴图，人工编辑器、Agent、SVG/PDF/DXF
导出和拓扑检查读取的是同一份定义。

本轮图例整理参考了用户提供的单位图例截图，并采用以下公开标准的适用范围作为分类依据：

- [ISO 10628-2:2012](https://www.iso.org/standard/51841.html)：化工和石化流程图的图形符号；
- [ANSI/ISA-5.1-2024](https://www.isa.org/products/ansi-isa-5-1-2024-instrumentation-and-control-symb)：仪表与控制的符号和标识；
- [IEC 62424:2016](https://webstore.iec.ch/en/publication/25442)：P&ID 中过程控制工程请求的表达和数据交换。

这些图例是基于通用工程惯例的可编辑实现，不代表对任何标准的完整复制或认证。具体项目仍应以
单位制图规定、项目图例首页和设计审查要求为准。

## 库结构

- `backend/agentcad/data/symbols.json`：11 个历史内置 key，保持既有图纸兼容；
- `backend/agentcad/data/standard_symbols.json`：50 个标准化扩展图例；
- `backend/agentcad/data/flow_symbols.json`：流向与跨图连接图例；
- `backend/agentcad/data/gas_system_symbols.json`：59 个气路系统总图来源图例；
- `PID_AGENT_SYMBOL_PATHS`：单位级、项目级图例覆盖层。

加载顺序为“历史内置 → 标准扩展 → 流向连接 → 气路图例 → 环境变量路径 → 调用方追加路径”。后加载的相同 `key`
覆盖前一层，因此单位可以替换画法而不修改产品代码。气路图例使用独立的 `dwg_gas_` 命名空间，不覆盖既有 key，也不创建隐式别名或迁移。

标准扩展覆盖：

- 阀门与安全附件：截止阀、止回阀、安全泄放阀、蝶阀、针型阀、旋塞阀、三通阀、电动阀、
  电磁阀、隔膜阀、爆破片和阻火器；
- 旋转设备：容积式泵、真空泵和轴流风机；
- 换热设备：冷凝器、板式换热器、空冷器和电加热器；
- 容器与分离：卧式容器、立式分离器、开口槽、反应釜和排液罐；
- 过滤与混合：管道过滤器、篮式过滤器、筒式过滤器和搅拌器；
- 管件与附件：法兰、盲法兰、同心/偏心异径管、三通、软管、膨胀节、疏水器、孔板、
  八字盲板和管线断开标记；
- 排放与边界：地漏、开口漏斗、喷嘴、跨图连接符和放空至大气；
- 仪表：压力、温度和流量本地指示仪，以及就地液位计。PT、TT、FT、LT 变送器定义仅保留用于
  既有图纸兼容或显式源拓扑附件，不再作为 `instrument_tap` 的输出；即使模型显式请求变送器，
  语义编译器也归一化为无右侧信号线的本地指示仪。

截图中的运输车、轨道平台、钢桶推车等运动控制图元没有纳入 P&ID 核心库；它们更适合总图、
物流或机械布置图。这样可避免 Agent 在工艺流程图中误用与管道拓扑无关的设备。

## 气路系统总图来源图例

`gas_system_symbols.json` 来自用户提供的《气路系统总图.dwg》，源文件 SHA-256 为
`5e62ec5c691dacf7a03e52f9ee89497380c0e59a9d16cc4dd69b14d1e4959bd9`。使用本机
AutoCAD Core Console `X.60.M.161` 转为 DXF，再从**原始块定义或明确选择的源区域**提取。
它是单位参考图例，不是整张 CAD 的语义导入，也不代表完整标准符合性认证。

| 来源类型 | 数量 | 处理方式 |
|---|---:|---|
| 有中文设备名称的源区域 | 46 | 保留轮廓、内部分舱/填料/盘管；剔除文字、长管线、相邻阀门和仪表 |
| 实际使用的命名块 | 9 | 使用块局部几何，不复制展开后的世界坐标；圆弧保留为 SVG path |
| 完整未封块阀门装配 | 3 | 阀体、执行器/阀杆、填充和接点共同提取；碎片不单独入册 |
| 源仪表圆的压力语义派生 | 1 | 复用源圆形几何，独立声明压力变送器和 `process` 端口，不建立旧键别名 |

46 类命名设备逐项如下：

- 容器与盐处理：纯氩储罐、纯氦储罐A、缓冲罐、冷却盐充排罐、应急排盐罐、
  燃料盐溢流罐A、燃料盐泵A、冷却盐泵C、加压衰变罐A/B/C、钍燃料在线加料罐、
  铀燃料在线加料罐、增殖盐装料缓存罐、增殖盐卸料缓存罐、燃料盐装料缓存罐、
  燃料盐卸料缓存罐、熔盐混合罐、增殖盐溢流罐、增殖盐排盐罐、增殖盐泵；
- 过滤与吸附：粒子过滤器、颗粒过滤器、分子筛吸附床、氚水吸附分子筛、TF吸附床、
  氧捕集床、氚水还原床、活性炭延迟床、氚存储床、碘吸附床A/B、纯化器A、
  熔融碱洗涤、分子筛脱氚器；
- 塔器与分离：氚分离塔T101/T201/T102/T202、气泡发生器、气泡分离器、夹带分离器、
  氚气(HT/T2)捕集塔、Kr分离装置、C-14去除装置；
- 其他设备：气雾冷凝器、滞留盘管、膜压机、氧化排放装置。

命名块覆盖 `PDS2D-6Q1C15`、`PDS2D-6Q3C15`、`PDS2D-DIAPHRAGM ACTUATOR`、
`PDS2D-PROPORTIONING PUMP`、`PDS2D-DISC SINGLE-FUNC FIELD MOU`、`PDS2D-GLOBE VALVE`、
`PDS2D-CHECK VALVE`、`PDS2D-FAN OR BLOWER`、`PDS2D-PRESSURE REGULATOR`。循环风机A/B和
增压泵A/B等中文使用场景通过 `source.usage_labels` 回链到实际块，不另复制一个错误轮廓。
源块名与现场用途不一致时保留两种事实，不根据外形猜测新用途。

3 类完整未封块装配为 T 柄半填充隔离阀、立式膜片调节阀、斜置三通阀。它们标为
`source_assembly`；源图没有独立证明标准子型时，`semantic_status` 明确记录为
`geometry_verified_subtype_not_inferred`，Agent 不得将其自动提升为某种标准阀型。

### 几何、标签与端口

- 使用统一的局部坐标和等比缩放，CAD 的 Y 向上转换为 SVG 的 Y 向下；圆仍保持圆，
  原始块圆弧使用真正的 path 弧段。非块部件沿用导入器已经采样的曲线，不重新猜画。
- **不得把所有部件统一放大到同一宽度**：主要设备沿用最长边 120 单位，阀体采用最长边
  60 单位，保持源图阀体小于设备的工程比例。圆弧继续保留 0.002 单位的边界余量，
  因此 6Q1C15 的实际尺寸为 60.002 × 41.2539；端口和矢量形状同步缩放，不单独移动端口。
- 原始文字、设备名称和位号不嵌入图例；它们由 `SymbolElement.label` 或文档文字独立管理，
  继续经过现有文字去重叠与越界检查。
- `metadata.source` 记录源 SHA、源类型、标签/块名、实体句柄和归一化规则。
- `metadata.port_evidence` 逐端口记录 `source_contact / source_boundary /
  source_nearby_contact`、源实体及源坐标。`source_boundary` 只证明几何锚点，不冒充已验证的
  工程拓扑；`source_nearby_contact` 保留源图中的小间隙，不能静默宣称原图已经连通。
- 未证明方向的端口使用 `bidirectional`，实际流向由 `connector.flow_direction` 指定。
  膜片执行器与压力调节附件不编造工艺端口；仪表圆的过程连接为 `none`。
- 带圆弧的块保留 0.001 局部单位的曲线外框余量，避免归一化舍入造成越界。

### 专用图例的精确选择

这些图例仍在网页目录和 Agent 总目录中可见，但使用 `metadata.match_terms` 声明源名称、
必要的空格变体和稳定 key。`candidate_symbols` 不再让 `dwg_gas_` 专用图形仅凭“塔、泵、罐、
仪表”等泛称进入候选；明确写出源名称或 key 时才优先返回对应图例。通用缓冲罐继续使用旧的
通用候选池，源图胶囊轮廓可用 `气路图缓冲罐` 或稳定 key 显式选择。该规则不是隐藏图例，
也不是旧 key 的隐式别名。

源转换报告中的全局限制继续保留：128 个不可读 hatch 边界、7 个图案 hatch 跳过、104 个
旋转文字仅保留锚点。所选图例只使用成功解码的几何，不用实心填充伪造图案 hatch，也不把
这些全局告警隐藏成“无损转换”。

## 端口约定

- 直通设备和阀门通常使用 `in` / `out`；
- 泵使用 `suction` / `discharge`；
- 双介质设备区分 `process_*` 和 `utility_*`；
- 仪表区分 `process` 和 `signal`；
- 多接口容器使用 `feed`、`gas_out`、`liquid_out`、`vent`、`drain` 等语义名称；
- 边界或单端附件只声明真实可连接的一端，不为图形对称性编造端口。

端口的 `direction` 和 `medium` 会进入 Agent 提示目录、语义事务校验和最终 scene summary。
已有图纸一旦使用某个 `key` 或 `port_id`，后续修改应保持兼容，或提供显式迁移。

## 图例升级与显式迁移

单位和项目目录可以在新图例的 `metadata.migrations` 中声明旧 key 与端口映射；注册表只提供只读迁移查询，旧 key 不会变成隐式别名。实际升级通过既有 `replace_symbol` 语义事务完成，端口映射、锁定检查、审批、审计和撤销均保持有效。具体 schema 和错误码见 [`symbol-schema.md`](symbol-schema.md#显式图例迁移)。

本次没有为内置目录添加猜测性映射。历史缺失的 `pressure_transmitter` 仍按缺失处理，不能被静默换成指示仪；隐藏的 PT/TT/FT/LT 定义也继续保持原有可见性。只有目录明确声明兼容关系时，才允许按该声明迁移。

## 验收

```bash
source .venv/bin/activate
PYTHONPATH=backend pid-agent quality-harness
PYTHONPATH=backend pytest -q backend/tests/test_symbol_library.py backend/tests/test_dwg_symbol_library.py backend/tests/test_dxf_symbol_paths.py

cd frontend
npm test
npm run build
```

离线 quality harness 会动态扫描实际加载的全部图例，检查名称、分类、key、端口 ID、端口边界、
shape 字段和全库 SVG 渲染，并用真实端口完成 junction 拓扑和 Agent 事务验收。
