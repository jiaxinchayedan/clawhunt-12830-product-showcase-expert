#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成输入素材与页面数据：固定种子，可复跑，产物逐字节相同。

产物（相对 task/ 目录）：
  02-inputs/parts.csv             8 行部件
  02-inputs/poses.csv             4 行姿态
  02-inputs/参考图-布局.svg        版式与尺寸参考图（自绘）
  03-reference/src/scene-data.js  页面数据

用法（在仓库根目录）：
  python task/tools/gen_data.py                  写到 task/ 下对应位置
  python task/tools/gen_data.py --out-dir DIR    写到 DIR/02-inputs/ 与 DIR/03-reference/src/
  python task/tools/gen_data.py --check          只比对，不写盘；不一致时退出码 1

种子：SEED = 12830（订单号）。随机数用脚本内置的线性同余发生器，
不依赖 random 模块的实现细节，换 Python 版本取值不变。
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import pathlib
import sys
from xml.sax.saxutils import escape

SEED = 12830

# ---- 口径常量（需求原文、页面、判据共用） -------------------------------------
HALF_CONE_DEG = 40          # 半锥角：灯罩下沿张角的一半
BASE_INTENSITY_CD = 36      # 基准光强（cd）；照度估计 = 调光 × 基准光强 ÷ 高度(m)²
HEAD_NECK_CM = 7.6          # 灯头关节到灯罩轴线的前伸量
PANEL_WIDTH_PX = 340        # 面板宽度
VIEWPORT_W, VIEWPORT_H = 1440, 900
SHOULDER_MIN_DEG, SHOULDER_MAX_DEG = 0, 90
ELBOW_MIN_DEG, ELBOW_MAX_DEG = 0, 180
DIM_MIN_PCT, DIM_MAX_PCT = 0, 100

# ---- 配色（自拟；每套改金属件、旋钮、灯罩三处材质颜色） -------------------------
PALETTES = [
    {"id": "mist", "name": "晨雾白", "metal": "#d7dbe2", "accent": "#e2763a", "shade": "#f3efe6"},
    {"id": "ink", "name": "曜石黑", "metal": "#2a2e35", "accent": "#c9a44c", "shade": "#3b4049"},
    {"id": "pine", "name": "松针绿", "metal": "#3d6a58", "accent": "#ead9ae", "shade": "#dde8df"},
]

# ---- 部件（设计基准值；带 pick 的字段由种子在候选里抽一个） ----------------------
SHADE_DEPTH_CM = 7.2        # 灯头关节到灯罩下沿的深度
SHADE_RIM_CM = round(SHADE_DEPTH_CM * math.tan(math.radians(HALF_CONE_DEG)), 2)  # 6.04
HEAD_LENGTH_CM = round(HEAD_NECK_CM + 3.2, 2)   # 灯头悬臂总长（关节后 1.6 + 前伸 7.6 + 前端 1.6）

