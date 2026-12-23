# P&ID-Agent（E001-流程图引擎）GB 标准图例全量核查与改造清单

本文档对当前引擎内置的 4 个图例库文件（共计 **148 个 `symbol_key`**，其中 144 个可见、4 个隐藏）进行逐项几何核查，并给出可直接供多 Agent 分工执行的 GB 标准化修改方案。

## 1. 目标现行国家标准（GB/T）与配套行业标准基线

国内目前未将 `ISO 10628-2` 单独转化为单一化工国标，工业工艺流程图（PFD / P&ID）图例由以下**现行有效**国家标准及配套行业标准共同界定：

1. **GB/T 36290.2-2018《电站流程图 第2部分：图形符号》** 及 **GB/T 36290.1-2020《第1部分：制图规范》**（现行，等同采用 `ISO 14084-2:2015`，属 `ISO 14617` 共有应用标准；国家电力投资集团 SPIC、中核武汉、西南电力设计院等参与起草，作为本引擎首要标准基线）。
2. **GB/T 20063.1~12-2006** 及 **GB/T 20063.13~15-2009《简图用图形符号》**（现行，等同采用 `ISO 14617` 系列，涵盖第 3 部分连接件、第 4 部分执行器、第 5/6 部分测量控制装置与功能、第 8 部分阀与阻尼器、第 9 部分泵/压缩机/鼓风机、第 11 部分热交换器和热发动机器件、第 12 部分分离/净化/混合装置）。
3. **GB/T 6567.1~5-2008《技术制图 管路系统的图形符号》**（现行，涵盖基本原则、管路、管件、阀门和控制元件）。
4. **GB/T 36489-2018《空气分离设备流程图图形符号和文字代号》**（现行，涵盖精馏塔、冷箱、吸附器、纯化器、换热器、膨胀机、低温阀门等气路系统符号）。
5. **GB/T 2625-1981《过程检测和控制流程图用图形符号和文字代号》** 及 **GB/T 4270-1999《技术文件用热工图形符号与文字代号》**（现行国标；现代 DCS / SIS 仪表符号与大型塔釜静设备轮廓同步配套现行行标 **HG/T 20505-2014**、**HG/T 20519-2009**、**SH/T 3101-2017** 及公用给排水国标 **GB/T 50106-2010**）。
6. **排雷边界**：**GB/T 1526-1989**（等同 `ISO 5807`）属于**软件与信息处理流程图**标准（菱形判断框、平行四边形 I/O 框等），严禁混入工业管道 P&ID 设备图例目录；平面流程简图中严禁混入 3D 等轴测立体透视块。

## 2. 涉及代码文件与 Agent 修改红线

### 2.1 核心文件路径
- `backend/agentcad/data/symbols.json`（11 项历史核心内置图例）
- `backend/agentcad/data/standard_symbols.json`（76 项标准扩展图例）
- `backend/agentcad/data/flow_symbols.json`（2 项跨页接续旗标图例）
- `backend/agentcad/data/gas_system_symbols.json`（59 项《气路系统总图.dwg》提取图例）
- `backend/agentcad/symbols.py`（`HIDDEN_BUILTIN_SYMBOL_KEYS` 隐藏目录控制、`port_side` 边界判定与 `as_prompt_catalog` 提示词生成）
- `backend/agentcad/engineering_sheet_composer.py`（`_DEFAULT_LEGEND_SYMBOL_CATALOG` 与 `compose_dttn_symbol_legend_sheet` A1 图例说明图合成器）
- `scripts/render_dttn_symbol_gallery.py`（4 张 `@96DPI` 图例总览白底对比图实渲脚本）

### 2.2 修改硬约束（防回归必读）
1. **Key 与端口向后兼容**：重绘既有图例的 `shapes` 时，必须保留原 `key`、原端口 `id`、`direction`、`medium` 及端口所在边（`port_side` 要求端口距最近边界 `<= max(1.0, min(width, height) * 0.08)`，唯一特例是修复 `sight_glass` 缩进框内的违规端口）。不得建立隐式旧 key 别名；如需下架非标图元，优先写入 `backend/agentcad/symbols.py` 的 `HIDDEN_BUILTIN_SYMBOL_KEYS` 以免破坏历史存档图纸反序列化。
2. **`M7_FROZEN_KEYS` 尺寸冻结保护**：`buffer_tank`、`cylinder_vessel`、`fractionation_column`、`positive_displacement_pump` 位于 M7 冻结集合中，修改内部 `shapes`（如补 `#FFFFFF` 白底遮罩）时**严禁改动其 `width`、`height` 和 `ports` 坐标**；若隐藏 `cylinder_vessel`，需同步检查 M7 与图例目录相关单测断言。
3. **DTTN 院标双层线宽与白底规范**：
   - 所有封闭设备/阀体外壳必须填充 `"fill": "#FFFFFF"` 白底遮罩，防止背景网格或交叉管线穿透腔体（常闭实心黑阀瓣、盲板实心端等黑色实心特征除外）；
   - 外轮廓不单独写细线宽（继承标准 `1.32 px` / `0.35 mm`），内部构件线（换热折线、塔盘、填料网、搅拌桨、执行器细杆、仪表分界线）统一显式设置 `"stroke_width": 0.76`（`0.20 mm`）；
   - 保持 `15.6:1` 面积视觉层级：主工艺设备最长边 `80~150`，在线紧凑阀门宽 `36~60`，仪表泡 `36~42`。
