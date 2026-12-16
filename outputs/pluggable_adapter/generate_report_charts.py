"""
Generate 3 clean, low-text, high-impact SVG charts for `组会汇报.md`:
  1. system_architecture_2_0_0.svg      — Minimalist system architecture diagram (clean boxes, minimal text)
  2. shadow_gate_and_new_problems.svg   — Data bar charts: New problems vs 20-case threshold + Shadow Gate v2 metrics
  3. plugin_network_and_performance.svg — Bar charts with rule baseline highlighting Plugin A & Plugin B gains
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHARTS = ROOT / "charts"
CHARTS.mkdir(parents=True, exist_ok=True)

FONT = "Microsoft YaHei, PingFang SC, Segoe UI, sans-serif"


def _t(x, y, s, size=12, weight="400", fill="#1e293b", anchor="start"):
    return (
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-family="{FONT}" '
        f'font-size="{size}" font-weight="{weight}" fill="{fill}">{s}</text>'
    )


def write_architecture_svg() -> None:
    """Minimalist, high-clarity system architecture diagram."""
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="920" height="430" viewBox="0 0 920 430">
  <defs>
    <marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#475569"/>
    </marker>
    <marker id="ar-g" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#059669"/>
    </marker>
  </defs>
  <rect width="920" height="430" rx="14" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>
  {_t(460, 34, "边云协同与可插拔外挂系统架构（2.0.0）", 18, "700", "#0f172a", "middle")}

  <!-- Layer 1: Read-only Sensors & Vision -->
  <rect x="240" y="54" width="440" height="52" rx="10" fill="#eff6ff" stroke="#3b82f6" stroke-width="1.8"/>
  {_t(460, 76, "上游只读观测源", 13.5, "700", "#1d4ed8", "middle")}
  {_t(460, 96, "土壤传感器曲线  +  主机 vision.v1 JSON", 12, "400", "#1e3a8a", "middle")}

  <path d="M 350 106 L 240 138" fill="none" stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>
  <path d="M 570 106 L 680 138" fill="none" stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>

  <!-- Layer 2 Left: Edge Frozen Backbone + Pluggable Adapters -->
  <rect x="40" y="140" width="390" height="122" rx="12" fill="#f0fdf4" stroke="#10b981" stroke-width="2"/>
  {_t(235, 166, "边端：冻结 Qwen3.5-4B（0 修改）", 14, "700", "#047857", "middle")}
  <rect x="60" y="182" width="106" height="62" rx="8" fill="#ffffff" stroke="#34d399" stroke-width="1.5"/>
  {_t(113, 206, "Plugin A", 12.5, "700", "#065f46", "middle")}
  {_t(113, 226, "弱响应核查", 11, "400", "#334155", "middle")}

  <rect x="182" y="182" width="106" height="62" rx="8" fill="#ffffff" stroke="#34d399" stroke-width="1.5"/>
  {_t(235, 206, "Plugin B", 12.5, "700", "#065f46", "middle")}
  {_t(235, 226, "土壤+视觉", 11, "400", "#334155", "middle")}

  <rect x="304" y="182" width="106" height="62" rx="8" fill="#ffffff" stroke="#94a3b8" stroke-dasharray="4 3" stroke-width="1.5"/>
  {_t(357, 206, "Plugin N", 12.5, "700", "#475569", "middle")}
  {_t(357, 226, "新问题孵化", 11, "400", "#64748b", "middle")}

  <!-- Escalation arrow -->
  <path d="M 430 200 L 488 200" fill="none" stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>
  {_t(459, 191, "疑难升级", 10.5, "700", "#475569", "middle")}

  <!-- Layer 2 Right: Cloud LLM + 4 Hands -->
  <rect x="490" y="140" width="390" height="122" rx="12" fill="#f5f3ff" stroke="#8b5cf6" stroke-width="2"/>
  {_t(685, 166, "云端大模型 + 4 类“手”", 14, "700", "#6d28d9", "middle")}
  <rect x="510" y="182" width="168" height="28" rx="6" fill="#ffffff" stroke="#c4b5fd"/>
  {_t(594, 200, "① 只读查证（土壤+视觉）", 11, "600", "#4c1d95", "middle")}
  <rect x="692" y="182" width="168" height="28" rx="6" fill="#ffffff" stroke="#c4b5fd"/>
  {_t(776, 200, "② 确定性计算 + 植物先验", 11, "600", "#4c1d95", "middle")}
  <rect x="510" y="218" width="168" height="28" rx="6" fill="#ffffff" stroke="#c4b5fd"/>
  {_t(594, 236, "③ 安全走廊调参 + 排查单", 11, "600", "#4c1d95", "middle")}
  <rect x="692" y="218" width="168" height="28" rx="6" fill="#ffffff" stroke="#c4b5fd"/>
  {_t(776, 236, "④ 证实案例反哺档案库", 11, "600", "#4c1d95", "middle")}

  <!-- Down to Unified Policy & Phase3 -->
  <path d="M 235 262 L 340 296" fill="none" stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>
  <path d="M 685 262 L 580 296" fill="none" stroke="#475569" stroke-width="2" marker-end="url(#ar)"/>

  <!-- Layer 3: Unified Policy + Phase3 -->
  <rect x="160" y="298" width="600" height="54" rx="10" fill="#fffbeb" stroke="#f59e0b" stroke-width="2"/>
  {_t(460, 321, "统一策略配置  →  Phase3（唯一控泵出口） →  ESP32 水泵", 13.5, "700", "#b45309", "middle")}
  {_t(460, 341, "硬件硬护栏  >  人工接管  >  云端走廊 (TTL)  >  本地默认", 11.5, "400", "#92400e", "middle")}

  <!-- Layer 4: Continual Feedback Bar -->
  <rect x="160" y="368" width="600" height="44" rx="10" fill="#ecfdf5" stroke="#059669" stroke-width="1.6"/>
  {_t(460, 395, "持续进化闭环：三把尺子  →  新问题档案库  →  EWC 更新  →  Shadow Gate v2  →  热切换", 12, "700", "#047857", "middle")}
  <path d="M 160 390 L 18 390 L 18 201 L 38 201" fill="none" stroke="#059669" stroke-width="2" stroke-dasharray="5 3" marker-end="url(#ar-g)"/>
</svg>
"""
    (CHARTS / "system_architecture_2_0_0.svg").write_text(svg, encoding="utf-8")


