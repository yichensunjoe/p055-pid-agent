# 单位图例 Schema

图例是独立于 Python 代码的 JSON 数据。一个文件可以包含多个符号：

```json
{
  "symbols": [
    {
      "key": "company_filter",
      "name": "单位标准过滤器",
      "category": "过滤设备",
      "description": "用于工艺气体精过滤，默认流向从左到右。",
      "width": 100,
      "height": 60,
      "ports": [
        {"id": "in", "name": "入口", "x": 0, "y": 30, "direction": "in"},
        {"id": "out", "name": "出口", "x": 100, "y": 30, "direction": "out"},
        {"id": "drain", "name": "排污", "x": 50, "y": 60, "direction": "out"}
      ],
      "shapes": [
        {"type": "line", "x1": 0, "y1": 30, "x2": 20, "y2": 30},
        {"type": "rect", "x": 20, "y": 5, "width": 60, "height": 50, "rx": 4},
        {"type": "line", "x1": 20, "y1": 10, "x2": 80, "y2": 50},
        {"type": "line", "x1": 80, "y1": 30, "x2": 100, "y2": 30},
        {"type": "line", "x1": 50, "y1": 55, "x2": 50, "y2": 60}
      ],
      "metadata": {
        "standard": "company-internal",
        "revision": "2026-A"
      }
    }
  ]
}
```

## 必填字段

| 字段 | 说明 |
|---|---|
| `key` | 稳定、唯一、适合 Agent 使用的英文标识。已有文档会引用它。 |
| `name` | 人员界面展示名称。 |
| `category` | 图例面板分类。 |
| `width` / `height` | 图例自身局部坐标范围。 |
| `shapes` | SVG 风格的声明式基础形状。 |

## shapes

支持：

### line

```json
{"type":"line","x1":0,"y1":20,"x2":40,"y2":20}
```

### polyline / polygon

```json
{"type":"polyline","points":[[0,0],[40,20],[0,40]],"closed":true}
```

### rect

```json
{"type":"rect","x":0,"y":0,"width":80,"height":50,"rx":4}
```

### circle

```json
{"type":"circle","cx":25,"cy":25,"r":20}
```

### path

```json
{"type":"path","d":"M 0 20 Q 40 0 80 20"}
```

### text

```json
{"type":"text","x":25,"y":30,"text":"PI","font_size":14,"anchor":"middle"}
```

## ports

端口是 Agent 自动连接和后续吸附功能的关键。

```json
{
  "id": "out",
  "name": "出口",
  "x": 100,
  "y": 30,
  "direction": "out",
  "medium": "process"
}
```

`direction` 支持：

- `in`
- `out`
- `bidirectional`
- `none`

`medium` 可以使用单位自己的分类，例如：

- `process`
- `instrument_air`
- `cooling_water`
- `signal`
- `electrical`

## 来源与端口证据

从单位 DWG/DXF 提取的图例除了图形，还必须能回溯来源。`gas_system_symbols.json` 使用：

- `metadata.source`：`filename`、`sha256`、`kind`（`block_definition / source_region /
  source_assembly`）、`label` 或 `block`、`geometry_handles`、`normalization`；命名块的中文使用场景
  另记 `usage_labels / usage_label_handles`，不用复制一个同名但错误的轮廓。
- `metadata.port_evidence`：每项包含 `port_id`、`kind`、`source_handles`、`source_point`。
  `source_contact` 表示实际接点，`source_boundary` 表示经复核的几何边界锚点，
  `source_nearby_contact` 表示源图存在小间隙的邻近接点。它们是来源证据，不等于自动推断工程流向。
- `metadata.match_terms`：可选的显式选择词条，包含源名称、必要空格变体和稳定 key。
  带该字段的专用图例不参与“塔、泵、罐、仪表”等泛称的隐式候选扩张；词条命中时，
  `candidate_symbols` 只返回这些明确匹配的专用图例。未声明该字段的既有目录仍按原提示表工作。
- `metadata.labels: "not_embedded"`：标签和位号不固化在图例 shape 中，由文档对象独立携带。
- `metadata.source.normalization`：记录局部几何的归一化规则，不能用“所有部件同一宽度”
  抹掉工程比例。当前气路目录版本为 `2026.11-B`：主要设备最长边 120，阀体最长边 60；
  图例宽高、矢量形状和端口必须同步缩放，不能只缩小外框或单独移动接点。
