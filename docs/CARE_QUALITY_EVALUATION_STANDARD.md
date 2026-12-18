# “将植物养好”客观评定标准与本地数据对齐规范

> **定位**：从“防养死（0/1 异常告警）”升级到“将植物养好（长期健康与长势优化）”的前置评定标准。  
> **设计原则**：云端提供品种/季节园艺知识先验，本地客观采集数据负责最终打分验真；能改的软件分析层（视觉特征提取）升级补全，改不了的硬件采集层（如无光照传感器）直接迎合本地已有数据。

---

## 一、四个评定维度与主客观组合定权（AHP + 熵权法 TOPSIS + 视觉一票否决）

> **定权依据（禁止拍脑袋写死权重）**：
> - **主观园艺先验（AHP 层次分析法，Saaty 1980）**：建立 4×4 两两重要性比较矩阵（`视觉结果 > 干湿节律 ≥ 土壤过程 > 养护克制`），严格验证一致性比率 `CR = 0.00154 < 0.10`，得出先验权重 `(0.487, 0.255, 0.170, 0.089)`。
> - **客观数据权重（熵权法 EWM + TOPSIS）**：依据 *Agricultural Water Management* (2024, Q1, DOI: `10.1016/j.agwat.2024.108840`) 与 Hao et al. (2022, *Frontiers in Plant Science*, DOI: `10.3389/fpls.2022.853546`)，基于真实窗口序列的信息熵计算客观权重。
> - **主客观凸组合与敏感性验证**：采用 `w = 0.5 * w_AHP + 0.5 * w_EWM` 凸组合（防止零方差安全项如 D4=100 权重归零），计算相对贴近度 TOPSIS 分，并执行 **±10% 权重扰动敏感性分析**。工程落盘时**永远保留 4 个原始分项得分**。

| 维度 | AHP 先验参考 | 核心问题 | 权威文献依据 |
| :--- | :---: | :--- | :--- |
| **1. 视觉健康与长势（主指标）** | **48.7%** | 植物本身外观是否健康、挺拔、绿度与叶面积是否稳中有升？（**硬过滤：仅取 `09:00–16:00` 白天 `good` 帧**） | Zollinger et al. (2006, *Sci. Hortic.*); Meyer & Neto (2008, *COMPAG*); Sonnentag et al. (2012, *Agric. For. Meteorol.*) |
| **2. 干湿节律与区间稳定** | **25.5%** | 根区含水率是否停留在适宜区间，且具备健康的“补水达峰 → 回落透气”循环？ | Nemali & van Iersel (2006, *Sci. Hortic.*); van Iersel et al. (2013, *HortTechnology*) |
| **3. 土壤湿度变化过程规律** | **17.0%** | 浇水时吸不吸得进（`eff`），两次浇水之间自然蒸腾衰减（`dθ/dt`）是否平滑规律？ | Nemali & van Iersel (2006); Wakamori et al. (2020, *COMPAG*) |
| **4. 养护克制度 / 水分效率（辅助）** | **8.9%** | 在同等长势下，是否避免过湿区开泵与短时间无效高频碎片化点射？ | Burnett & van Iersel (2008, *HortScience*) |

### 双时间尺度与门控规则
- **短期窗（48–72 小时）**：用于评价**单次浇水 / 控水决策**的效果（吸水是否正常、峰值是否过湿、48–72h 视觉是否变差）。
- **长期窗（7 天滑动窗口）**：用于评价**整体养护状态**是否“养得好”。
- **视觉一票否决红线**：只要白天高质量帧的视觉质量分 `< 3.0 / 5.0`（跌破园艺最低可接受线）或连续明显恶化，无论其余 3 项多高，本次评级**绝不可判为“优（养得好）”**。
- **四档最终评级**：
  1. **优（Thriving / 养得好）**：综合分高 + 视觉 `≥ 4.0` 且无下降趋势；
  2. **良（Stable / 稳态维持）**：综合分中等偏上 + 视觉稳定；
  3. **亚健康（Sub-optimal / 需微调区间）**：未触发极端告警，但节律偏湿/偏干或视觉轻微走弱；
  4. **差（Stressed / 需纠偏或人工介入）**：视觉 `< 3.0` 或明显恶化。

---

## 二、视觉模块三层解耦规范（能改的数据 → 精准分工）