4. **现场数据库隔离与视觉闭环验收**：严禁读写在线 `data/pid-agent.db`。每次改完必须绑定临时库执行单测、离线质量门与 4 张图例总览 PNG 实渲肉眼核验：
   ```bash
   PYTHONPATH="$PWD/backend" .venv/bin/python -m ruff check backend scripts
   PYTHONPATH="$PWD/backend" PID_AGENT_DATABASE_PATH="/tmp/pid_gb_audit_$$.db" \
     .venv/bin/python -m pytest backend/tests -q --tb=short
   PYTHONPATH="$PWD/backend" PID_AGENT_DATABASE_PATH="/tmp/pid_gb_qh_$$.db" \
     .venv/bin/pid-agent quality-harness
   PYTHONPATH="$PWD/backend" PID_AGENT_DATABASE_PATH="/tmp/pid_gb_gal_$$.db" \
     .venv/bin/python scripts/render_dttn_symbol_gallery.py --output-dir /tmp/gb_gallery_$$
   rm -f /tmp/pid_gb_audit_$$.db* /tmp/pid_gb_qh_$$.db* /tmp/pid_gb_gal_$$.db*
   ```

## 3. 全量 148 项图例总览统计

| 分类组别 | 数量 | 所在文件 | 改造动作摘要 |
| :--- | :---: | :--- | :--- |
| **第一组：图形已符合 GB 标准** | **50 项** | `symbols.json` / `standard_symbols.json` / `flow_symbols.json` | 保留几何图形；修正其中 **6 项**过期 `description` 文案，给 **2 项** M7 容器补 `#FFFFFF` 白底 |
| **第二组：对象合法但画法非标，需重画图形** | **27 项** | `symbols.json` / `standard_symbols.json` | 保持 `key` 与端口兼容，按 GB 几何规则重绘 `shapes` 并同步 `description` |
| **第三组：非工业 P&ID 图例 / 软件框图 / 旧隐藏项** | **12 项** | `symbols.json` / `standard_symbols.json` | 清理或隐藏 `基础图元` 里的软件框图与 3D 块；修正六边形/安全框与云线职责 |
| **第四组：`dwg_gas_*` 气路 DWG 提取图例** | **59 项** | `gas_system_symbols.json` | 隐藏 13 项美标 `PDS2D` 老块与散线阀；46 项专用设备抽离为项目扩展包并修 3 处分类/空框错误 |
| **合计** | **148 项** | 全部 4 个内置 JSON | 100% 覆盖无遗漏 |

## 4. 第一组：本身图形已符合 GB 标准的图例清单（共 50 项）

以下 50 项的当前 `shapes` 几何画法已符合现行 GB（或与 GB 兼容的化工/石化制图规范）。**不需要改动几何轮廓**，仅需勾选完成表内标出的 **6 处过期 `description` 文案修正** 和 **2 处 `#FFFFFF` 白底补齐**：

### 4.1 需同步修正文案或补白底的 8 项（图形本身合格）
- [ ] 01. `ball_valve`（球阀，`symbols.json`，`60×40`）：当前 `shapes` 已是符合 `GB/T 20063.8 / 36290.2` 的“对顶双三角 + 中心白底圆 `r=4.6` + T 形手柄”，但 `description` 仍残留旧文案 `"球阀。GB/T 6567.4-2008 图形：圆形 + 两条对角斜线。"` → **将 `description` 更新为当前真实双三角嵌圆画法**。
- [ ] 02. `gate_valve`（闸阀，`symbols.json`，`60×50`）：当前 `shapes` 已是符合 `GB/T 20063.8 / 50106` 的“对顶双三角 + 中间贯穿竖闸板线 + T 形手轮” → **更新 `description` 补充中心竖闸板线与手轮说明**。
- [ ] 03. `globe_valve`（截止阀，`standard_symbols.json`，`39×26`）：当前 `shapes` 已是符合 `GB/T 20063.8 / 50106` 的“对顶双三角 + 中心实心黑圆点 `r=3` + T 形手轮”，但 `description` 仍残留 `"小圆阀体 + 两端连接线"` → **将 `description` 更新为双三角嵌实心黑圆点画法**。
- [ ] 04. `safety_relief_valve`（安全泄放阀，`standard_symbols.json`，`40×45`）：当前 `shapes` 已是符合 `GB/T 6567.4 / 20063.8` 的“下进右出角式双三角 + 顶部垂直弹簧折线”，但 `description` 仍写 `"左上弹簧折线 + 箭头"` → **同步修正 `description`**。
- [ ] 05. `plug_valve`（旋塞阀，`standard_symbols.json`，`40×22`）：当前 `shapes` 已是符合 `GB/T 20063.8` 的“对顶双三角 + 中心菱形塞体 + T 柄” → **更新 `description` 补充中心菱形塞体说明**。
- [ ] 06. `gas_tank`（立式储罐，`symbols.json`，`90×140`）：符合 `GB/T 20063.12 / 36290.2` 立式椭圆封头储罐 → **去掉 `description` 中的 `"占位图例"` 字样**。
- [ ] 07. `buffer_tank`（缓冲罐，`standard_symbols.json`，`70×100`，`M7冻结`）：符合 `GB/T 20063.12` 标准胶囊形压力容器，**严禁改宽高与端口** → **仅给外轮廓 `path` 补上 `"fill": "#FFFFFF"` 白底遮罩**。
- [ ] 08. `fractionation_column`（精馏塔，`standard_symbols.json`，`70×160`，`M7冻结`）：符合 `GB/T 20063.12 / 36489` 板式精馏塔（塔体 + 4 层水平塔盘 + 裙座），**严禁改宽高与端口** → **仅给外轮廓 `path` 补上 `"fill": "#FFFFFF"` 白底，并将 4 条内部塔盘线设 `"stroke_width": 0.76`**。

