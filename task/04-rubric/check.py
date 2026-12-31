#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动判定：结构检查 + 视觉 4 条 / 功能 8 条 / 定量 5 条。

用法（在 task/ 目录）：    python 04-rubric/check.py
用法（在仓库根目录）：    python task/04-rubric/check.py
可选参数：
  --port N     本地服务端口，缺省取系统分配的空闲端口
  --out FILE   把输出另存为 UTF-8 文本（LF 换行）
退出码：0 全部通过；1 有未通过；2 缺少 Playwright 或 Chromium。

页面用无头 Chromium（SwiftShader 软渲染）各以 file:// 和本地服务启动一遍，
按需求条目 R1–R10 逐条操作并断言；输出只含相对路径与实测值，不含端口、耗时或绝对路径。
"""

from __future__ import annotations

import argparse
import csv
import functools
import hashlib
import http.server
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading

TASK = pathlib.Path(__file__).resolve().parent.parent
REPO = TASK.parent
BRIEF = TASK / "01-brief" / "需求原文.md"
INPUTS = TASK / "02-inputs"
REF = TASK / "03-reference"
RUBRIC = TASK / "04-rubric" / "rubric.md"
LICENSE = TASK / "05-licenses" / "来源与授权.md"
GEN = TASK / "tools" / "gen_data.py"

VIEW_W, VIEW_H = 1440, 900
PANEL_W = 340
TOL = 0.0501               # 读数保留一位小数，容差 0.05（留一点浮点余量）
CHROMIUM_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]

EXPECTED_FILES = [
    "01-brief/需求原文.md",
    "02-inputs/parts.csv",
    "02-inputs/poses.csv",
    "02-inputs/参考图-布局.svg",
    "03-reference/index.html",
    "03-reference/README.md",
    "03-reference/src/scene-data.js",
    "03-reference/src/scene.js",
    "03-reference/vendor/three.min.js",
    "03-reference/vendor/THREE-LICENSE.txt",
    "04-rubric/rubric.md",
    "04-rubric/check.py",
    "05-licenses/来源与授权.md",
    "tools/gen_data.py",
]

R_TITLES = {
    1: "八部件模型", 2: "材质与灯光", 3: "轨道相机", 4: "姿态预设", 5: "关节滑块与限位",
    6: "调光", 7: "读数", 8: "配色切换", 9: "面板与状态", 10: "启动与构建说明",
}

VERBATIM_CRITERIA = {
    "V1": "1440×900 窗口下无横向滚动条，画布与面板同屏可见且包围盒互不相交，面板宽度等于需求原文的 340 px",
    "F5": "调光拖到 0 后，点光源与灯罩自发光强度同为 0，照度读数为 0",
    "Q1": "灯头高度等于立柱高加两段臂的竖直投影之和",
    "Q2": "照射半径等于灯头高度乘半锥角正切",
    "Q3": "照度估计等于调光乘基准光强除以高度的平方",
    "Q4": "关节角读数等于 poses.csv 当前行",
    "Q5": "网格数等于 8",
}

LICENSE_SENTENCE = "本单样本许可：授权委托方将本仓库的全部内容用于 AI 模型训练与评测，允许改写加工；样本仅供委托方评测与训练，不转售、不再分发。"

CRITERIA = ["V1", "V2", "V3", "V4", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "Q1", "Q2", "Q3", "Q4", "Q5"]
GROUPS = [("视觉", ["V1", "V2", "V3", "V4"]), ("功能", ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"]),
          ("定量", ["Q1", "Q2", "Q3", "Q4", "Q5"])]
CRITERION_R = {
    "V1": [9], "V2": [1], "V3": [2], "V4": [8],
    "F1": [2], "F2": [3], "F3": [4], "F4": [5], "F5": [6], "F6": [8], "F7": [9], "F8": [10],
    "Q1": [7], "Q2": [7], "Q3": [7], "Q4": [4], "Q5": [1],
}

JUNK_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db", ".git", ".idea", ".vscode"}
JUNK_SUFFIXES = (".pyc", ".pyo", ".bak", ".swp", ".swo", ".tmp", ".orig", ".rej")


# ---------------------------------------------------------------- 小工具

def read_text(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def read_csv_rows(path: pathlib.Path) -> list:
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_junk(rel: pathlib.PurePosixPath) -> bool:
    for part in rel.parts:
        if part in JUNK_NAMES or part.startswith(".#") or part.endswith("~"):
            return True
    name = rel.name
    if name.startswith("#") and name.endswith("#"):
        return True
    return name.endswith(JUNK_SUFFIXES)


def list_files(root: pathlib.Path) -> list:
    out = []
    for path in root.rglob("*"):
        if path.is_file():
            rel = pathlib.PurePosixPath(path.relative_to(TASK).as_posix())
            if not is_junk(rel):
                out.append(str(rel))
    return sorted(out)


def parse_scene_data(text: str) -> dict:
    match = re.search(r"var\s+LAMP_DATA\s*=\s*(\{.*\});\s*$", text, re.S)
    if not match:
        raise ValueError("scene-data.js 里找不到 LAMP_DATA")
    return json.loads(match.group(1))


def parse_rubric(text: str) -> dict:
    """返回 {判据 ID: {"group": 组名, "title": 标题, "rs": [R 编号], "condition": 达标条件}}。"""
    out = {}
    group = None
    for line in text.splitlines():
        g = re.match(r"^##\s+(视觉|功能|定量)（(\d+) 条）\s*$", line)
        if g:
            group = g.group(1)
            continue
        h = re.match(r"^###\s+([VQF]\d+)\s+·\s+(.+?)（(R[\d、R]+)）\s*$", line)
        if h and group:
            rs = [int(x) for x in re.findall(r"R(\d+)", h.group(3))]
            out[h.group(1)] = {"group": group, "title": h.group(2), "rs": rs, "condition": ""}
            continue
        c = re.match(r"^- 达标条件（是/否）：(.+?)\s*$", line)
        if c and out:
            out[list(out)[-1]]["condition"] = c.group(1)
    return out


def expected_readings(parts: dict, consts: dict, shoulder: float, elbow: float, dim_pct: float):
    a1 = math.radians(shoulder)
    a2 = math.radians(shoulder + elbow)
    height = parts["column"]["length_cm"] + parts["lower_arm"]["length_cm"] * math.cos(a1) + parts["upper_arm"]["length_cm"] * math.cos(a2)
    radius = height * math.tan(math.radians(consts["halfConeDeg"]))
    lux = (dim_pct / 100.0) * consts["baseIntensityCd"] / ((height / 100.0) ** 2)
    return height, radius, lux


class Report:
    """收集每条检查的 pass/fail 与实测值。"""

    def __init__(self):
        self.items = {}
        self.order = []

    def add(self, cid: str, ok: bool, measured: str):
        if cid not in self.items:
            self.items[cid] = {"ok": True, "parts": []}
            self.order.append(cid)
        self.items[cid]["ok"] = self.items[cid]["ok"] and bool(ok)
        self.items[cid]["parts"].append(measured)

    def ok(self, cid: str) -> bool:
        return self.items[cid]["ok"]

    def measured(self, cid: str) -> str:
        return " ｜ ".join(self.items[cid]["parts"])


# ---------------------------------------------------------------- 结构检查

def structure_checks(report: Report) -> None:
    missing = [rel for rel in EXPECTED_FILES if not (TASK / rel).is_file()]
    report.add("S02", not missing, "文件齐全 %d/%d%s" % (len(EXPECTED_FILES) - len(missing), len(EXPECTED_FILES),
                                                    ("；缺 " + "、".join(missing)) if missing else ""))

    dirs = ["01-brief", "02-inputs", "03-reference", "04-rubric", "05-licenses", "tools"]
    lack_dirs = [d for d in dirs if not (TASK / d).is_dir()]
    attrs = REPO / ".gitattributes"
    if attrs.is_file():
        attrs_ok = "* text=auto eol=lf" in read_text(attrs).splitlines()
        attrs_text = "含 * text=auto eol=lf" if attrs_ok else "口径不符（缺 * text=auto eol=lf）"
    else:
        attrs_ok = True          # 合同交付物清单没有点名这个文件：缺失不报错，存在才检查
        attrs_text = "未提供，按约定不报错"
    report.add("S01", not lack_dirs and attrs_ok,
               "目录 %s；.gitattributes %s" % ("、".join(dirs) if not lack_dirs else "缺 " + "、".join(lack_dirs),
                                           attrs_text))

    parts_rows = read_csv_rows(INPUTS / "parts.csv")
    poses_rows = read_csv_rows(INPUTS / "poses.csv")
    part_names = [r["name"] for r in parts_rows]
    names_ok = part_names == ["底座", "立柱", "下臂", "上臂", "灯头", "灯罩", "关节旋钮", "展台"]
    rows_ok = len(parts_rows) == 8 and len(poses_rows) == 4 and names_ok
    report.add("S03", rows_ok, "parts.csv %d 行（%s）；poses.csv %d 行" % (len(parts_rows), "、".join(part_names), len(poses_rows)))

    brief = read_text(BRIEF)
    head = brief[:400]
    rs = {}
    for line in brief.splitlines():
        m = re.match(r"^- \*\*R(\d{1,2})\s+(.+?)\*\*", line)
        if m:
            rs[int(m.group(1))] = m.group(2)
    r_ok = all(rs.get(n) == t for n, t in R_TITLES.items()) and len(rs) == 10
    topic_ok = "【本单场景】产品展示；难度：专家。" in brief and "Visual Coding 3D 场景" in brief
    self_ok = "自拟委托，不是真实委托脱敏" in head
    report.add("S04", r_ok and topic_ok and self_ok,
               "开头声明自拟委托：%s；选题段含场景/题型/难度：%s；R1–R10 齐全且标题对应：%s"
               % (yn(self_ok), yn(topic_ok), yn(r_ok)))

    rubric = parse_rubric(read_text(RUBRIC))
    group_ok = all(sorted(k for k, v in rubric.items() if v["group"] == g) == sorted(ids) for g, ids in GROUPS)
    verbatim_ok = all(rubric.get(cid, {}).get("condition", "").startswith(text) for cid, text in VERBATIM_CRITERIA.items())
    covered = set()
    for cid in CRITERIA:
        covered.update(rubric.get(cid, {}).get("rs", []))
    cover_ok = covered == set(range(1, 11)) and all(rubric.get(cid, {}).get("rs") for cid in CRITERIA)
    report.add("S05", group_ok and verbatim_ok and cover_ok,
               "视觉 %d 条、功能 %d 条、定量 %d 条；合同点名的 7 句判据逐字在位：%s；R1–R10 双向覆盖：%s"
               % (sum(1 for v in rubric.values() if v["group"] == "视觉"),
                  sum(1 for v in rubric.values() if v["group"] == "功能"),
                  sum(1 for v in rubric.values() if v["group"] == "定量"), yn(verbatim_ok), yn(cover_ok)))

    index_html = read_text(REF / "index.html")
    scene_js = read_text(REF / "src" / "scene.js")
    data_js = read_text(REF / "src" / "scene-data.js")
    title = re.search(r"<title>(.*?)</title>", index_html, re.S)
    title_text = title.group(1) if title else ""
    title_ok = all(k in title_text for k in ("产品展示", "Visual Coding 3D 场景", "专家"))
    report.add("S06", title_ok, "页面标题「%s」含场景、题型、难度：%s" % (title_text, yn(title_ok)))

    ext_hits = []
    for name, text in (("index.html", index_html), ("src/scene.js", scene_js), ("src/scene-data.js", data_js)):
        for m in re.finditer(r"(https?:)?//[A-Za-z0-9.-]+\.[a-z]{2,}", text):
            ext_hits.append(name + ":" + m.group(0))
    scripts = re.findall(r"<script[^>]+src=\"([^\"]+)\"", index_html)
    local_ok = scripts == ["vendor/three.min.js", "src/scene-data.js", "src/scene.js"]
    icon_ok = '<link rel="icon" href="data:,">' in index_html
    report.add("S07", not ext_hits and local_ok and icon_ok,
               "自写文件里的外链 %d 处；脚本引用 %s；data: 图标 %s"
               % (len(ext_hits), "、".join(scripts), yn(icon_ok)))

    with tempfile.TemporaryDirectory(prefix="lamp-check-") as tmp:
        proc = subprocess.run([sys.executable, "-B", str(GEN), "--out-dir", tmp], capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        gen_ok = proc.returncode == 0
        diffs = []
        for rel in ("02-inputs/parts.csv", "02-inputs/poses.csv", "02-inputs/参考图-布局.svg", "03-reference/src/scene-data.js"):
            a = (TASK / rel).read_bytes() if (TASK / rel).is_file() else b""
            b = (pathlib.Path(tmp) / rel).read_bytes() if (pathlib.Path(tmp) / rel).is_file() else b"?"
            if a != b:
                diffs.append(rel)
    seed_ok = re.search(r"^SEED\s*=\s*12830\s*$", read_text(GEN), re.M) is not None
    report.add("S08", gen_ok and not diffs and seed_ok,
               "gen_data.py 复跑到临时目录，4 个产物逐字节相同：%s；种子 SEED = 12830 在脚本里：%s"
               % (yn(not diffs and gen_ok), yn(seed_ok)))

    lic = read_text(LICENSE)
    vendor_files = ["03-reference/vendor/three.min.js", "03-reference/vendor/THREE-LICENSE.txt"]
    listed = [rel for rel in list_files(INPUTS) + list_files(REF)]
    unlisted = [rel for rel in listed if ("`%s`" % rel) not in lic]
    sha_ok = all(sha256(TASK / rel) in lic for rel in vendor_files)
    vendor_ok = "0.149.0" in lic and "MIT" in lic and sha_ok
    sentence_ok = LICENSE_SENTENCE in lic and "需求原文是自拟委托，不是真实委托脱敏" in lic
    report.add("S09", not unlisted and vendor_ok and sentence_ok,
               "02-inputs/ 与 03-reference/ 共 %d 个文件全部有条目：%s；vendor 第三方文件标了版本 0.149.0、许可证 MIT 与 sha256：%s；授权段与自拟声明逐字在位：%s"
               % (len(listed), yn(not unlisted), yn(vendor_ok), yn(sentence_ok)))

    data = parse_scene_data(data_js)
    consts = data["constants"]
    parts = {r["part_id"]: r for r in parts_rows}
    parts_f = {k: dict(v, length_cm=float(v["length_cm"]) if v["length_cm"] else None) for k, v in parts.items()}
    brief_parts = dict((m[0], m[1:]) for m in re.findall(r"^\|\s*([a-z_]+)\s*\|\s*([^|]+?)\s*\|\s*(\w+Geometry)\s*\|\s*(\w+)\s*\|", brief, re.M))
    parts_ok = all(brief_parts.get(r["part_id"]) == (r["name"], r["geometry"], r["material_key"]) for r in parts_rows)
    brief_poses = dict((m[0], m[1:]) for m in re.findall(r"^\|\s*([a-z_]+)\s*\|\s*([^|]+?)\s*\|\s*(\d+)°\s*\|\s*(\d+)°\s*\|\s*(\d+)%\s*\|", brief, re.M))
    poses_ok = all(brief_poses.get(r["pose_id"]) == (r["name"], r["shoulder_deg"], r["elbow_deg"], r["dim_pct"]) for r in poses_rows)
    brief_pal = dict((m[0], m[1:]) for m in re.findall(r"^\|\s*([a-z_]+)\s*\|\s*([^|]+?)\s*\|\s*(#[0-9a-f]{6})\s*\|\s*(#[0-9a-f]{6})\s*\|\s*(#[0-9a-f]{6})\s*\|", brief, re.M))
    pal_ok = all(brief_pal.get(p["id"]) == (p["name"], p["metal"], p["accent"], p["shade"]) for p in data["palettes"])
    brief_rd = dict((m[0], m[1:]) for m in re.findall(r"^\|\s*([^|]+?)\s*\|\s*([\d.]+) cm\s*\|\s*([\d.]+) cm\s*\|\s*([\d.]+) lx\s*\|", brief, re.M))
    rd_ok = True
    for r in poses_rows:
        h, rad, lux = expected_readings(parts_f, consts, float(r["shoulder_deg"]), float(r["elbow_deg"]), float(r["dim_pct"]))
        got = brief_rd.get(r["name"])
        if not got or got != ("%.1f" % h, "%.1f" % rad, "%.1f" % lux):
            rd_ok = False
    consts_ok = (consts["panelWidthPx"] == PANEL_W and consts["halfConeDeg"] == 40 and consts["baseIntensityCd"] == 36
                 and (consts["shoulderMinDeg"], consts["shoulderMaxDeg"]) == (0, 90)
                 and (consts["elbowMinDeg"], consts["elbowMaxDeg"]) == (0, 180)
                 and (consts["dimMinPct"], consts["dimMaxPct"]) == (0, 100)
                 and len(data["parts"]) == 8 and len(data["poses"]) == 4 and len(data["palettes"]) == 3)
    brief_consts_ok = all(k in brief for k in ("340 px", "半锥角 40°", "基准光强 36 cd", "0–90°", "0–180°"))
    css_ok = re.search(r"#panel\s*\{[^}]*width:\s*340px", index_html, re.S) is not None
    report.add("S10", parts_ok and poses_ok and pal_ok and rd_ok and consts_ok and brief_consts_ok and css_ok,
               "部件表 %s、姿态表 %s、配色表 %s、读数表 %s 与数据文件一致；口径常量（340 px、40°、36 cd、0–90°、0–180°）%s；面板 CSS 340px %s"
               % (yn(parts_ok), yn(poses_ok), yn(pal_ok), yn(rd_ok), yn(consts_ok and brief_consts_ok), yn(css_ok)))

    readme = read_text(REF / "README.md")
    readme_ok = ("双击" in readme and "python -m http.server 4173 --directory 03-reference" in readme
                 and "python 04-rubric/check.py" in readme and "零构建" in readme)
    report.add("S11", readme_ok, "README.md 写明双击打开、本地服务、零构建与判定指令：%s" % yn(readme_ok))


def yn(flag: bool) -> str:
    return "是" if flag else "否"


# ---------------------------------------------------------------- 页面检查

JS_STATE = """() => ({
  shoulder: document.getElementById('shoulder').value,
  elbow: document.getElementById('elbow').value,
  dim: document.getElementById('dim').value,
  readShoulder: document.getElementById('read-shoulder').textContent,
  readElbow: document.getElementById('read-elbow').textContent,
  readDim: document.getElementById('read-dim').textContent,
  readHeight: document.getElementById('read-height').textContent,
  readRadius: document.getElementById('read-radius').textContent,
  readLux: document.getElementById('read-lux').textContent,
  statusPose: document.getElementById('status-pose').textContent,
  statusPalette: document.getElementById('status-palette').textContent,
  pressedPoses: Array.from(document.querySelectorAll('.pose-btn')).map(b => b.getAttribute('aria-pressed')),
  pressedPalettes: Array.from(document.querySelectorAll('.palette-btn')).map(b => b.getAttribute('aria-pressed'))
})"""

JS_PARTS_IN_VIEW = """() => {
  const app = window.lampApp;
  app.renderNow();
  const v = new THREE.Vector3();
  const m = new THREE.Matrix4();
  const out = [];
  app.scene.traverse(o => {
    if (!o.isMesh) return;
    const mats = [];
    if (o.isInstancedMesh) {
      for (let i = 0; i < o.count; i++) { o.getMatrixAt(i, m); mats.push(new THREE.Matrix4().multiplyMatrices(o.matrixWorld, m)); }
    } else {
      mats.push(o.matrixWorld);
    }
    const pos = o.geometry.attributes.position;
    let inside = true, minX = 9, maxX = -9, minY = 9, maxY = -9;
    mats.forEach(mat => {
      for (let i = 0; i < pos.count; i++) {
        v.fromBufferAttribute(pos, i).applyMatrix4(mat).project(app.camera);
        if (Math.abs(v.x) > 1 || Math.abs(v.y) > 1) inside = false;
        if (v.x < minX) minX = v.x; if (v.x > maxX) maxX = v.x;
        if (v.y < minY) minY = v.y; if (v.y > maxY) maxY = v.y;
      }
    });
    out.push({ partId: o.userData.partId, inside, minX, maxX, minY, maxY });
  });
  return out;
}"""

JS_NON_BLANK = """() => {
  const app = window.lampApp;
  app.renderNow();
  const gl = app.renderer.getContext();
  const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
  const buf = new Uint8Array(w * h * 4);
  gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
  const base = (h - 1) * w * 4;
  let diff = 0, n = 0;
  for (let i = 0; i < buf.length; i += 32) {
    if (Math.abs(buf[i] - buf[base]) + Math.abs(buf[i + 1] - buf[base + 1]) + Math.abs(buf[i + 2] - buf[base + 2]) > 24) diff++;
    n++;
  }
  return diff / n;
}"""

JS_BULB = """() => {
  const app = window.lampApp;
  const p = new THREE.Vector3();
  let bulb = null;
  app.scene.traverse(o => { if (o.isPointLight) bulb = o; });
  bulb.getWorldPosition(p);
  const shade = app.meshes.shade;
  const axis = new THREE.Vector3().setFromMatrixPosition(shade.matrixWorld);
  const box = new THREE.Box3().setFromObject(shade);
  const lights = app.getLightStats();
  return {
    x: p.x, y: p.y, z: p.z,
    axisDistance: Math.hypot(p.x - axis.x, p.z - axis.z),
    insideShadeBox: p.x >= box.min.x && p.x <= box.max.x && p.y >= box.min.y && p.y <= box.max.y && p.z >= box.min.z && p.z <= box.max.z,
    kinds: lights.kinds, bulbIntensity: lights.bulbIntensity, emissive: lights.shadeEmissiveIntensity
  };
}"""

JS_SHADE_GEOMETRY = """() => {
  const pos = window.lampApp.meshes.shade.geometry.attributes.position;
  let rim = 0, minY = Infinity;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    rim = Math.max(rim, Math.hypot(x, z));
    minY = Math.min(minY, y);
  }
  return { rim: rim, depth: -minY };
}"""

JS_LAMP_BOX = """() => {
  const app = window.lampApp;
  app.renderNow();
  const v = new THREE.Vector3();
  const m = new THREE.Matrix4();
  const rect = app.renderer.domElement.getBoundingClientRect();
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
  app.scene.traverse(o => {
    if (!o.isMesh || o.userData.partId === 'stand') return;
    const mats = [];
    if (o.isInstancedMesh) {
      for (let i = 0; i < o.count; i++) { o.getMatrixAt(i, m); mats.push(new THREE.Matrix4().multiplyMatrices(o.matrixWorld, m)); }
    } else {
      mats.push(o.matrixWorld);
    }
    const pos = o.geometry.attributes.position;
    mats.forEach(mat => {
      for (let i = 0; i < pos.count; i++) {
        v.fromBufferAttribute(pos, i).applyMatrix4(mat).project(app.camera);
        const x = rect.left + (v.x * 0.5 + 0.5) * rect.width;
        const y = rect.top + (-v.y * 0.5 + 0.5) * rect.height;
        if (x < x0) x0 = x; if (x > x1) x1 = x;
        if (y < y0) y0 = y; if (y > y1) y1 = y;
      }
    });
  });
  return [x0, y0, x1, y1];
}"""


def set_slider(page, slider_id: str, value) -> None:
    page.evaluate("""([id, v]) => { const el = document.getElementById(id); el.value = String(v); el.dispatchEvent(new Event('input', { bubbles: true })); }""",
                  [slider_id, value])


def parse_readout(text: str) -> float:
    return float(text.split()[0])


def run_mode(browser, url: str, label: str, allowed_prefix: str, report: Report, ctx: dict) -> None:
    parts_rows = ctx["parts_rows"]
    poses_rows = ctx["poses_rows"]
    parts_f = ctx["parts_f"]
    consts = ctx["consts"]
    palettes = ctx["palettes"]

    page = browser.new_page(viewport={"width": VIEW_W, "height": VIEW_H}, device_scale_factor=1)
    console_errors = []
    requests = []
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: console_errors.append("pageerror: " + str(e)))
    page.on("request", lambda r: requests.append(r.url))
    page.goto(url)
    page.wait_for_function("() => !!window.lampApp")
    page.wait_for_timeout(300)

    def add(cid, ok, measured):
        report.add(cid, ok, "%s %s" % (label, measured))

    # ---- 运行基础（S12）与启动说明（F8）
    gl = page.evaluate("""() => { const gl = lampApp.renderer.getContext(); return { lost: gl.isContextLost(), version: gl.getParameter(gl.VERSION), three: THREE.REVISION }; }""")
    external = [u for u in requests if not (u.startswith("data:") or u.startswith(allowed_prefix))]
    webgl_ok = (not gl["lost"]) and gl["version"].startswith("WebGL")
    runtime_ok = webgl_ok and not console_errors and not external and gl["three"] == "149"
    runtime_text = "%s WebGL %s、three r%s；console error %d 条；请求 %d 个（外部 %d）" % (
        label, gl["version"].split(" ")[1] if webgl_ok else "不可用", gl["three"], len(console_errors), len(requests), len(external))
    report.add("S12", runtime_ok, runtime_text)
    add("F8", runtime_ok and ctx["readme_ok"], "WebGL %s、three r%s；console error %d 条；请求 %d 个（外部 %d）；README 写明打开、构建与判定指令 %s" % (
        gl["version"].split(" ")[1] if webgl_ok else "不可用", gl["three"], len(console_errors), len(requests), len(external), yn(ctx["readme_ok"])))

    # ---- V1 版式
    lay = page.evaluate("""() => {
      const de = document.documentElement, b = document.body;
      const c = document.getElementById('view').getBoundingClientRect();
      const p = document.getElementById('panel').getBoundingClientRect();
      const vw = window.innerWidth, vh = window.innerHeight;
      const overlap = !(c.right <= p.left || p.right <= c.left || c.bottom <= p.top || p.bottom <= c.top);
      const vis = r => r.left >= 0 && r.top >= 0 && r.right <= vw + 0.5 && r.bottom <= vh + 0.5 && r.width > 0 && r.height > 0;
      return { vw, vh, scrollW: de.scrollWidth, clientW: de.clientWidth, bodyScrollW: b.scrollWidth,
               canvas: [c.left, c.top, c.width, c.height], panel: [p.left, p.top, p.width, p.height],
               overlap, canvasVisible: vis(c), panelVisible: vis(p) };
    }""")
    v1_ok = (lay["scrollW"] <= lay["clientW"] and lay["bodyScrollW"] <= lay["vw"] and lay["canvasVisible"]
             and lay["panelVisible"] and not lay["overlap"] and abs(lay["panel"][2] - PANEL_W) < 0.01)
    add("V1", v1_ok, "横向溢出 %dpx；画布 %d×%d@(%d,%d)；面板 %d×%d@(%d,%d)；同屏可见 %s；相交 %s" % (
        max(0, lay["scrollW"] - lay["clientW"]), lay["canvas"][2], lay["canvas"][3], lay["canvas"][0], lay["canvas"][1],
        lay["panel"][2], lay["panel"][3], lay["panel"][0], lay["panel"][1],
        yn(lay["canvasVisible"] and lay["panelVisible"]), yn(lay["overlap"])))

    # ---- Q5 网格数、V2 八部件入画
    meshes = page.evaluate("lampApp.getMeshStats()")
    add("Q5", len(meshes) == 8 == len(parts_rows), "网格数 %d（parts.csv %d 行）" % (len(meshes), len(parts_rows)))
    geo_ok = all(m["geometry"] == parts_rows_by_id(parts_rows, m["partId"])["geometry"] for m in meshes) and len(meshes) == 8
    knob_instances = next((m["instances"] for m in meshes if m["partId"] == "knob"), 0)
    in_view = page.evaluate(JS_PARTS_IN_VIEW)
    all_inside = all(p["inside"] for p in in_view) and len(in_view) == 8
    non_blank = page.evaluate(JS_NON_BLANK)
    add("V2", geo_ok and knob_instances == 2 and all_inside and non_blank > 0.10,
        "几何体类型与 parts.csv 一致 %s；关节旋钮实例数 %d；8 个部件全部在视口内 %s；非背景像素占比 %.3f" % (
            yn(geo_ok), knob_instances, yn(all_inside), non_blank))

    # ---- F1 材质与灯光
    bulb = page.evaluate(JS_BULB)
    mats_ok = all(m["material"] == "MeshStandardMaterial" for m in meshes)
    kinds = bulb["kinds"]
    lights_ok = kinds == {"hemisphere": 1, "directional": 2, "point": 1, "other": 0}
    st0 = page.evaluate("lampApp.getState()")
    inside_ok = bulb["insideShadeBox"] and bulb["axisDistance"] < 0.01 and abs(bulb["y"] - st0["readings"]["heightCm"]) < 0.01
    add("F1", mats_ok and lights_ok and inside_ok,
        "材质 MeshStandardMaterial×%d %s；灯光 半球 %d / 平行 %d / 点 %d；点光源在灯罩内、灯头关节处（高 %.2f cm）%s" % (
            sum(1 for m in meshes if m["material"] == "MeshStandardMaterial"), yn(mats_ok), kinds["hemisphere"], kinds["directional"],
            kinds["point"], bulb["y"], yn(inside_ok)))

    # ---- F3 姿态预设、Q4 关节角读数、Q1–Q3 读数（四个姿态）
    pose_log = []
    q4_log = []
    q1_diffs, q2_diffs, q3_diffs = [], [], []
    q1_show, q2_show, q3_show = [], [], []
    for row in poses_rows:
        page.click('[data-pose-id="%s"]' % row["pose_id"])
        dom = page.evaluate(JS_STATE)
        pose_log.append((dom["shoulder"], dom["elbow"], dom["dim"], dom["pressedPoses"].count("true")))
        q4_log.append((dom["readShoulder"], dom["readElbow"]) == ("%s°" % row["shoulder_deg"], "%s°" % row["elbow_deg"]))
        h, r, lux = expected_readings(parts_f, consts, float(row["shoulder_deg"]), float(row["elbow_deg"]), float(row["dim_pct"]))
        dh, dr, dl = abs(parse_readout(dom["readHeight"]) - h), abs(parse_readout(dom["readRadius"]) - r), abs(parse_readout(dom["readLux"]) - lux)
        q1_diffs.append(dh); q2_diffs.append(dr); q3_diffs.append(dl)
        q1_show.append(dom["readHeight"]); q2_show.append(dom["readRadius"]); q3_show.append(dom["readLux"])
    f3_ok = all(p == (r["shoulder_deg"], r["elbow_deg"], r["dim_pct"], 1) for p, r in zip(pose_log, poses_rows))
    add("F3", f3_ok, "4 个姿态写入 (肩,肘,调光)：%s；每次只有 1 个按钮选中" % "、".join("(%s,%s,%s)" % p[:3] for p in pose_log))
    add("Q4", all(q4_log) and len(q4_log) == 4, "4 个姿态的关节角读数与 poses.csv 当前行一致：%s" % yn(all(q4_log) and len(q4_log) == 4))

    # ---- F7 面板状态
    page.click('[data-pose-id="%s"]' % poses_rows[0]["pose_id"])
    dom = page.evaluate(JS_STATE)
    after_pose = dom["statusPose"]
    set_slider(page, "shoulder", int(poses_rows[0]["shoulder_deg"]) + 10)
    dom2 = page.evaluate(JS_STATE)
    add("F7", after_pose == poses_rows[0]["name"] and dom2["statusPose"] == "自定义" and dom["statusPalette"] == palettes[0]["name"],
        "点姿态后状态「%s」；手动拖肩角后「%s」；配色「%s」" % (after_pose, dom2["statusPose"], dom["statusPalette"]))

    # ---- F4 关节滑块与限位
    page.click('[data-pose-id="%s"]' % poses_rows[0]["pose_id"])
    limits = page.evaluate("""() => { const s = document.getElementById('shoulder'), e = document.getElementById('elbow');
        return [s.min, s.max, e.min, e.max]; }""")
    clamped = page.evaluate("""() => [lampApp.setJoint('shoulder', 999), lampApp.setJoint('elbow', -20), lampApp.setJoint('shoulder', -5), lampApp.setJoint('elbow', 500)]""")
    set_slider(page, "shoulder", 999)
    dom_s = page.evaluate(JS_STATE)
    set_slider(page, "elbow", -20)
    dom_e = page.evaluate(JS_STATE)
    f4_ok = (limits == ["0", "90", "0", "180"] and clamped == [90, 0, 0, 180]
             and dom_s["shoulder"] == "90" and dom_s["readShoulder"] == "90°" and dom_e["elbow"] == "0" and dom_e["readElbow"] == "0°")
    add("F4", f4_ok, "滑块范围 肩 %s–%s°、肘 %s–%s°；越界写入 999→%s、−20→%s、−5→%s、500→%s；滑块直接写 999→%s、−20→%s" % (
        limits[0], limits[1], limits[2], limits[3], clamped[0], clamped[1], clamped[2], clamped[3], dom_s["shoulder"], dom_e["elbow"]))

    # ---- F5 调光到零
    page.click('[data-pose-id="%s"]' % poses_rows[0]["pose_id"])
    set_slider(page, "dim", 0)
    off = page.evaluate(JS_BULB)
    dom_off = page.evaluate(JS_STATE)
    set_slider(page, "dim", 50)
    half = page.evaluate(JS_BULB)
    set_slider(page, "dim", 100)
    full = page.evaluate(JS_BULB)
    f5_ok = (off["bulbIntensity"] == 0 and off["emissive"] == 0 and parse_readout(dom_off["readLux"]) == 0
             and abs(half["bulbIntensity"] - 0.5 * consts["pointLightIntensity"]) < 1e-6
             and abs(half["emissive"] - 0.5 * consts["shadeEmissiveMax"]) < 1e-9
             and abs(full["bulbIntensity"] - consts["pointLightIntensity"]) < 1e-6)
    add("F5", f5_ok, "调光 0：点光源 %.1f、灯罩自发光 %.3f、照度 %s；调光 50%%：点光源 %.1f、自发光 %.3f；调光 100%%：点光源 %.1f" % (
        off["bulbIntensity"], off["emissive"], dom_off["readLux"], half["bulbIntensity"], half["emissive"], full["bulbIntensity"]))

    # ---- Q1–Q3：加一组手动状态（肩 60°、肘 75°、调光 40%）
    page.click('[data-pose-id="%s"]' % poses_rows[0]["pose_id"])
    page.evaluate("() => { lampApp.setJoint('shoulder', 60); lampApp.setJoint('elbow', 75); lampApp.setDim(40); }")
    dom = page.evaluate(JS_STATE)
    h, r, lux = expected_readings(parts_f, consts, 60.0, 75.0, 40.0)
    q1_diffs.append(abs(parse_readout(dom["readHeight"]) - h))
    q2_diffs.append(abs(parse_readout(dom["readRadius"]) - r))
    q3_diffs.append(abs(parse_readout(dom["readLux"]) - lux))
    q1_show.append(dom["readHeight"]); q2_show.append(dom["readRadius"]); q3_show.append(dom["readLux"])
    add("Q1", max(q1_diffs) <= TOL, "5 组状态读数 %s；与立柱高 + 两段臂竖直投影之和的最大差 %.3f cm" % ("、".join(q1_show), max(q1_diffs)))
    shade_geo = page.evaluate(JS_SHADE_GEOMETRY)
    cone_ratio = shade_geo["rim"] / shade_geo["depth"] if shade_geo["depth"] else 0.0
    cone_expected = math.tan(math.radians(consts["halfConeDeg"]))
    cone_diff = abs(cone_ratio - cone_expected)
    add("Q2", max(q2_diffs) <= TOL and cone_diff <= 0.005,
        "5 组状态读数 %s；与灯头高度 × tan40° 的最大差 %.3f cm；灯罩下沿半径 %.2f ÷ 关节到下沿深度 %.2f = %.4f，tan40° = %.4f（差 %.4f）" % (
            "、".join(q2_show), max(q2_diffs), shade_geo["rim"], shade_geo["depth"], cone_ratio, cone_expected, cone_diff))
    add("Q3", max(q3_diffs) <= TOL, "5 组状态读数 %s；与调光 × 36 cd ÷ 高度² 的最大差 %.3f lx" % ("、".join(q3_show), max(q3_diffs)))

    # ---- F6 配色切换、V4 配色可分辨
    page.click('[data-pose-id="%s"]' % poses_rows[0]["pose_id"])
    lamp_box = page.evaluate(JS_LAMP_BOX)
    pal_log = []
    mean_colors = []
    for pal in palettes:
        page.click('[data-palette-id="%s"]' % pal["id"])
        colors = page.evaluate("lampApp.getMaterialColors()")
        dom = page.evaluate(JS_STATE)
        mean_colors.append(page.evaluate(
            "([x0, y0, x1, y1]) => lampApp.readMeanColor((x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2)", lamp_box))
        pal_log.append((pal["name"], colors["metal"], colors["accent"], colors["shade"], dom["statusPalette"],
                        dom["pressedPalettes"].count("true")))
    f6_ok = all(p == (pal["name"], pal["metal"], pal["accent"], pal["shade"], pal["name"], 1) for p, pal in zip(pal_log, palettes))
    add("F6", f6_ok, "3 套配色（配色名、金属件、旋钮、灯罩）：%s" % "；".join("%s %s/%s/%s" % p[:4] for p in pal_log))
    dists = []
    for i in range(len(mean_colors)):
        for j in range(i + 1, len(mean_colors)):
            a, b = mean_colors[i], mean_colors[j]
            dists.append(abs(a["r"] - b["r"]) + abs(a["g"] - b["g"]) + abs(a["b"] - b["b"]))
    add("V4", min(dists) >= 8.0, "三套配色在台灯区域（%d×%d px）的平均色两两差之和：%.1f、%.1f、%.1f（阈值 8）" % (
        round(lamp_box[2] - lamp_box[0]), round(lamp_box[3] - lamp_box[1]), dists[0], dists[1], dists[2]))

    # ---- V3 灯光可见
    page.click('[data-palette-id="%s"]' % palettes[0]["id"])
    page.click('[data-pose-id="%s"]' % poses_rows[0]["pose_id"])
    spots = page.evaluate("""() => {
      const app = window.lampApp;
      const p = new THREE.Vector3();
      let bulb = null;
      app.scene.traverse(o => { if (o.isPointLight) bulb = o; });
      bulb.getWorldPosition(p);
      const desk = app.projectToCanvas(p.x, 0, p.z);
      const shade = app.projectToCanvas(p.x, p.y - 4, p.z);
      return { desk: [desk.x, desk.y], shade: [shade.x, shade.y] };
    }""")
    set_slider(page, "dim", 100)
    on_desk = page.evaluate("([x, y]) => lampApp.readLuma(x, y, 6)", spots["desk"])
    on_shade = page.evaluate("([x, y]) => lampApp.readLuma(x, y, 8)", spots["shade"])
    set_slider(page, "dim", 0)
    off_desk = page.evaluate("([x, y]) => lampApp.readLuma(x, y, 6)", spots["desk"])
    off_shade = page.evaluate("([x, y]) => lampApp.readLuma(x, y, 8)", spots["shade"])
    add("V3", on_desk - off_desk >= 20 and on_shade - off_shade >= 20,
        "灯下台面平均亮度 调光100%% %.1f → 调光0%% %.1f（差 %+.1f）；灯罩 %.1f → %.1f（差 %+.1f）" % (
            on_desk, off_desk, on_desk - off_desk, on_shade, off_shade, on_shade - off_shade))

    # ---- F2 轨道相机
    page.click('[data-pose-id="%s"]' % poses_rows[0]["pose_id"])
    box = page.locator("#view").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    cam0 = page.evaluate("lampApp.getCameraState()")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 160, cy, steps=8)
    page.mouse.up()
    cam1 = page.evaluate("lampApp.getCameraState()")
    page.mouse.wheel(0, 300)
    cam2 = page.evaluate("lampApp.getCameraState()")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx, cy + 2500, steps=10)
    page.mouse.up()
    cam3 = page.evaluate("lampApp.getCameraState()")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx, cy - 5000, steps=10)
    page.mouse.up()
    cam4 = page.evaluate("lampApp.getCameraState()")
    page.mouse.move(cx, cy)
    page.mouse.wheel(0, 20000)
    cam5 = page.evaluate("lampApp.getCameraState()")
    page.mouse.move(cx, cy)
    page.mouse.wheel(0, -40000)
    cam6 = page.evaluate("lampApp.getCameraState()")
    limits_cam = page.evaluate("() => [lampApp.orbit.minPolar * 180 / Math.PI, lampApp.orbit.maxPolar * 180 / Math.PI, lampApp.orbit.minDistance, lampApp.orbit.maxDistance]")
    f2_ok = (abs(cam1["azimuthDeg"] - cam0["azimuthDeg"]) > 5 and abs(cam2["distance"] - cam1["distance"]) > 5
             and abs(cam3["polarDeg"] - limits_cam[0]) < 0.01 and abs(cam4["polarDeg"] - limits_cam[1]) < 0.01
             and abs(cam5["distance"] - limits_cam[3]) < 0.01 and abs(cam6["distance"] - limits_cam[2]) < 0.01)
    add("F2", f2_ok, "拖拽 160px：方位角 %.1f° → %.1f°；滚轮 300：距离 %.1f → %.1f；超量操作后俯仰停在 %.1f°/%.1f°、距离停在 %.1f/%.1f" % (
        cam0["azimuthDeg"], cam1["azimuthDeg"], cam1["distance"], cam2["distance"], cam3["polarDeg"], cam4["polarDeg"], cam5["distance"], cam6["distance"]))

    page.close()


def parts_rows_by_id(rows, part_id):
    for row in rows:
        if row["part_id"] == part_id:
            return row
    return {"geometry": "?"}


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def start_server(directory: pathlib.Path, port: int):
    handler = functools.partial(QuietHandler, directory=str(directory))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


# ---------------------------------------------------------------- 输出

def render_output(report: Report, rubric: dict) -> str:
    lines = []
    lines.append("可调臂台灯展示台 · 自动判定输出")
    lines.append("判定脚本：04-rubric/check.py（无头 Chromium，SwiftShader 软渲染；file:// 与本地服务各跑一遍）")
    lines.append("")
    lines.append("== 结构 ==")
    for cid in report.order:
        if cid.startswith("S"):
            lines.append("[%s] %s %s ｜ 实测：%s" % (cid, "PASS" if report.ok(cid) else "FAIL", STRUCTURE_TITLES[cid], report.measured(cid)))
    for group, ids in GROUPS:
        lines.append("")
        lines.append("== 判据 · %s ==" % group)
        for cid in ids:
            title = rubric.get(cid, {}).get("title", "")
            lines.append("[%s] %s %s ｜ 实测：%s" % (cid, "PASS" if report.ok(cid) else "FAIL", title, report.measured(cid)))
    s_ids = [c for c in report.order if c.startswith("S")]
    s_pass = sum(1 for c in s_ids if report.ok(c))
    c_pass = sum(1 for c in CRITERIA if report.ok(c))
    lines.append("")
    lines.append("== 汇总 ==")
    lines.append("结构 %d/%d PASS；判据 %d/%d PASS（%s）" % (
        s_pass, len(s_ids), c_pass, len(CRITERIA),
        "、".join("%s %d/%d" % (g, sum(1 for c in ids if report.ok(c)), len(ids)) for g, ids in GROUPS)))
    lines.append("结论：%s" % ("全部通过" if s_pass == len(s_ids) and c_pass == len(CRITERIA) else "有未通过项"))
    return "\n".join(lines) + "\n"


STRUCTURE_TITLES = {
    "S01": "四部分目录与仓库根文件齐全",
    "S02": "合同点名的文件齐全",
    "S03": "parts.csv 8 行、poses.csv 4 行",
    "S04": "需求原文：自拟声明、选题段、R1–R10",
    "S05": "rubric.md：4/8/5 条、判据示例逐字、R1–R10 双向覆盖",
    "S06": "页面标题的场景、题型、难度",
    "S07": "零外链：自写文件无外链、脚本本地引用",
    "S08": "gen_data.py 固定种子、复跑逐字节相同",
    "S09": "来源与授权：逐文件条目、第三方版本与许可证、授权段",
    "S10": "需求原文的表与数据文件、口径常量一致",
    "S11": "README.md 的打开、构建与判定指令",
    "S12": "两种启动方式：WebGL 上下文、无 console error、无外部请求",
    "S13": "判据与断言一一对应",
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="自动判定（结构 + 视觉/功能/定量判据）")
    parser.add_argument("--port", type=int, default=0, help="本地服务端口，缺省取空闲端口")
    parser.add_argument("--out", default=None, help="把输出另存为 UTF-8 文本")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", newline="\n")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.stdout.write("无法判定：缺少 Playwright（pip install playwright 后 playwright install chromium）。\n")
        return 2

    report = Report()
    try:
        structure_checks(report)
    except Exception as exc:  # 结构检查自身出错也要如实报告
        report.add("S01", False, "结构检查异常：%s" % exc)

    try:
        data = parse_scene_data(read_text(REF / "src" / "scene-data.js"))
        parts_rows = read_csv_rows(INPUTS / "parts.csv")
        poses_rows = read_csv_rows(INPUTS / "poses.csv")
        parts_f = {r["part_id"]: dict(r, length_cm=float(r["length_cm"]) if r["length_cm"] else None) for r in parts_rows}
        readme = read_text(REF / "README.md") if (REF / "README.md").is_file() else ""
        ctx = {
            "parts_rows": parts_rows,
            "poses_rows": poses_rows,
            "parts_f": parts_f,
            "consts": data["constants"],
            "palettes": data["palettes"],
            "readme_ok": ("双击" in readme and "python -m http.server 4173 --directory 03-reference" in readme
                          and "python 04-rubric/check.py" in readme and "零构建" in readme),
        }
        rubric = parse_rubric(read_text(RUBRIC)) if RUBRIC.is_file() else {}
        registry_ok = sorted(rubric) == sorted(CRITERIA) and all(CRITERION_R[c] == rubric[c]["rs"] for c in CRITERIA if c in rubric)
    except Exception as exc:
        sys.stdout.write("判定脚本异常：读不到必要的数据文件（%s）。\n" % exc)
        return 1
    report.add("S13", registry_ok, "check.py 的 17 条断言与 rubric.md 的判据编号、R 覆盖一一对应：%s" % yn(registry_ok))

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=CHROMIUM_ARGS)
            try:
                run_mode(browser, (REF / "index.html").as_uri(), "file://", "file://", report, ctx)
                httpd = start_server(REF, args.port)
                try:
                    port = httpd.server_address[1]
                    run_mode(browser, "http://127.0.0.1:%d/" % port, "http://", "http://127.0.0.1:%d/" % port, report, ctx)
                finally:
                    httpd.shutdown()
                    httpd.server_close()
            finally:
                browser.close()
    except Exception as exc:
        msg = str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
        if "Executable doesn't exist" in str(exc) or "playwright install" in str(exc):
            sys.stdout.write("无法判定：Chromium 不可用（%s）。请先运行 playwright install chromium。\n" % msg)
            return 2
        report.add("S12", False, "页面检查异常：%s" % msg)
        for cid in CRITERIA:
            report.add(cid, False, "未执行：页面检查异常")

    text = render_output(report, rubric)
    sys.stdout.write(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    all_ok = all(report.ok(c) for c in report.order)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