针对现有 `vision.v1`（`soil3` 历史 641 条中 92% 为 `mild_abnormality`、96.9% 为 `stable`）分辨力不足的问题，升级为 **“单帧 VLM 语义 + 单帧像素确定性算法 + 下游脚本跨天对比”** 三层架构：

### 第 1 层：单帧 VLM（只输出当前帧基础语义参数）
> **硬原则**：不让 VLM 做跨天对比，不让 VLM 直接拍脑袋估算受损叶百分比。
- `visual_quality_score`：`1.0 ~ 5.0`（0.5 步长，严格对齐 Zollinger et al., 2006 园艺分级）；
- `turgor_level`：`upright | slightly_drooping | drooping | wilted`（整体挺拔度）；
- `new_growth_visible`：`true | false`（是否可见新芽 / 新叶 / 花苞）；
- 保留现有 `vision.v1` 稳定字段：`image_quality`、`occlusion`、`yellowing`、`browning`、`wilting`、`leaf_droop`、`spots_or_lesions`、`leaf_loss`。

### 第 2 层：单帧像素确定性指数（轻量 `Pillow + NumPy`，无需重型 OpenCV）
> **宿主机算力说明**：纯二维数组运算，单帧 `plant_zone` 裁剪图仅耗时 **10–30 ms**、内存 `< 20 MB`、**0 GPU**，openEuler 生产主机可极轻量运行。
- `gcc`（Green Chromatic Coordinate）：`G / (R + G + B)`，抗光照波动的绿度基准；
- `exg`（Excess Green Index）：`2G - R - B`，分离绿叶冠层与背景；
- `pla_ratio`（Projected Leaf Area Ratio）：`plant_zone` 内绿色冠层像素占比，追踪叶面积扩张；
- `yellow_brown_ratio`：HSV 颜色空间下发黄/褐变像素占植物前景像素的比例（确定性替代 VLM 估算 `%`）。

### 第 3 层：跨天趋势脚本（纯数学确定性对比）
- 仅筛选 `image_quality == "good"`、无严重遮挡、且处于**每天固定白天时段**的单帧记录；
- 计算 `visual_quality_score`、`gcc`、`pla_ratio`、`yellow_brown_ratio` 的 **48–72h 变化量** 与 **7 天线性斜率**。

---

## 三、本地硬件数据迎合方案（改不了的数据 → 充分利用）

经核对 `services/soil3/phase2_predictor/data_sources.py` 与 `soil3_events.json`：
- **本地已有字段（直接迎合）**：`humidity`（土壤含水率）、`soil_temperature`（土温）、`ec`（土壤电导率）、`air_humidity`（空气湿度）、`forecast_temperature / forecast_humidity`（天气温湿预报）、`dose_s`（开泵时长）、`actual_rise`（含水率涨幅）、`eff`（吸水效率）。
- **本地缺失字段（不硬凑）**：无光照强度（Lux / DLI）与风速传感器。
  - **迎合策略**：① 视觉端通过固定白天时段 + GCC 相对绿度抑制光照波动；② 土壤端用 `soil_temperature + air_humidity + forecast` 与 **近 14 天自身自然衰减斜率基线** 解释季节/环境蒸腾变化，不把正常降温慢干误判为烂根。

---

## 四、配套：四子问题模块化浇水与新环境局部适配

| 子问题 | 职责 | 新环境适配机制 |
| :--- | :--- | :--- |
| **1. 生物需求判断** | `需水 / 舒适观望 / 偏湿闷根控水` | 跨土质/跨盆可迁移；换品种时由云端给零样本先验，5–10 周期后沉淀为新品种外挂 |
| **2. 目标区间自整定** | 根据 7 天“养得好”评分微调 `[low, high]` | 换季（Level 1）时 1–2 周期自适应，无需重训 |
| **3. 土壤物理与剂量** | 确定性滑动 `eff` 算开泵秒数 + 疏水/弱响应检测 | 换土/换盆（Level 2）时在 `Phase3` 护栏内 2–3 次小剂量试探即可重标定 |
| **4. 非水分归因建议** | 节律健康但视觉下降时，归因光照/通风/病虫害/肥害 | 低频交由云端大模型慢思考，输出人工养护建议 |

---

## 五、权威参考文献清单（已同步导出 `.ris` 供 Zotero 导入）

完整标准文献导入文件：[plant_care_quality_references.ris](file:///D:/app/codex/Plant-Intelligence-Agent/outputs/pluggable_adapter/plant_care_quality_references.ris)