### 4.2 图形与文案均合格、直接保留不动的 42 项
- **阀门与安全附件（10 项）**：
  - 09. `control_valve`（调节阀，`symbols.json`，`GB/T 20063.4+8`）
  - 10. `check_valve`（止回阀，`standard_symbols.json`，`GB/T 6567.4 / 20063.8`）
  - 11. `angle_valve`（角阀，`standard_symbols.json`，`GB/T 6567.4 / 20063.8`）
  - 12. `three_way_valve`（三通阀，`standard_symbols.json`，`GB/T 6567.4 / 20063.8`）
  - 13. `three_way_control_valve`（三通调节阀，`standard_symbols.json`，`GB/T 20063.4+8`）
  - 14. `pressure_reducing_valve`（自力式减压阀，`standard_symbols.json`，`GB/T 20063.8 / 36290.2`）
  - 15. `motor_operated_valve`（电动阀，`standard_symbols.json`，`GB/T 20063.4 / HG/T 20519`）
  - 16. `solenoid_valve`（电磁阀，`standard_symbols.json`，`GB/T 36290.2 / HG/T 20505`）
  - 17. `rupture_disc`（爆破片，`standard_symbols.json`，`GB/T 20063.8 / 36290.2`）
  - 18. `flame_arrester`（阻火器，`standard_symbols.json`，`GB/T 20063.8 / 36290.2`）
- **管件、管道附件与排放跨页边界（16 项）**：
  - 19. `flange_pair`（法兰连接，`standard_symbols.json`，`GB/T 6567.3 / 20063.3`）
  - 20. `blind_flange`（盲法兰，`standard_symbols.json`，`GB/T 6567.3 / 20063.3`）
  - 21. `concentric_reducer`（同心异径管，`standard_symbols.json`，`GB/T 6567.3 / 20063.3`）
  - 22. `eccentric_reducer`（偏心异径管，`standard_symbols.json`，`GB/T 6567.3 / 20063.3`）
  - 23. `pipe_tee`（三通管件，`standard_symbols.json`，`GB/T 6567.3`）
  - 24. `flexible_hose`（挠性软管，`standard_symbols.json`，`GB/T 6567.2 / 20063.3`）
  - 25. `metal_expansion_joint`（金属膨胀节，`standard_symbols.json`，`GB/T 6567.3 / 20063.3`）
  - 26. `orifice_plate`（孔板，`standard_symbols.json`，`GB/T 2625 / 20063.5`）
  - 27. `spectacle_blind_open`（通位八字盲板，`standard_symbols.json`，`GB/T 36290.2 / HG/T 20519`）
  - 28. `spectacle_blind_closed`（盲位八字盲板，`standard_symbols.json`，`GB/T 36290.2 / HG/T 20519`）
  - 29. `line_break`（管线断开标记，`standard_symbols.json`，`GB/T 6567.2`）
  - 30. `open_funnel`（开口漏斗，`standard_symbols.json`，`GB/T 50106 / 36290.2`）
  - 31. `floor_drain`（地漏，`standard_symbols.json`，`GB/T 50106`）
  - 32. `spray_nozzle`（喷嘴，`standard_symbols.json`，`GB/T 20063.12`）
  - 33. `off_page_connector_in`（OPC IN 跨图入口，`flow_symbols.json`，`GB/T 36290.1 / SH/T 3101`）
  - 34. `off_page_connector_out`（OPC OUT 跨图出口，`flow_symbols.json`，`GB/T 36290.1 / SH/T 3101`）
- **换热设备（7 项）**：
  - 35. `heat_exchanger`（换热器，`symbols.json`，`GB/T 20063.11 / 36290.2`）
  - 36. `heat_exchanger_horizontal_shell`（双横向管壳式换热器，`symbols.json`，`GB/T 20063.11 / HG/T 20519`）
  - 37. `condenser`（冷凝器，`standard_symbols.json`，`GB/T 20063.11`）
  - 38. `plate_heat_exchanger`（板式换热器，`standard_symbols.json`，`GB/T 20063.11 / 36290.2`）
  - 39. `spiral_plate_heat_exchanger`（螺旋板式换热器，`standard_symbols.json`，`GB/T 36290.2 / HG/T 20519`）
  - 40. `air_cooler`（空冷器，`standard_symbols.json`，`GB/T 20063.11 / HG/T 20519`）
  - 41. `electric_heater`（电加热器，`standard_symbols.json`，`GB/T 20063.11 / 36290.2`）