PART_SPECS = [
    {
        "id": "base", "name": "底座", "geometry": "CylinderGeometry", "material": "metal",
        "length_cm": 2.0, "radius_cm": [8.8, 9.0, 9.2],
        "note": "压在展台上的配重圆盘，立柱从圆心穿过；length_cm 为圆盘厚度",
    },
    {
        "id": "column", "name": "立柱", "geometry": "CylinderGeometry", "material": "metal",
        "length_cm": [35.6, 35.8, 36.0, 36.2, 36.4], "radius_cm": 1.2,
        "note": "竖直立在底座上；length_cm 即立柱高（桌面到肩关节）",
    },
    {
        "id": "lower_arm", "name": "下臂", "geometry": "BoxGeometry", "material": "metal",
        "length_cm": [29.6, 29.8, 30.0, 30.2, 30.4], "width_cm": 1.6, "height_cm": 1.0,
        "note": "肩关节到肘关节的臂杆；length_cm 即下臂长，width_cm/height_cm 为截面",
    },
    {
        "id": "upper_arm", "name": "上臂", "geometry": "BoxGeometry", "material": "metal",
        "length_cm": [25.6, 25.8, 26.0, 26.2, 26.4], "width_cm": 1.4, "height_cm": 0.9,
        "note": "肘关节到灯头关节的臂杆；length_cm 即上臂长，width_cm/height_cm 为截面",
    },
    {
        "id": "head", "name": "灯头", "geometry": "BoxGeometry", "material": "metal",
        "length_cm": HEAD_LENGTH_CM, "width_cm": 3.2, "height_cm": 2.4,
        "note": "灯头关节前伸的悬臂灯头座，灯罩吊在它前端下方；length_cm 沿前伸方向",
    },
    {
        "id": "shade", "name": "灯罩", "geometry": "LatheGeometry", "material": "shade",
        "length_cm": SHADE_DEPTH_CM, "width_cm": 1.5, "radius_cm": SHADE_RIM_CM,
        "note": "锥形灯罩；length_cm 为关节到下沿的深度，width_cm 为顶口半径，radius_cm 为下沿半径",
    },
    {
        "id": "knob", "name": "关节旋钮", "geometry": "TorusGeometry", "material": "accent",
        "radius_cm": 2.4, "width_cm": 0.55,
        "note": "肩、肘两处旋钮（同一网格的两个实例）；radius_cm 为环半径，width_cm 为管半径",
    },
    {
        "id": "stand", "name": "展台", "geometry": "LatheGeometry", "material": "stand",
        "length_cm": 6.0, "radius_cm": [54.0, 56.0, 58.0],
        "note": "承托台灯的圆形展台；台面是高度零点，length_cm 为展台厚度",
    },
]

# ---- 姿态槽位（每个槽位给取值范围，种子在 5° / 5% 网格上抽一个） ----------------
POSE_SLOTS = [
    {
        "id": "reading", "name": "阅读",
        "shoulder": (25, 40), "elbow": (95, 115), "dim": (75, 95),
        "note": "灯头压在书本上方，光斑集中",
    },
    {
        "id": "drafting", "name": "绘图",
        "shoulder": (45, 60), "elbow": (90, 110), "dim": (90, 100),
        "note": "灯头压低靠近图面，最亮",
    },
    {
        "id": "night", "name": "夜灯",
        "shoulder": (10, 20), "elbow": (100, 115), "dim": (15, 30),
        "note": "灯头抬高、调光压低，光斑大而暗",
    },
    {
        "id": "display", "name": "陈列",
        "shoulder": (0, 10), "elbow": (80, 95), "dim": (50, 70),
        "note": "下臂竖直、上臂平伸，橱窗陈列",
    },
]

PART_FIELDS = ["part_id", "name", "geometry", "material_key", "length_cm", "width_cm", "height_cm", "radius_cm", "note"]
POSE_FIELDS = ["pose_id", "name", "shoulder_deg", "elbow_deg", "dim_pct", "note"]