- `metadata.derived_from`：可选的语义派生来源。`dwg_gas_pressure_transmitter` 复用
  `dwg_gas_field_instrument_disc` 的源圆形几何，另声明压力变送器语义，支持宿主 `tap_pt` 到仪表
  `process` 的真实附件。它不是历史 `pressure_transmitter` 键的别名，也不改变原通用仪表圆的语义。
- `gas_system_topology.json`：与图例分离的局部源拓扑证据，只按精确 symbol key 对展开经复核的设备关系，
  记录源 SHA、真实端口、文字/实体句柄。补充对象的位号用 `GEN-` 明示为本次生成；未知介质、管线号、
  管径和边界不猜测。DN 标注是绑定连接器的独立 `connection_diameter` 文字，不写进管线号。

专用图例仍须通过全库边界、SVG/DXF 渲染、端口唯一性和真实事务验收；来源元数据不是绕过
质量门的理由。几何锚点的 `direction="bidirectional"` 不代表固定流向，流向由连接器表达。
只有明确声明的 `metadata.migrations` 才能驱动历史替换，源图名称或外观相似都不是迁移依据。

## 覆盖规则

`SymbolRegistry` 按加载顺序合并图例。后加载文件中的相同 `key` 会覆盖前面的定义，因此可以：

1. 保留内置图例作为开发占位；
2. 加载单位级图例覆盖内置图例；
3. 再加载项目级图例覆盖单位默认值。

## 显式图例迁移

当新版本必须改变稳定 key 或端口 ID 时，在**新图例**的 `metadata.migrations` 中声明来源和端口映射：

```json
{
  "key": "company_filter",
  "name": "单位标准过滤器 V2",
  "category": "过滤设备",
  "width": 100,
  "height": 60,
  "ports": [
    {"id": "in", "name": "入口", "x": 0, "y": 30, "direction": "in"},
    {"id": "out", "name": "出口", "x": 100, "y": 30, "direction": "out"}
  ],
  "shapes": [
    {"type": "line", "x1": 0, "y1": 30, "x2": 100, "y2": 30}
  ],
  "metadata": {
    "migrations": [
      {"from": "legacy_filter", "port_mapping": {"inlet": "in", "outlet": "out"}}
    ]
  }
}
```

- `from` 是已经退出当前目录的旧 key，`to_key` 由声明所在的现行图例决定；一个旧 key 只能迁移到一个目标，且不能与任何现行 key 冲突。
- `port_mapping` 是旧端口 ID → 新端口 ID 的显式映射，每个目标端口必须真实存在。缺少已连接旧端口的映射时，既有 `replace_symbol` 编译会拒绝，不能猜一个端口。
- `SymbolRegistry.migration_for(old_key)` 返回带 `from_key / to_key / port_mapping` 的只读 `SymbolMigration`；`list_symbols` 与 Agent 提示目录也携带这些声明。
- 迁移声明**不是别名**：`get(old_key)` / `exists(old_key)` 不会因此接受旧 key，旧 key 也不进入新图例候选。加载目录时，`SYMBOL_MIGRATION_CONFLICT`、`SYMBOL_MIGRATION_INVALID` 和 `SYMBOL_MIGRATION_PORT_INVALID` 会拒绝无效声明。
- 相同 key 的后加载覆盖定义不继承前一层的迁移声明；需要保留迁移时必须在新覆盖层中重新声明。

实际改图复用 `replace_symbol`，将查询到的 `to_key` 和 `port_mapping` 传入既有语义事务，继续经过端口校验、权限审批、审计和撤销/重做。没有显式声明的旧 key 不能根据名称或图形相似度自动替换。

## 从参考图片替换

收到单位图例参考图后，建议按以下步骤处理：

1. 确认每个符号名称和语义；
2. 确认连接口及默认流向；
3. 把图片重绘为标准局部坐标；
4. 保持稳定 `key`；
5. 加入图例预览和 SVG 导出测试；
6. 用单位典型流程做一次 Agent 生成验收。