- **过滤分离、混合、鼓风机与就地液位计（9 项）**：
  - 42. `inline_filter`（管道过滤器，`standard_symbols.json`，`GB/T 20063.12`）
  - 43. `basket_strainer`（篮式过滤器，`standard_symbols.json`，`GB/T 20063.12 / HG/T 20519`）
  - 44. `cartridge_filter`（筒式过滤器，`standard_symbols.json`，`GB/T 20063.12`）
  - 45. `bag_filter`（袋式过滤器，`standard_symbols.json`，`GB/T 20063.12`）
  - 46. `cyclone_separator`（旋风分离器，`standard_symbols.json`，`GB/T 20063.12`）
  - 47. `agitator`（搅拌器，`standard_symbols.json`，`GB/T 20063.12`）
  - 48. `venturi_mixer`（文丘里混合器，`standard_symbols.json`，`GB/T 20063.9 / 20063.12`）
  - 49. `roots_blower`（罗茨风机，`standard_symbols.json`，`HG/T 20519 / SH/T 3101`）
  - 50. `level_gauge`（就地液位计，`standard_symbols.json`，`HG/T 20505 / SH/T 3101`）

## 5. 第二组：对象合法但画法不合 GB 标准、必须重画 `shapes` 的图例清单（共 27 项）

### 5.1 阀门与管道附件类（6 项）

- [ ] 51. `diaphragm_valve`（隔膜阀，`standard_symbols.json`，`39×26`，端口 `in(0,16.8)` / `out(39,16.8)`）
  - **当前缺陷**：画成了“对顶双三角 + 竖直长执行杆 + 悬空半圆膜头”，与 `control_valve`（气动薄膜调节阀）外观几乎完全相同，极易误读；且 `description` 仍错写为“顶部小横矩形手轮”。
  - **GB 目标画法（`GB/T 20063.8` / `36290.2` / `HG/T 20519`）**：半圆弧隔膜必须**直接扣合在阀体顶部**（下半平直阀座或扁双三角 + 紧贴阀腔上沿的拱形半圆弧阀盖，顶部接短阀杆与 T 形手动手轮），严禁拉出气动调节阀式的悬空膜头，同步更新 `description`。

- [ ] 52. `butterfly_valve`（蝶阀，`standard_symbols.json`，`40×24`，端口 `in(0,14)` / `out(40,14)`）
  - **当前缺陷**：左右画成两个闭合透镜月牙鼓包（`M 10 6 Q 20 14 10 22 Z`）加斜杠与圆点，不属于任何现行国标画法。
  - **GB 目标画法（`GB/T 20063.8` / `36290.2` / `HG/T 20519`）**：左右两条平行竖直端线（如 `x=11` 与 `x=29`，中间填白底遮罩框或干净留白）+ 中间斜穿中心空心小圆点 `(20,14)` 的斜置蝶板线，更新 `description`。

- [ ] 53. `needle_valve`（针型阀，`standard_symbols.json`，`38×21`，端口 `in(0,13.5)` / `out(38,13.5)`）
  - **当前缺陷**：`description` 写“两个实心黑色三角形对接”，实际画成空心双三角 + 中心一个极小倒黑三角，缩印后与 `globe_valve` 中心黑圆点混成一团黑斑。
  - **GB 目标画法（`GB/T 20063.8` / `HG/T 20519`）**：空心白底对顶双三角 + 清晰细长实心尖针锥体垂直刺入阀心（或叠加穿过双三角中心的斜向节流箭头），显著拉大与截止阀圆点的视觉差异，同步更新 `description`。

- [ ] 54. `steam_trap`（疏水器，`standard_symbols.json`，`100×70`，端口 `in(0,20)` / `out(100,20)`）
  - **当前缺陷**：`description` 写“沙漏 + 左右竖线外框”，实际画成圆泡下半涂黑弦月外加管线上两道悬空孤立竖线（`x=24`、`x=76`），像拼错的残缺法兰。
  - **GB 目标画法（`GB/T 20063.12` / `36290.2` / `SH/T 3101`）**：删掉 `x=24` 与 `x=76` 两道悬空竖线，规整为紧凑白底圆圈（圆心对齐管线轴线 `y=20`，下半圆实心涂黑表示凝结水分离疏水），并可将尺寸收敛至合理附件比例（保持端口侧向一致），同步更新 `description`。

- [ ] 55. `sight_glass`（管道视镜，`standard_symbols.json`，`50×50`，当前违规端口 `in(5,25)` / `out(45,25)`）
  - **当前缺陷**：① 端口 `x=5` 和 `x=45` 缩在 `width=50` 边界内部 5px，违反 `port_side` 边界容差（`50 * 0.08 = 4.0 < 5.0`，会被判为 `interior` 内部端口！）；② 画成同心圆加十字靶心 `⊕`。
  - **GB 目标画法（`GB/T 20063.5` / `HG/T 20519`）**：将 `in.x` 修正为 `0`、`out.x` 修正为 `50`；图形改为两端短管接配对竖直法兰线夹长圆/矩形透明观察窗（白底遮罩，去掉十字准星）。

- [ ] 56. `vent_to_atmosphere`（放空至大气，`standard_symbols.json`，当前 `80×90`，端口 `inlet(40,90)`）
  - **当前缺陷**：画成了 `80×90` 的巨大封闭大白三角屋顶加底虚线，面积堪比主容器。
  - **GB 目标画法（`GB/T 36290.2` / `HG/T 20519`）**：收敛图形尺度，改为竖直排气管直通向上开口 + 顶部简洁弧形防雨帽（或双短斜线朝天放空口），不画封闭大三角屋顶。