class Lcg:
    """线性同余发生器：x(n+1) = (1664525 * x(n) + 1013904223) mod 2**32。

    只取高 16 位做取样，结果与 Python 版本、平台无关。
    """

    def __init__(self, seed: int) -> None:
        self.x = seed & 0xFFFFFFFF

    def next_u16(self) -> int:
        self.x = (1664525 * self.x + 1013904223) & 0xFFFFFFFF
        return self.x >> 16

    def pick(self, seq):
        return seq[self.next_u16() % len(seq)]

    def pick_step(self, lo: int, hi: int, step: int) -> int:
        return lo + step * (self.next_u16() % ((hi - lo) // step + 1))


def fmt(value) -> str:
    """数值转字符串：最多两位小数，去掉多余的零，保留一位小数。"""
    if value is None:
        return ""
    text = f"{value:.2f}"
    if text.endswith("0"):
        text = text[:-1]
    return text


def build():
    """按种子生成全部数据，返回可序列化的模型字典。"""
    rng = Lcg(SEED)
    parts = []
    for spec in PART_SPECS:
        part = {"id": spec["id"], "name": spec["name"], "geometry": spec["geometry"], "material": spec["material"]}
        for key in ("length_cm", "width_cm", "height_cm", "radius_cm"):
            if key not in spec:
                part[key] = None
            elif isinstance(spec[key], list):
                part[key] = rng.pick(spec[key])
            else:
                part[key] = spec[key]
        part["note"] = spec["note"]
        parts.append(part)

    poses = []
    for slot in POSE_SLOTS:
        poses.append({
            "id": slot["id"],
            "name": slot["name"],
            "shoulder_deg": rng.pick_step(*slot["shoulder"], 5),
            "elbow_deg": rng.pick_step(*slot["elbow"], 5),
            "dim_pct": rng.pick_step(*slot["dim"], 5),
            "note": slot["note"],
        })

    by_id = {p["id"]: p for p in parts}
    column_h = by_id["column"]["length_cm"]
    lower_len = by_id["lower_arm"]["length_cm"]
    upper_len = by_id["upper_arm"]["length_cm"]
    assert column_h - upper_len >= 9.0, "最低灯头高度需留出灯罩深度"

    return {
        "seed": SEED,
        "parts": parts,
        "poses": poses,
        "palettes": PALETTES,
        "constants": {
            "halfConeDeg": HALF_CONE_DEG,
            "baseIntensityCd": BASE_INTENSITY_CD,
            "headNeckCm": HEAD_NECK_CM,
            "headLiftCm": 0.2,
            "shoulderMinDeg": SHOULDER_MIN_DEG,
            "shoulderMaxDeg": SHOULDER_MAX_DEG,
            "elbowMinDeg": ELBOW_MIN_DEG,
            "elbowMaxDeg": ELBOW_MAX_DEG,
            "dimMinPct": DIM_MIN_PCT,
            "dimMaxPct": DIM_MAX_PCT,
            "panelWidthPx": PANEL_WIDTH_PX,
            "pointLightIntensity": BASE_INTENSITY_CD * 200,
            "shadeEmissiveMax": 0.85,
            "emissiveColor": "#ffd9a0",
            "standColor": "#525866",
            "backgroundColor": "#11141b",
        },
        "kinematics": {
            "columnHeightCm": column_h,
            "lowerArmCm": lower_len,
            "upperArmCm": upper_len,
        },
    }


# ---- 运动学（与页面 scene.js 同一套公式，参考图与自检用） -----------------------

def kinematics(model, shoulder_deg, elbow_deg):
    """返回肩 S、肘 E、灯头关节 P、灯罩轴线 L 的平面坐标（cm，桌面为 y=0）。"""
    k = model["kinematics"]
    a1 = math.radians(shoulder_deg)
    a2 = math.radians(shoulder_deg + elbow_deg)
    sx, sy = 0.0, k["columnHeightCm"]
    ex = sx + k["lowerArmCm"] * math.sin(a1)
    ey = sy + k["lowerArmCm"] * math.cos(a1)
    px = ex + k["upperArmCm"] * math.sin(a2)
    py = ey + k["upperArmCm"] * math.cos(a2)
    lx = px + model["constants"]["headNeckCm"]
    return {"S": (sx, sy), "E": (ex, ey), "P": (px, py), "L": (lx, py), "a1": a1, "a2": a2}


def readings(model, shoulder_deg, elbow_deg, dim_pct):
    k = model["kinematics"]
    c = model["constants"]
    a1 = math.radians(shoulder_deg)
    a2 = math.radians(shoulder_deg + elbow_deg)
    height_cm = k["columnHeightCm"] + k["lowerArmCm"] * math.cos(a1) + k["upperArmCm"] * math.cos(a2)
    radius_cm = height_cm * math.tan(math.radians(c["halfConeDeg"]))
    h_m = height_cm / 100.0
    lux = (dim_pct / 100.0) * c["baseIntensityCd"] / (h_m * h_m)
    return {"height_cm": height_cm, "radius_cm": radius_cm, "lux": lux}


# ---- 文本渲染 -----------------------------------------------------------------

def render_parts_csv(model) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(PART_FIELDS)
    for p in model["parts"]:
        writer.writerow([
            p["id"], p["name"], p["geometry"], p["material"],
            fmt(p["length_cm"]), fmt(p["width_cm"]), fmt(p["height_cm"]), fmt(p["radius_cm"]), p["note"],
        ])
    return buf.getvalue()


def render_poses_csv(model) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(POSE_FIELDS)
    for p in model["poses"]:
        writer.writerow([p["id"], p["name"], p["shoulder_deg"], p["elbow_deg"], p["dim_pct"], p["note"]])
    return buf.getvalue()


def render_scene_data_js(model) -> str:
    payload = {
        "seed": model["seed"],
        "unit": "cm",
        "constants": model["constants"],
        "parts": [
            {
                "id": p["id"], "name": p["name"], "geometry": p["geometry"], "materialKey": p["material"],
                "lengthCm": p["length_cm"], "widthCm": p["width_cm"], "heightCm": p["height_cm"],
                "radiusCm": p["radius_cm"], "note": p["note"],
            }
            for p in model["parts"]
        ],
        "poses": [
            {
                "id": p["id"], "name": p["name"], "shoulderDeg": p["shoulder_deg"],
                "elbowDeg": p["elbow_deg"], "dimPct": p["dim_pct"], "note": p["note"],
            }
            for p in model["poses"]
        ],
        "palettes": [
            {"id": p["id"], "name": p["name"], "metal": p["metal"], "accent": p["accent"], "shade": p["shade"]}
            for p in model["palettes"]
        ],
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return (
        "/* 本文件由 task/tools/gen_data.py 生成（种子 %d），请勿手改。 */\n"
        "/* 长度单位：cm；桌面（展台台面）为高度零点。 */\n"
        "/* pointLightIntensity 是显示用的点光源强度：场景长度按 cm 计，取基准光强（cd）的 200 倍。 */\n"
        "var LAMP_DATA = %s;\n" % (model["seed"], body)
    )


def render_svg(model) -> str:
    """自绘参考图：1440×900 窗口版式 + 台灯侧视尺寸 + 俯视照射圈。"""
    W, H = VIEWPORT_W, VIEWPORT_H
    pw = PANEL_WIDTH_PX
    cw = W - pw
    c = model["constants"]
    by_id = {p["id"]: p for p in model["parts"]}
    pose = model["poses"][0]
    rd = readings(model, pose["shoulder_deg"], pose["elbow_deg"], pose["dim_pct"])
    kp = kinematics(model, pose["shoulder_deg"], pose["elbow_deg"])
    palette = model["palettes"][0]
    font = "system-ui, 'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', sans-serif"

    s = 6.0                       # 侧视图比例：px / cm
    ox, oy = 330.0, 640.0         # 立柱轴线与桌面的交点

    def X(x):
        return ox + s * x

    def Y(y):
        return oy - s * y

    out = []
    add = out.append
    add('<?xml version="1.0" encoding="UTF-8"?>')
    add('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" font-family="%s">' % (W, H, W, H, font))
    add('  <title>参考图 · 布局：可调臂台灯展示台</title>')
    add('  <desc>由 task/tools/gen_data.py 绘制（种子 %d）。左：画布；右：%d px 面板。侧视图按「%s」姿态绘制，单位 cm。</desc>'
        % (model["seed"], pw, pose["name"]))
    add('  <rect x="0" y="0" width="%d" height="%d" fill="#11141b"/>' % (W, H))
    add('  <rect x="0" y="0" width="%d" height="%d" fill="#161b25"/>' % (cw, H))
    add('  <text x="28" y="44" font-size="22" fill="#e8ecf3">参考图 · 布局（%d×%d 窗口）</text>' % (W, H))
    add('  <text x="28" y="72" font-size="14" fill="#93a0b5">画布 %d px（自适应）＋ 面板 %d px（固定）；侧视图按「%s」姿态，单位 cm</text>'
        % (cw, pw, pose["name"]))

    # ---- 展台（侧视）
    stand_r = by_id["stand"]["radius_cm"]
    stand_h = by_id["stand"]["length_cm"]
    add('  <rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="4" fill="%s"/>'
        % (X(-stand_r), Y(0), 2 * stand_r * s, stand_h * s, c["standColor"]))
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#93a0b5" text-anchor="middle">展台（台面为高度零点）</text>'
        % (X(0), Y(-stand_h) + 18))

    # ---- 照射锥与照射半径
    lx, ly = kp["L"]
    radius = rd["radius_cm"]
    add('  <polygon points="%.1f,%.1f %.1f,%.1f %.1f,%.1f" fill="%s" fill-opacity="0.13" stroke="%s" stroke-opacity="0.55" stroke-dasharray="6 5"/>'
        % (X(lx), Y(ly), X(lx - radius), Y(0), X(lx + radius), Y(0), c["emissiveColor"], c["emissiveColor"]))
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#ffd27a" stroke-width="1.5"/>'
        % (X(lx), Y(0) + 8, X(lx + radius), Y(0) + 8))
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#ffd27a" stroke-width="1.5"/>'
        % (X(lx), Y(0) + 2, X(lx), Y(0) + 14))
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#ffd27a" stroke-width="1.5"/>'
        % (X(lx + radius), Y(0) + 2, X(lx + radius), Y(0) + 14))
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#ffd27a" text-anchor="middle">照射半径 R = %.1f cm</text>'
        % (X(lx + radius / 2), Y(0) + 28, radius))

    # ---- 台灯（侧视）
    base_r = by_id["base"]["radius_cm"]
    base_h = by_id["base"]["length_cm"]
    col_h = by_id["column"]["length_cm"]
    col_r = by_id["column"]["radius_cm"]
    add('  <rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="3" fill="%s"/>'
        % (X(-base_r), Y(base_h), 2 * base_r * s, base_h * s, palette["metal"]))
    add('  <rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>'
        % (X(-col_r), Y(col_h), 2 * col_r * s, col_h * s, palette["metal"]))
    (sx, sy), (ex, ey), (px, py) = kp["S"], kp["E"], kp["P"]
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%.1f" stroke-linecap="round"/>'
        % (X(sx), Y(sy), X(ex), Y(ey), palette["metal"], by_id["lower_arm"]["width_cm"] * s))
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%.1f" stroke-linecap="round"/>'
        % (X(ex), Y(ey), X(px), Y(py), palette["metal"], by_id["upper_arm"]["width_cm"] * s))
    head_len = by_id["head"]["length_cm"]
    head_h = by_id["head"]["height_cm"]
    add('  <rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="3" fill="%s"/>'
        % (X(px - 1.6), Y(py + head_h / 2), head_len * s, head_h * s, palette["metal"]))
    depth = by_id["shade"]["length_cm"]
    top_r = by_id["shade"]["width_cm"]
    rim_r = by_id["shade"]["radius_cm"]
    add('  <polygon points="%.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f" fill="%s" stroke="#0c0f14" stroke-width="1"/>'
        % (X(lx - top_r), Y(ly - head_h / 2), X(lx + top_r), Y(ly - head_h / 2),
           X(lx + rim_r), Y(ly - depth), X(lx - rim_r), Y(ly - depth), palette["shade"]))
    add('  <circle cx="%.1f" cy="%.1f" r="4" fill="%s"/>' % (X(lx), Y(ly), c["emissiveColor"]))
    knob_r = by_id["knob"]["radius_cm"]
    for (jx, jy) in ((sx, sy), (ex, ey)):
        add('  <circle cx="%.1f" cy="%.1f" r="%.1f" fill="none" stroke="%s" stroke-width="%.1f"/>'
            % (X(jx), Y(jy), knob_r * s, palette["accent"], by_id["knob"]["width_cm"] * 2 * s))

    # ---- 角度弧
    a1, a2 = kp["a1"], kp["a2"]
    arc_r = 44.0
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#7fd1ff" stroke-width="1" stroke-dasharray="4 4"/>'
        % (X(sx), Y(sy), X(sx), Y(sy + 9)))
    add('  <path d="M %.1f %.1f A %.1f %.1f 0 0 1 %.1f %.1f" fill="none" stroke="#7fd1ff" stroke-width="2"/>'
        % (X(sx), Y(sy + arc_r / s), arc_r, arc_r, X(sx + arc_r / s * math.sin(a1)), Y(sy + arc_r / s * math.cos(a1))))
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#7fd1ff">肩角 %d°</text>'
        % (X(sx + 5.6), Y(sy + 2.2), pose["shoulder_deg"]))
    ext = 7.0
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#7fd1ff" stroke-width="1" stroke-dasharray="4 4"/>'
        % (X(ex), Y(ey), X(ex + ext * math.sin(a1)), Y(ey + ext * math.cos(a1))))
    add('  <path d="M %.1f %.1f A %.1f %.1f 0 %d 1 %.1f %.1f" fill="none" stroke="#7fd1ff" stroke-width="2"/>'
        % (X(ex + arc_r / s * math.sin(a1)), Y(ey + arc_r / s * math.cos(a1)), arc_r, arc_r,
           1 if pose["elbow_deg"] > 180 else 0,
           X(ex + arc_r / s * math.sin(a2)), Y(ey + arc_r / s * math.cos(a2))))
    mid = a1 + math.radians(pose["elbow_deg"]) / 2.0
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#7fd1ff">肘角 %d°</text>'
        % (X(ex + 13.5 * math.sin(mid)), Y(ey + 13.5 * math.cos(mid)) + 4, pose["elbow_deg"]))

    # ---- 尺寸标注
    dim_x = X(-15)
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#b7c2d4" stroke-width="1.2"/>' % (dim_x, Y(0), dim_x, Y(col_h)))
    for yy in (0, col_h):
        add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#b7c2d4" stroke-width="1.2"/>' % (dim_x - 6, Y(yy), dim_x + 6, Y(yy)))
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#b7c2d4" text-anchor="end">立柱高 %s</text>'
        % (dim_x - 10, Y(col_h / 2), fmt(col_h)))
    for (ax, ay, bx, by, label) in (
        (sx, sy, ex, ey, "下臂长 %s" % fmt(by_id["lower_arm"]["length_cm"])),
        (ex, ey, px, py, "上臂长 %s" % fmt(by_id["upper_arm"]["length_cm"])),
    ):
        mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / norm, dx / norm
        add('  <text x="%.1f" y="%.1f" font-size="13" fill="#b7c2d4" text-anchor="%s">%s</text>'
            % (X(mx + nx * 2.2), Y(my + ny * 2.2) + 4, "end" if nx < 0 else "start", escape(label)))
    hx = X(lx + rim_r + 6)
    add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#b7c2d4" stroke-width="1.2"/>' % (hx, Y(0), hx, Y(ly)))
    for yy in (0, ly):
        add('  <line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#b7c2d4" stroke-width="1.2"/>' % (hx - 6, Y(yy), hx + 6, Y(yy)))
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#b7c2d4">灯头高度 H = %.1f cm</text>' % (hx + 10, Y(ly / 2), rd["height_cm"]))
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#b7c2d4" text-anchor="end">半锥角 α = %d°</text>'
        % (X(lx - rim_r) - 10, Y(ly - depth) + 4, c["halfConeDeg"]))

    # ---- 公式说明
    fx, fy = 640, 150
    add('  <rect x="%d" y="%d" width="430" height="150" rx="10" fill="#1d2330" stroke="#2f3848"/>' % (fx, fy))
    add('  <text x="%d" y="%d" font-size="15" fill="#e8ecf3">读数口径</text>' % (fx + 18, fy + 30))
    add('  <text x="%d" y="%d" font-size="13" fill="#b7c2d4">灯头高度 H = 立柱高 + 下臂长·cos 肩角 + 上臂长·cos(肩角+肘角)</text>' % (fx + 18, fy + 58))
    add('  <text x="%d" y="%d" font-size="13" fill="#b7c2d4">照射半径 R = H × tan 半锥角</text>' % (fx + 18, fy + 84))
    add('  <text x="%d" y="%d" font-size="13" fill="#b7c2d4">照度估计 E = 调光 × 基准光强(%d cd) ÷ H²（H 以 m 计）</text>' % (fx + 18, fy + 110, c["baseIntensityCd"]))
    add('  <text x="%d" y="%d" font-size="13" fill="#b7c2d4">当前姿态「%s」：肩角 %d°、肘角 %d°、调光 %d%% → E = %.1f lx</text>'
        % (fx + 18, fy + 136, pose["name"], pose["shoulder_deg"], pose["elbow_deg"], pose["dim_pct"], rd["lux"]))

    # ---- 俯视照射圈
    tx, ty, ts = 950.0, 690.0, 2.1
    add('  <circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" stroke="#3a4458"/>' % (tx, ty, stand_r * ts, c["standColor"]))
    add('  <circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" fill-opacity="0.22" stroke="%s" stroke-dasharray="5 4"/>'
        % (tx + lx * ts, ty, radius * ts, c["emissiveColor"], c["emissiveColor"]))
    add('  <circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"/>' % (tx, ty, base_r * ts, palette["metal"]))
    add('  <circle cx="%.1f" cy="%.1f" r="3.5" fill="#0c0f14"/>' % (tx, ty))
    add('  <circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" stroke="#0c0f14"/>' % (tx + lx * ts, ty, rim_r * ts, palette["shade"]))
    add('  <text x="%.1f" y="%.1f" font-size="13" fill="#93a0b5" text-anchor="middle">俯视：展台、底座与照射圈</text>' % (tx, ty + stand_r * ts + 24))

    # ---- 面板
    add('  <rect x="%d" y="0" width="%d" height="%d" fill="#1b2130"/>' % (cw, pw, H))
    add('  <line x1="%d" y1="0" x2="%d" y2="%d" stroke="#2f3848" stroke-width="2"/>' % (cw, cw, H))
    px0 = cw + 24
    add('  <text x="%d" y="48" font-size="20" fill="#f2f4f8">可调臂台灯展示台</text>' % px0)
    add('  <text x="%d" y="74" font-size="12" fill="#93a0b5">产品展示 · Visual Coding 3D 场景 · 专家</text>' % px0)
    add('  <text x="%d" y="104" font-size="13" fill="#93a0b5">姿态预设</text>' % px0)
    for i, p in enumerate(model["poses"]):
        bx = px0 + (i % 2) * 148
        by = 116 + (i // 2) * 44
        active = i == 0
        add('  <rect x="%d" y="%d" width="140" height="36" rx="8" fill="%s" stroke="%s"/>'
            % (bx, by, "#2f6fed" if active else "#252c3b", "#4a86ff" if active else "#364053"))
        add('  <text x="%d" y="%d" font-size="14" fill="#f2f4f8" text-anchor="middle">%s</text>' % (bx + 70, by + 23, escape(p["name"])))
    y0 = 226
    add('  <text x="%d" y="%d" font-size="13" fill="#93a0b5">关节</text>' % (px0, y0))
    sliders = [
        ("肩关节角", "%d°" % pose["shoulder_deg"], pose["shoulder_deg"] / 90.0),
        ("肘关节角", "%d°" % pose["elbow_deg"], pose["elbow_deg"] / 180.0),
        ("调光", "%d%%" % pose["dim_pct"], pose["dim_pct"] / 100.0),
    ]
    for i, (label, value, ratio) in enumerate(sliders):
        yy = y0 + 16 + i * 56
        add('  <text x="%d" y="%d" font-size="14" fill="#e8ecf3">%s</text>' % (px0, yy + 14, label))
        add('  <text x="%d" y="%d" font-size="14" fill="#f2f4f8" text-anchor="end">%s</text>' % (W - 24, yy + 14, value))
        add('  <rect x="%d" y="%d" width="292" height="6" rx="3" fill="#2f3848"/>' % (px0, yy + 26))
        add('  <rect x="%d" y="%d" width="%.1f" height="6" rx="3" fill="#4a86ff"/>' % (px0, yy + 26, 292 * ratio))
        add('  <circle cx="%.1f" cy="%d" r="8" fill="#f2f4f8"/>' % (px0 + 292 * ratio, yy + 29))
    y1 = y0 + 16 + 3 * 56 + 14
    add('  <text x="%d" y="%d" font-size="13" fill="#93a0b5">读数</text>' % (px0, y1))
    rows = [("灯头高度", "%.1f cm" % rd["height_cm"]), ("照射半径", "%.1f cm" % rd["radius_cm"]), ("照度估计", "%.1f lx" % rd["lux"])]
    for i, (label, value) in enumerate(rows):
        yy = y1 + 14 + i * 38
        add('  <rect x="%d" y="%d" width="292" height="32" rx="6" fill="#232a39"/>' % (px0, yy))
        add('  <text x="%d" y="%d" font-size="14" fill="#b7c2d4">%s</text>' % (px0 + 12, yy + 21, label))
        add('  <text x="%d" y="%d" font-size="15" fill="#f2f4f8" text-anchor="end">%s</text>' % (W - 36, yy + 22, value))
    y2 = y1 + 14 + 3 * 38 + 22
    add('  <text x="%d" y="%d" font-size="13" fill="#93a0b5">配色</text>' % (px0, y2))
    for i, p in enumerate(model["palettes"]):
        bx = px0 + i * 98
        add('  <rect x="%d" y="%d" width="90" height="58" rx="8" fill="%s" stroke="%s"/>'
            % (bx, y2 + 12, "#252c3b", "#4a86ff" if i == 0 else "#364053"))
        add('  <circle cx="%d" cy="%d" r="9" fill="%s" stroke="#0c0f14"/>' % (bx + 22, y2 + 32, p["metal"]))
        add('  <circle cx="%d" cy="%d" r="9" fill="%s" stroke="#0c0f14"/>' % (bx + 45, y2 + 32, p["accent"]))
        add('  <circle cx="%d" cy="%d" r="9" fill="%s" stroke="#0c0f14"/>' % (bx + 68, y2 + 32, p["shade"]))
        add('  <text x="%d" y="%d" font-size="13" fill="#e8ecf3" text-anchor="middle">%s</text>' % (bx + 45, y2 + 60, escape(p["name"])))
    y3 = y2 + 92
    add('  <rect x="%d" y="%d" width="292" height="36" rx="8" fill="#232a39"/>' % (px0, y3))
    add('  <text x="%d" y="%d" font-size="13" fill="#b7c2d4">状态：%s · %s</text>' % (px0 + 12, y3 + 23, escape(pose["name"]), escape(palette["name"])))
    add('  <text x="%d" y="%d" font-size="12" fill="#6f7b90" text-anchor="end">面板宽 %d px</text>' % (W - 24, H - 22, pw))
    add('</svg>')
    return "\n".join(out) + "\n"


def outputs(model):
    """返回 {相对 task/ 的路径: 文本}。"""
    return {
        "02-inputs/parts.csv": render_parts_csv(model),
        "02-inputs/poses.csv": render_poses_csv(model),
        "02-inputs/参考图-布局.svg": render_svg(model),
        "03-reference/src/scene-data.js": render_scene_data_js(model),
    }


def write_text(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成输入素材与页面数据（固定种子）")
    parser.add_argument("--out-dir", default=None, help="输出根目录，默认是 task/（脚本上级目录）")
    parser.add_argument("--check", action="store_true", help="只比对，不写盘")
    args = parser.parse_args(argv)

    task_root = pathlib.Path(__file__).resolve().parent.parent
    out_root = pathlib.Path(args.out_dir).resolve() if args.out_dir else task_root
    files = outputs(build())

    if args.check:
        bad = []
        for rel, text in files.items():
            path = out_root / rel
            if not path.is_file():
                bad.append(rel + "（缺失）")
            elif path.read_bytes() != text.encode("utf-8"):
                bad.append(rel + "（内容不一致）")
        for rel in sorted(bad):
            print("不一致：" + rel)
        print("比对结果：%s" % ("全部一致" if not bad else "%d 处不一致" % len(bad)))
        return 1 if bad else 0

    for rel, text in files.items():
        write_text(out_root / rel, text)
        print("已生成 " + rel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
