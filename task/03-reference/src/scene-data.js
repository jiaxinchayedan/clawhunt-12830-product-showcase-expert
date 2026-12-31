/* 本文件由 task/tools/gen_data.py 生成（种子 12830），请勿手改。 */
/* 长度单位：cm；桌面（展台台面）为高度零点。 */
/* pointLightIntensity 是显示用的点光源强度：场景长度按 cm 计，取基准光强（cd）的 200 倍。 */
var LAMP_DATA = {
  "seed": 12830,
  "unit": "cm",
  "constants": {
    "halfConeDeg": 40,
    "baseIntensityCd": 36,
    "headNeckCm": 7.6,
    "headLiftCm": 0.2,
    "shoulderMinDeg": 0,
    "shoulderMaxDeg": 90,
    "elbowMinDeg": 0,
    "elbowMaxDeg": 180,
    "dimMinPct": 0,
    "dimMaxPct": 100,
    "panelWidthPx": 340,
    "pointLightIntensity": 7200,
    "shadeEmissiveMax": 0.85,
    "emissiveColor": "#ffd9a0",
    "standColor": "#525866",
    "backgroundColor": "#11141b"
  },
  "parts": [
    {
      "id": "base",
      "name": "底座",
      "geometry": "CylinderGeometry",
      "materialKey": "metal",
      "lengthCm": 2.0,
      "widthCm": null,
      "heightCm": null,
      "radiusCm": 9.2,
      "note": "压在展台上的配重圆盘，立柱从圆心穿过；length_cm 为圆盘厚度"
    },
    {
      "id": "column",
      "name": "立柱",
      "geometry": "CylinderGeometry",
      "materialKey": "metal",
      "lengthCm": 35.8,
      "widthCm": null,
      "heightCm": null,
      "radiusCm": 1.2,
      "note": "竖直立在底座上；length_cm 即立柱高（桌面到肩关节）"
    },
    {
      "id": "lower_arm",
      "name": "下臂",
      "geometry": "BoxGeometry",
      "materialKey": "metal",
      "lengthCm": 30.4,
      "widthCm": 1.6,
      "heightCm": 1.0,
      "radiusCm": null,
      "note": "肩关节到肘关节的臂杆；length_cm 即下臂长，width_cm/height_cm 为截面"
    },
    {
      "id": "upper_arm",
      "name": "上臂",
      "geometry": "BoxGeometry",
      "materialKey": "metal",
      "lengthCm": 26.4,
      "widthCm": 1.4,
      "heightCm": 0.9,
      "radiusCm": null,
      "note": "肘关节到灯头关节的臂杆；length_cm 即上臂长，width_cm/height_cm 为截面"
    },
    {
      "id": "head",
      "name": "灯头",
      "geometry": "BoxGeometry",
      "materialKey": "metal",
      "lengthCm": 10.8,
      "widthCm": 3.2,
      "heightCm": 2.4,
      "radiusCm": null,
      "note": "灯头关节前伸的悬臂灯头座，灯罩吊在它前端下方；length_cm 沿前伸方向"
    },
    {
      "id": "shade",
      "name": "灯罩",
      "geometry": "LatheGeometry",
      "materialKey": "shade",
      "lengthCm": 7.2,
      "widthCm": 1.5,
      "heightCm": null,
      "radiusCm": 6.04,
      "note": "锥形灯罩；length_cm 为关节到下沿的深度，width_cm 为顶口半径，radius_cm 为下沿半径"
    },
    {
      "id": "knob",
      "name": "关节旋钮",
      "geometry": "TorusGeometry",
      "materialKey": "accent",
      "lengthCm": null,
      "widthCm": 0.55,
      "heightCm": null,
      "radiusCm": 2.4,
      "note": "肩、肘两处旋钮（同一网格的两个实例）；radius_cm 为环半径，width_cm 为管半径"
    },
    {
      "id": "stand",
      "name": "展台",
      "geometry": "LatheGeometry",
      "materialKey": "stand",
      "lengthCm": 6.0,
      "widthCm": null,
      "heightCm": null,
      "radiusCm": 54.0,
      "note": "承托台灯的圆形展台；台面是高度零点，length_cm 为展台厚度"
    }
  ],
  "poses": [
    {
      "id": "reading",
      "name": "阅读",
      "shoulderDeg": 35,
      "elbowDeg": 115,
      "dimPct": 85,
      "note": "灯头压在书本上方，光斑集中"
    },
    {
      "id": "drafting",
      "name": "绘图",
      "shoulderDeg": 45,
      "elbowDeg": 110,
      "dimPct": 95,
      "note": "灯头压低靠近图面，最亮"
    },
    {
      "id": "night",
      "name": "夜灯",
      "shoulderDeg": 20,
      "elbowDeg": 110,
      "dimPct": 15,
      "note": "灯头抬高、调光压低，光斑大而暗"
    },
    {
      "id": "display",
      "name": "陈列",
      "shoulderDeg": 0,
      "elbowDeg": 95,
      "dimPct": 50,
      "note": "下臂竖直、上臂平伸，橱窗陈列"
    }
  ],
  "palettes": [
    {
      "id": "mist",
      "name": "晨雾白",
      "metal": "#d7dbe2",
      "accent": "#e2763a",
      "shade": "#f3efe6"
    },
    {
      "id": "ink",
      "name": "曜石黑",
      "metal": "#2a2e35",
      "accent": "#c9a44c",
      "shade": "#3b4049"
    },
    {
      "id": "pine",
      "name": "松针绿",
      "metal": "#3d6a58",
      "accent": "#ead9ae",
      "shade": "#dde8df"
    }
  ]
};