### 5.2 泵与风机动设备类（6 项）

- [ ] 57. `centrifugal_pump`（离心泵，`symbols.json`，`80×70`，端口 `suction(0,38)` / `discharge(48,0)` / `tap_pt(58,18)`）
  - **当前缺陷**：画成了带 3 片弯曲叶轮叶片、双层轴套与烟囱蜗壳的机械零件剖面图，违背 `GB/T 20063.1` 简图符号化原则，且 `description` 仍写“占位图例”。
  - **GB 目标画法（`GB/T 20063.9` / `36290.2` 兼容 `HG/T 20519` 切向泵口）**：**删掉圆内 3 片弯曲叶轮叶片和复杂轴套**，采用干净白底圆壳 + 圆内指向排出口的细线方向三角（或简洁圆壳 + 水平中心吸入口 + 顶部切向排出口 + 简洁梯形底座），保持 3 个既有端口坐标严格不变。

- [ ] 58. `vacuum_pump`（真空泵，`standard_symbols.json`，`85×75`，端口 `suction(0,44)` / `discharge(45,0)`）
  - **当前缺陷**：画成了偏心内转子圆 + 4 片旋片叶片 + 弯曲排气管脖子的机械实物剖面图。
  - **GB 目标画法（`GB/T 20063.9` 第 4.1/5.1 节 & `36290.2` 第 9.3 节）**：删掉偏心旋片与弯脖子，改为**白底外圆 + 圆内两侧对称向顶部排出口收敛的两条斜弦（梯形收口指向气体排出口）**，保持既有端口坐标不变。

- [ ] 59. `booster_pump`（增压泵，`standard_symbols.json`，`60×40`，端口 `in(0,20)` / `out(60,20)`）
  - **当前缺陷**：`description` 错写“矩形增压泵”，实际图形是圆内套不闭合折角 `>` 再套一个小偏心圆。
  - **GB 目标画法（`GB/T 20063.9`）**：白底圆圈 + 圆内闭合正/等腰三角形顶点指向右侧排出口（顶点贴圆周右端），删掉多余偏心小圆，并将 `description` 中的“矩形增压泵”改为“管道增压泵（GB/T 20063.9 旋转液体泵符号）”。

- [ ] 60. `positive_displacement_pump`（容积式泵，`standard_symbols.json`，`90×70`，`M7冻结`，端口 `suction(0,35)` / `discharge(90,35)`）
  - **当前缺陷**：**所有圆均未填 `#FFFFFF` 白底**（背景线直接穿肚皮），底部一条孤立悬空横线 `y=68`。
  - **GB 目标画法（`GB/T 20063.9` / `HG/T 20519`）**：**严禁修改 `90×70` 宽高与左右端口坐标**；给主泵圆 `(45,35,r=30)` 补齐 `"fill": "#FFFFFF"` 白底，内部两个啮合容积转子圆设 `"fill": "#FFFFFF", "stroke_width": 0.76"`（或标准容积泵菱形/双圆腔符号），将底部孤立横线规整为闭合简洁支座或移除悬空线。

- [ ] 61. `screw_pump`（螺杆泵，`standard_symbols.json`，`90×55`，端口 `suction(0,28)` / `discharge(90,28)`）
  - **当前缺陷**：使用 `rx=8` 大圆角胶囊框配麻花波浪线，偏示意图标。
  - **GB 目标画法（`GB/T 20063.9` / `HG/T 20519`）**：外框改为挺括直边/微倒角（`rx<=2`）泵体或圆形泵座 + 内部清晰双螺杆啮合几何细线（`stroke_width: 0.76`）。

- [ ] 62. `axial_fan`（轴流风机，`standard_symbols.json`，`90×70`，端口 `in(0,35)` / `out(90,35)`）
  - **当前缺陷**：方框套圆再画四叶梅花电风扇桨叶，偏家电卡通图标。
  - **GB 目标画法（`GB/T 20063.9` / `36290.2` 第 9.2 节）**：白底圆圈 + 圆内上下对称向右侧出风口收敛的两条斜弦（气体输送机械标准符号，或直通短风筒内双交叉领结式轴流叶轮折线），删掉四叶花瓣曲线。

### 5.3 容器、反应釜、纯化器与成套包络框类（7 项）

- [ ] 63. `horizontal_vessel`（卧式容器，`standard_symbols.json`，`130×80`）
  - **当前缺陷**：密闭承压卧式容器腔体内**硬编码画死了液位虚线、建筑自由水面倒三角 `▽` 和两道水波纹**（装纯气相介质也带水面三角，且阻挡 `resolve_symbol_cavity_label` 在腔内居中排位号）。
  - **GB 目标画法（`GB/T 20063.12` / `36290.2` 第 12 章）**：**删掉内部液位虚线、`▽` 三角和两道水波纹（共 4 个内部 shape）**，保留干净白底卧式椭圆封头容器、封头切线、支座与管口短管，全部 6 个端口保持原位。

