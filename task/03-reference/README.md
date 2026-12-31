# 参考成品 · 可调臂台灯展示台

零构建、零外链的 Three.js 展示台：八个程序化部件拼出一盏可调臂台灯和它的展台，自写轨道相机，面板里有四个姿态预设、两个关节角滑块、一个调光滑块、三个配色和三个读数。

## 打开

- 双击 `03-reference/index.html`，用浏览器直接打开（file://）。
- 或者在 `task/` 目录运行 `python -m http.server 4173 --directory 03-reference`，再访问 `http://127.0.0.1:4173/`。

两种方式都不需要联网，也不需要安装依赖。

## 构建

没有构建步骤。`index.html` 用 `<script>` 依次加载 `vendor/three.min.js`、`src/scene-data.js`、`src/scene.js`，其余样式写在 `index.html` 里，字体用系统字体栈。

## 操作

- 画布：拖拽旋转，滚轮缩放；俯仰角与距离有限位。
- 姿态预设：点一下同时写入肩角、肘角与调光。
- 关节：肩关节角 0–90°，肘关节角 0–180°。
- 调光：0–100%，同时改点光源强度与灯罩自发光强度。
- 读数：灯头高度、照射半径、照度估计，由臂长、角度与调光算出。
- 配色：晨雾白、曜石黑、松针绿，改金属件、旋钮、灯罩三处颜色。

## 文件

| 文件 | 说明 |
| --- | --- |
| `index.html` | 页面结构与样式 |
| `src/scene-data.js` | 页面数据，由 `tools/gen_data.py` 生成（固定种子 12830），请勿手改 |
| `src/scene.js` | 场景、联动、读数与轨道相机，自写 |
| `vendor/three.min.js` | three.js 0.149.0（MIT），原样复制 |
| `vendor/THREE-LICENSE.txt` | three.js 的 MIT 许可证全文 |

## 重新生成数据

在仓库根目录运行 `python task/tools/gen_data.py`，会重新生成 `02-inputs/parts.csv`、`02-inputs/poses.csv`、`02-inputs/参考图-布局.svg` 与 `03-reference/src/scene-data.js`。种子固定，重复运行产物逐字节相同。

## 判定

在 `task/` 目录运行 `python 04-rubric/check.py`，或在仓库根目录运行 `python task/04-rubric/check.py`。

脚本用无头 Chromium（SwiftShader 软渲染）各以 file:// 和本地服务启动页面，先做结构检查，再按 `04-rubric/rubric.md` 的 17 条判据逐条操作并断言，输出每条的 pass/fail 与实测值。全部通过时退出码为 0，有未通过项时为 1。

- 需要 Playwright：`pip install playwright` 后 `playwright install chromium`。缺少 Playwright 或 Chromium 时脚本以退出码 2 结束并写明原因，不会假装通过。
- `--port N` 指定本地服务的端口，缺省取系统分配的空闲端口。
- `--out FILE` 把输出另存为 UTF-8 文本。