def write_performance_svg() -> None:
    """Clean vertical/horizontal bar charts highlighting Plugin A (vs rule line) and Plugin B."""
    # Left chart: Vertical bars for Plugin A Bal-Acc with 79.5% static rule dashed reference line
    items_a = [
        ("裸 Qwen", 50.0, "#94a3b8", False),
        ("过拟合重训", 68.7, "#ef4444", False),
        ("无引导重训", 74.6, "#f87171", False),
        ("单矩阵外挂", 77.5, "#38bdf8", False),
        ("静态规则", 79.5, "#f59e0b", False),
        ("4模块+EWC", 79.67, "#7c3aed", True),
    ]
    base_y = 325
    top_y = 115
    h_span = base_y - top_y  # maps 40%..90% -> 210px

    def y_pos(val, vmin=40.0, vmax=90.0):
        return base_y - (val - vmin) / (vmax - vmin) * h_span

    bars_a = []
    # Grid lines
    for gv in (50, 60, 70, 80, 90):
        gy = y_pos(gv)
        bars_a.append(f'<line x1="56" y1="{gy:.1f}" x2="440" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        bars_a.append(_t(50, gy + 4, f"{gv}%", 10, "400", "#64748b", "end"))
    # Rule baseline dashed line at 79.5%
    ry = y_pos(79.5)
    bars_a.append(f'<line x1="56" y1="{ry:.1f}" x2="440" y2="{ry:.1f}" stroke="#d97706" stroke-width="1.5" stroke-dasharray="5 3"/>')
    bars_a.append(_t(438, ry - 5, "规则基线 79.5%", 10, "700", "#b45309", "end"))

    for i, (lbl, val, col, bold) in enumerate(items_a):
        bx = 68 + i * 62
        by = y_pos(val)
        bh = base_y - by
        bars_a.append(f'<rect x="{bx}" y="{by:.1f}" width="40" height="{bh:.1f}" rx="5" fill="{col}"/>')
        bars_a.append(_t(bx + 20, by - 6, f"{val:.1f}%", 10.5, "700" if bold else "600", "#0f172a" if bold else "#334155", "middle"))
        bars_a.append(_t(bx + 20, base_y + 18, lbl, 10.5, "700" if bold else "400", "#0f172a" if bold else "#475569", "middle"))

    # Right chart: Grouped vertical bars for Plugin B (Bare Qwen vs Plugin B) across Acc, Bal-Acc, Recall, Spec
    metrics_b = [
        ("Acc", 29.5, 97.73),
        ("Bal-Acc", 50.0, 98.39),
        ("Recall", 0.0, 96.77),
        ("Spec", 100.0, 100.0),
    ]
    bars_b = []
    for gv in (0, 25, 50, 75, 100):
        gy = y_pos(gv, 0.0, 100.0)
        bars_b.append(f'<line x1="528" y1="{gy:.1f}" x2="905" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        bars_b.append(_t(522, gy + 4, f"{gv}%", 10, "400", "#64748b", "end"))

    for i, (mlbl, v_bare, v_pb) in enumerate(metrics_b):
        gx = 550 + i * 88
        # Bare bar
        y1 = y_pos(v_bare, 0.0, 100.0)
        h1 = max(2.0, base_y - y1)
        bars_b.append(f'<rect x="{gx}" y="{y1:.1f}" width="28" height="{h1:.1f}" rx="4" fill="#94a3b8"/>')
        bars_b.append(_t(gx + 14, y1 - 5, f"{v_bare:.0f}%", 10, "600", "#64748b", "middle"))
        # Plugin B bar
        y2 = y_pos(v_pb, 0.0, 100.0)
        h2 = max(2.0, base_y - y2)
        bars_b.append(f'<rect x="{gx + 32}" y="{y2:.1f}" width="28" height="{h2:.1f}" rx="4" fill="#10b981"/>')
        bars_b.append(_t(gx + 46, y2 - 5, f"{v_pb:.1f}%", 10, "700", "#047857", "middle"))
        bars_b.append(_t(gx + 30, base_y + 18, mlbl, 11, "700", "#1e293b", "middle"))

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="940" height="390" viewBox="0 0 940 390">
  <rect width="940" height="390" rx="14" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>
  {_t(470, 34, "原生 llama.cpp（Qwen3.5-4B-Q4_K_M）双插件盲测性能对比", 17.5, "700", "#0f172a", "middle")}

  <!-- Left panel -->
  <rect x="20" y="54" width="440" height="316" rx="10" fill="#ffffff" stroke="#e2e8f0"/>
  {_t(240, 80, "Plugin A：弱响应异常 Bal-Acc（soil3, n=40）", 13.5, "700", "#0f172a", "middle")}
  {"".join(bars_a)}

  <!-- Right panel -->
  <rect x="480" y="54" width="440" height="316" rx="10" fill="#ffffff" stroke="#e2e8f0"/>
  {_t(700, 80, "Plugin B：土壤+vision.v1 异常（soil3, n=44）", 13.5, "700", "#0f172a", "middle")}
  <rect x="600" y="92" width="12" height="10" rx="2" fill="#94a3b8"/>
  {_t(617, 101, "裸 Qwen3.5-4B", 10.5, "400", "#475569")}
  <rect x="712" y="92" width="12" height="10" rx="2" fill="#10b981"/>
  {_t(729, 101, "Plugin B 4模块外挂", 10.5, "700", "#047857")}
  {"".join(bars_b)}
</svg>
"""
    (CHARTS / "plugin_network_and_performance.svg").write_text(svg, encoding="utf-8")


def write_new_problems_and_gate_svg() -> None:
    """Pure visual bar charts: left = new problems vs 20-case line; right = Shadow Gate v2 metrics."""
    # Left: Horizontal bars with dashed 20-case incubation threshold
    items_l = [
        ("土正常+叶异常/萎蔫", 25, "#7c3aed"),
        ("土充足+中度黄叶褐变", 23, "#2563eb"),
        ("低质/不可用帧（拦截）", 27, "#94a3b8"),
        ("品种误标（拦截）", 3, "#f59e0b"),
        ("视觉突发恶化（归档）", 2, "#10b981"),
    ]
    x0, wmax = 170, 260
    tx = x0 + wmax * (20 / 30.0)
    left = [
        f'<line x1="{tx:.1f}" y1="100" x2="{tx:.1f}" y2="336" stroke="#dc2626" stroke-width="1.5" stroke-dasharray="5 3"/>',
        _t(tx, 94, "孵化门槛 = 20 条", 10.5, "700", "#dc2626", "middle"),
    ]
    for i, (lbl, val, col) in enumerate(items_l):
        y = 122 + i * 44
        bw = max(6, round(wmax * val / 30.0, 1))
        left.append(_t(x0 - 8, y + 12, lbl, 11, "600", "#1e293b", "end"))
        left.append(f'<rect x="{x0}" y="{y}" width="{wmax}" height="18" rx="5" fill="#e2e8f0"/>')
        left.append(f'<rect x="{x0}" y="{y}" width="{bw}" height="18" rx="5" fill="{col}"/>')
        left.append(_t(x0 + bw + 6, y + 13, str(val), 11.5, "700", "#0f172a"))

    # Right: Grouped vertical bars comparing Shadow Gate v2 key metrics (2.0.0 EWC vs Naive)
    base_y, top_y = 318, 128
    h_span = base_y - top_y
    metrics_g = [
        ("锚点 Bal-Acc (%)", 69.2, 58.2, 100.0, "%"),
        ("健康误报率 (%)", 0.0, 14.3, 25.0, "%"),
        ("联合风险代价", 17.2, 23.0, 30.0, ""),
    ]
    right = []
    for i, (mlbl, v_ewc, v_naive, vmax, unit) in enumerate(metrics_g):
        gx = 528 + i * 130
        h1 = max(3.0, h_span * (v_ewc / vmax))
        y1 = base_y - h1
        h2 = max(3.0, h_span * (v_naive / vmax))
        y2 = base_y - h2
        right.append(f'<rect x="{gx}" y="{y1:.1f}" width="34" height="{h1:.1f}" rx="5" fill="#10b981"/>')
        right.append(_t(gx + 17, y1 - 6, f"{v_ewc}{unit}", 10.5, "700", "#047857", "middle"))
        right.append(f'<rect x="{gx + 40}" y="{y2:.1f}" width="34" height="{h2:.1f}" rx="5" fill="#ef4444"/>')
        right.append(_t(gx + 57, y2 - 6, f"{v_naive}{unit}", 10.5, "700", "#b91c1c", "middle"))
        right.append(_t(gx + 37, base_y + 18, mlbl, 11, "700", "#1e293b", "middle"))
    right.append(f'<line x1="505" y1="{base_y}" x2="905" y2="{base_y}" stroke="#cbd5e1" stroke-width="1.2"/>')

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="940" height="378" viewBox="0 0 940 378">
  <rect width="940" height="378" rx="14" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>
  {_t(470, 34, "真实 soil3 新问题收纳分布（641 帧）与 Shadow Gate v2 门控指标对比", 17, "700", "#0f172a", "middle")}

  <rect x="20" y="54" width="445" height="304" rx="10" fill="#ffffff" stroke="#e2e8f0"/>
  {_t(242, 78, "新问题档案库自动聚类数量", 13.5, "700", "#0f172a", "middle")}
  {"".join(left)}

  <rect x="485" y="54" width="435" height="304" rx="10" fill="#ffffff" stroke="#e2e8f0"/>
  {_t(702, 78, "Shadow Gate v2：EWC 引导 [PASS] vs 无引导 [FAIL]", 13, "700", "#0f172a", "middle")}
  <rect x="562" y="92" width="12" height="10" rx="2" fill="#10b981"/>
  {_t(579, 101, "热启动 EWC + 视觉融合 (PASS)", 10.5, "700", "#047857")}
  <rect x="752" y="92" width="12" height="10" rx="2" fill="#ef4444"/>
  {_t(769, 101, "无引导从零重训 (FAIL)", 10.5, "700", "#b91c1c")}
  {"".join(right)}
</svg>
"""
    (CHARTS / "shadow_gate_and_new_problems.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    write_architecture_svg()
    write_performance_svg()
    write_new_problems_and_gate_svg()
    print("Generated 3 clean charts in:", CHARTS)