- [ ] 64. `separator_vessel`（立式分离器，`standard_symbols.json`，`90×140`）
  - **当前缺陷**：密闭立式分离器下部同样**写死了液位虚线 + `▽` 自由水面三角 + 水波纹**。
  - **GB 目标画法（`GB/T 20063.12`）**：**删掉下部 `▽` 三角与水波纹（及固定液位虚线）**，保留立式圆封头筒体、上部丝网除雾层（细线交叉网格）与进口防冲折板，给中部留出干净腔内位号空间。

- [ ] 65. `drain_vessel`（排液罐，`standard_symbols.json`，`120×70`）
  - **当前缺陷**：密闭卧式罐内同样**写死了液位虚线 + `▽` 自由水面三角 + 水波纹**。
  - **GB 目标画法（`GB/T 20063.12`）**：**删掉内部液位虚线、`▽` 三角与水波纹**，保留干净卧式椭圆封头排液罐体与 4 个原端口。

- [ ] 66. `open_tank`（常压开口槽，`standard_symbols.json`，`110×100`）
  - **当前缺陷**：敞口槽内部同样**写死了固定液面虚线 + `▽` 三角 + 水波纹**。
  - **GB 目标画法（`GB/T 20063.12` / `36290.2`）**：**删掉内部写死的液面虚线、`▽` 三角与水波纹**，保留顶部敞口带折沿的 U 形常压槽体与 3 个原端口。

- [ ] 67. `reactor_vessel`（反应釜，`standard_symbols.json`，`100×150`）
  - **当前缺陷**：两层搅拌桨画成闭合肥皂泡曲线（`M 28 72 C 38 66 62 78 72 72 Z`），且两侧夹套耳框仅宽 4px 贴死釜壁难以辨认。
  - **GB 目标画法（`GB/T 20063.12` 符号 `301+2672` / `HG/T 20519`）**：将搅拌桨改为清晰平直/折叶双桨几何（`stroke_width: 0.76`），将釜壁外侧 U 形/侧置半夹套轮廓间距扩至 `6~8 px` 使其层次分明，保持 4 个原端口不变。

- [ ] 68. `purifier`（纯化器，`standard_symbols.json`，当前 `60×40`）
  - **当前缺陷**：作为工艺净化主设备尺寸仅 `60×40`（与单个阀门等大，违背主设备/阀门比例），且内部交叉对角线中间多了一条竖直虚线。
  - **GB 目标画法（`GB/T 20063.12` 第 5 章 / `GB/T 36489-2018`）**：放大至标准设备尺寸（如 `100×60`，左右端口同步至 `(0,30)` / `(100,30)`，若有已固化尺寸测试则先核对测试断言），内部采用上下/左右多孔板格栅细线夹交叉吸附床网格（`×`），删掉中间多余竖虚线。

- [ ] 69. `dashed_cabinet`（设备柜虚线框，`standard_symbols.json`，`160×120`）
  - **当前缺陷**：画成了内外双层不同步长的圆角虚线框（外层 `dash=[12,6]` + 内层 `dash=[4,4]`），不符合工程包络界线制图规则。
  - **GB 目标画法（`GB/T 20063.1` / `36290.1` / `36489` 冷箱与成套单元边界）**：删掉内层第二道虚线框，外框改为 `rx=0` 直角**单层细点划线（`dash: [14.0, 4.0, 2.5, 4.0]`）**包络框，保留边缘 10 个接口。

### 5.4 过程检测与控制仪表类（8 项，统一按 GB/T 2625 + HG/T 20505 规范化）

当前 8 个仪表图例存在三个共性非标问题：① `pressure_indicator` 尺寸 `50×60` 与其余仪表 `36×42` 大小不一；② 圆圈内部用 `text` 图元把 `'PI'`/`'TI'`/`'FI'`/`'TE'`/`'AI'`/`'TT'`/`'FT'`/`'LT'` 死绑在圆心，导致非 DTTN 合成模式下无法按国标“上半圆功能码、下半圆回路号”排字；③ 底部引压短线末端多画了一道类似法兰的小横杠（如 `line(14.8,39.2->21.2,39.2)`），变送器右侧还硬编码了一小截断头虚线尾巴。

- [ ] 70. `pressure_indicator`（压力指示仪，`symbols.json`）：收敛尺寸与其余就地仪表统一（如 `36×42` 或圆径统一 `32`），去掉底部引压杆末端多余小横杠，圆泡支持无硬编码冲突的标准上下位号展示，去掉 `description` 中“占位图例”字样。
- [ ] 71. `temperature_indicator`（温度指示仪，`symbols.json`）：去掉底部引压杆末端多余小横杠 `line(14.8,39.2->21.2,39.2)`，统一圆泡样式与文案。
- [ ] 72. `flow_indicator`（流量指示仪，`symbols.json`）：去掉底部引压杆末端多余小横杠，统一圆泡样式与文案。
- [ ] 73. `temperature_element`（温度检测元件，`standard_symbols.json`）：去掉底部引压杆末端多余小横杠，统一圆泡样式。
- [ ] 74. `analyzer_indicator`（分析指示仪，`standard_symbols.json`）：去掉底部引压杆末端多余小横杠，统一圆泡样式。
- [ ] 75. `temperature_transmitter`（温度变送器，`standard_symbols.json`）：去掉底部多余小横杠；校验右侧 `signal` 端口位置与圆周衔接，避免悬空断头短虚线与外部信号 `ConnectorElement` 叠线。
- [ ] 76. `flow_transmitter`（流量变送器，`standard_symbols.json`，当前在 `HIDDEN_BUILTIN_SYMBOL_KEYS` 中隐藏）：保持隐藏兼容旧图，清理多余几何细节。
- [ ] 77. `level_transmitter`（液位变送器，`standard_symbols.json`，当前在 `HIDDEN_BUILTIN_SYMBOL_KEYS` 中隐藏）：保持隐藏兼容旧图，清理多余几何细节。

## 6. 第三组：非工业 P&ID GB 图例 / 软件框图 / 旧隐藏项清理清单（共 12 项）

`standard_symbols.json` 末尾的 10 个 `"category": "基础图元"` 混入了 `GB/T 1526` 软件算法框图、3D 等轴测块和漫画气泡，且全部错误声明了 `medium: "process"` 工艺管口，必须清理或隐藏，防止污染 P&ID 面板与 LLM 候选池：

- [ ] 78. `diamond_decision`（菱形判定框，`standard_symbols.json`）：`GB/T 1526` 软件判断框，非工业管道图例 → **加入 `HIDDEN_BUILTIN_SYMBOL_KEYS["standard_symbols.json"]` 隐藏**。
- [ ] 79. `parallelogram_io`（平行四边形IO框，`standard_symbols.json`）：`GB/T 1526` 软件输入输出框 → **加入 `HIDDEN_BUILTIN_SYMBOL_KEYS["standard_symbols.json"]` 隐藏**。
- [ ] 80. `cube_cabinet`（立体机柜撬块，`standard_symbols.json`）：3D 等轴测立体正方体，违反平面简图正投影原则 → **加入 `HIDDEN_BUILTIN_SYMBOL_KEYS["standard_symbols.json"]` 隐藏**。
- [ ] 81. `cylinder_vessel`（立式圆柱体，`standard_symbols.json`，`M7冻结`）：3D 俯视开口圆桶（软件数据库图标）且无白底遮罩 → **保持定义不动以兼容 M7 历史测试，加入 `HIDDEN_BUILTIN_SYMBOL_KEYS` 从用户与 Agent 面板隐藏**（若 M7 单测要求其可见，则在不改 `70×100` 尺寸与端口的前提下删掉顶部 3D 俯视下弧线并补 `#FFFFFF` 白底改为正投影立式容器）。
- [ ] 82. `callout_bubble`（引线说明气泡，`standard_symbols.json`）：漫画对话框带假文字横线及 4 个 `process` 端口 → **加入 `HIDDEN_BUILTIN_SYMBOL_KEYS["standard_symbols.json"]` 隐藏**。
- [ ] 83. `block_arrow_right`（工艺粗指示箭头，`standard_symbols.json`）：PPT 空心大胖箭头串接 `process` 端口，不符合 `GB/T 6567.2` → **加入 `HIDDEN_BUILTIN_SYMBOL_KEYS["standard_symbols.json"]` 隐藏**。
- [ ] 84. `octagon_box`（八边形安全框，`standard_symbols.json`）：双层八角形非 GB/HG 符号（SIS 安全联锁标准符号为**外方内菱形**） → **加入隐藏列表，另行按 `HG/T 20505` 新增正规 `sis_instrument`（外方内菱形，`signal` 端口）**。
- [ ] 85. `hexagon_tag`（六边形位号框，`standard_symbols.json`）：正六边形在 `HG/T 20505` 中表示“计算机功能”，但当前画了内外双层六边形且端口错标为 `medium: "process"` → **删掉内层第二道六边形改为单层正六边形，端口 `medium` 全改为 `"signal"`，`category` 从 `"基础图元"` 移入 `"仪表"`**。
- [ ] 86. `revision_cloud`（变更云线，`standard_symbols.json`）：工程改版批注框，不是可接管线的工艺设备，当前内部多画了一个小三角且带 4 个 `process` 管口 → **删掉内部小三角，清空 `ports: []`（或加入隐藏列表移出工艺设备目录）**。
- [ ] 87. `trapezoid_hopper`（梯形沉降槽，`standard_symbols.json`）：当前在 `"基础图元"` 类且内部有悬空虚线 → **要么删掉内部悬空虚线、规范为 `GB/T 20063.12` 锥底料斗并改归 `"容器"` 类，要么加入隐藏列表**。
- [ ] 88. `system_interface`（系统接口，`symbols.json`）：已在 `HIDDEN_BUILTIN_SYMBOL_KEYS` 隐藏 → **保持现状**。
- [ ] 89. `off_page_connector`（跨图连接符，`standard_symbols.json`）：已在 `HIDDEN_BUILTIN_SYMBOL_KEYS` 隐藏 → **保持现状**。

## 7. 第四组：`gas_system_symbols.json` 59 项 DWG 提取图例治理清单

`gas_system_symbols.json` 中的 59 项全部提取自《气路系统总图.dwg》，不属于国家标准通用图例，按以下 3 类处理：

### 7.1 美标 Intergraph PDS2D 老 CAD 块（10 项：非 GB 国标且与通用库重复）
- [ ] 90~99. 建议从默认 GB 标准面板隐藏（或迁入 DWG 导入兼容层）：
  - `dwg_gas_control_valve_6q1c15`、`dwg_gas_control_valve_6q3c15`、`dwg_gas_diaphragm_actuator`、`dwg_gas_proportioning_pump`、`dwg_gas_field_instrument_disc`、`dwg_gas_pressure_transmitter`、`dwg_gas_globe_valve`、`dwg_gas_check_valve`、`dwg_gas_fan_blower`、`dwg_gas_pressure_regulator`。

### 7.2 未封块源图散线阀门装配（3 项：子型未确认的非标拼块）
- [ ] 100~102. `semantic_status` 为 `geometry_verified_subtype_not_inferred`，不应作为标准阀型供选择，建议从默认面板隐藏：
  - `dwg_gas_manual_t_handle_valve`、`dwg_gas_vertical_diaphragm_valve`、`dwg_gas_angle_three_way_valve`。

### 7.3 气路与熔盐专用命名设备（46 项：定位为项目扩展图例包，修复 3 处硬伤）
涵盖 `dwg_gas_argon_storage_tank` 至 `dwg_gas_fertile_salt_pump_capsule` 共 46 项核化工/熔盐气路专有设备：
- [ ] **硬伤修复 1（分类标错）**：`dwg_gas_fuel_salt_pump_capsule`（燃料盐泵A）、`dwg_gas_coolant_salt_pump_capsule`（冷却盐泵C）、`dwg_gas_fertile_salt_pump_capsule`（增殖盐泵）当前 `category` 被错写为 `"容器与储罐"` → **修正为 `"泵"`（或 `"压缩与风机"` 同级动设备分类），并核对 `render_dttn_symbol_gallery.py` 中 `PUMP_CAPSULE_KEYS` 分表兼容**。
- [ ] **硬伤修复 2（空壳图例）**：`dwg_gas_krypton_separation_unit`（Kr分离装置）仅有 2 个基础矩形框图元（空白方框） → **按 `GB/T 36489-2018` 低温分离成套单元规范补充内部精馏/吸附示意细线或点划线成套撬块包络**。
- [ ] **架构归位（可选分包）**：将这 46 项按项目/行业扩展包管理（与默认精简 GB 通用标准面板分层展示），避免通用模式下面板出现按位号重复的 4 个氚分离塔（`T101/T102/T201/T202`）和 6 个同构装卸料缓存罐。

## 8. 第五组：对齐完整 GB 标准体系需新增补齐的 12 类通用图例

完成上述存量清理与重绘后，在 `standard_symbols.json` 中新增以下 12 类 GB 高频必选符号，即可覆盖 `GB/T 36290.2-2018` + `GB/T 20063` + `GB/T 6567` + `GB/T 36489-2018` + `GB/T 2625`（配 `HG/T 20505-2014`）全套核心要求：

- [ ] 1. `compressor`（通用气体压缩机，`GB/T 20063.9` / `36290.2`：白底圆壳 + 两侧向高压出口对称收敛斜弦）
- [ ] 2. `centrifugal_fan`（离心鼓风机/通风机，`GB/T 20063.9` / `HG/T 20519`）
- [ ] 3. `turbine_expander`（透平膨胀机 / 汽轮机，`GB/T 36489-2018` / `20063.11`：梯形做功壳体，窄进宽出）
- [ ] 4. `ejector`（蒸汽/气体喷射器 / 射流真空泵，`GB/T 20063.9` 第 5 章）
- [ ] 5. `packed_column`（填料塔 / 洗涤吸收塔，`GB/T 20063.12`：立式塔体 + 上下填料支承线夹交叉 `×` 填料段 + 顶部喷淋头，与板式精馏塔 `fractionation_column` 区分）
- [ ] 6. `fixed_bed_reactor`（通用固定床吸附器 / 催化反应器，`GB/T 20063.12` 第 4/5 章）
- [ ] 7. `reboiler`（釜式/热虹吸再沸器，`GB/T 20063.11` / `HG/T 20519`）
- [ ] 8. `spherical_tank`（球形储罐 / 球罐，`GB/T 36290.2` / `HG/T 20519`：圆球体 + 支柱支腿）
- [ ] 9. `pneumatic_shutoff_valve`（气动活塞切断阀 XV，`GB/T 20063.4+8`：对顶双三角 + 顶部矩形活塞气缸执行机构）
- [ ] 10. `breather_valve` & `air_damper`（储罐顶呼吸阀、风道调节/止回挡板风门，`GB/T 20063.8` / `36290.2` 第 7.2 节）
- [ ] 11. `pipe_cross`、`pipe_cap`、`y_strainer`（四通管件、管端封头管帽、Y 型管道过滤器，`GB/T 6567.3` / `20063.12`）
- [ ] 12. **GB/HG 四态参数化仪表框族**（`GB/T 2625` + `HG/T 20505-2014`）：
  - `local_instrument`（现场就地仪表：单圆圈）
  - `panel_instrument`（控制室盘装仪表：圆内加水平实横线 `⊖`）
  - `dcs_instrument`（DCS 共享显示控制：正方形外框内切圆 + 水平横线）
  - `sis_instrument`（SIS 安全仪表联锁：正方形外框内嵌菱形 + 水平横线）
  - `inline_flowmeter`（管道在线流量计本体：方框或圆框内标涡街/电磁/科氏/转子测量符号）
