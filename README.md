<p align="center">
  <img src="paper.png" width="96" height="96" alt="纸上 PDF 编辑器图标" />
</p>

<h1 align="center">纸上 · PDF 编辑器（PaperEdit）</h1>

<p align="center">
  Windows 本地离线 PDF / 图片无痕编辑器，优先保留原版式与原始字迹像素，单击原文即可直接修改。<br/>
  原位字格与段落自动换行 · 原稿/改后拉帘对比 · 矢量标注与表单打勾 · 物理安全脱敏 · 剪贴板截图直粘改字 · 8 款内置免费商用字体 · 零联网
</p>

<p align="center">
  <a href="https://github.com/NorthenCedar/paper-edit/releases/latest">下载桌面版 (.zip)</a> ·
  <a href="https://github.com/NorthenCedar/paper-edit/releases">发布页 (Releases)</a> ·
  <a href="使用说明.txt">使用说明</a>
</p>

---

## 直接下载与使用（免安装）

1. 在 [Releases](https://github.com/NorthenCedar/paper-edit/releases) 下载最新桌面免安装包（`PaperEdit-v*.zip`，已内置全部运行环境、RapidOCR 与本地修复模型 `lama_fp32.onnx`，**无需安装 Python，无需联网**）。
2. 解压到任意目录，**保持 `PaperEdit.exe` 与旁边的 `_internal` 文件夹在一起**。
3. 双击 **`PaperEdit.exe`** 启动：默认载入两页练习册，可直接点击标题体验，也可把自己的 **PDF / JPG / PNG** 拖进窗口，或直接按 **`Ctrl+V`** 粘贴刚截好的图进入改字（按住 `Shift` 拖入 PDF 可将其页面插入到当前页后）。
4. 按 **`Ctrl+S`** 另存为副本，原件始终保留。单张图片默认按原像素尺寸另存为 PNG，也可选择 JPG、WebP 或 PDF。随时按 **`F1`** 或点左下角 **「快捷键」** 查看完整快捷键速查。

> 系统要求：Windows 10 / 11（64 位）。在开启系统透明效果的 Windows 11 上会自动启用无边框毛玻璃、圆角、原生最小化/还原/最大化动画与分屏贴靠。

---

## 核心功能

| 模块 | 说明 |
| --- | --- |
| **原位文字与段落编辑** | 单击正文即可在纸面与右侧栏同步输入（透明所见即所得、Windows 风格 8 手柄选框），右侧内置 **原稿 / 改后左右拉帘对比器**（悬停同步放大对比）；优先复用 PDF 原有字形；内置 **8 款 SIL OFL 1.1 免费商用中文字体**（惰性按需加载，极速启动）与**本地字体库**免安装拖入自动匹配。 |
| **扫描件 / 图片无痕编辑** | 单张图片与扫描件支持**行中原位字格编辑**（只替换改动字格、增删字平移未改原像素）、**多行段落自动换行**、**全篇字形复用**（从本行/本页/邻页借用真实原字迹），并自动校准原图字距、笔画粗细、模糊清晰度与墨色；图片原尺寸无损另存为 PNG/JPG/WebP/PDF，非编辑区域 0 像素变化。 |
| **复杂背景、手写体与倾斜字** | 复杂纹理/渐变照片采用 CIELAB 感知掩膜 + 局部色温对齐 + 纸纹/颗粒匹配修复；自动识别倾斜文字角度并透视扶正识别、沿原角度写回；支持右侧栏 **角度微调（`±45°`）** 与 **「融入质感」**；艺术字/商标/手写体删改优先逐字抠图保留原字迹。 |
| **AI 无痕擦除 & 物理安全脱敏** | 「擦除 / 脱敏」（快捷键 `7`）双模式切换：**AI 无痕擦除**用本地 LaMa 保留纸纹抹除水印/日期/污点；**安全涂黑 / 涂白脱敏**基于 PyMuPDF `apply_redactions` 物理销毁选区内的 PDF 文字流与底层位图像素，另存后无法反选复制或恢复。 |
| **矢量标注与表单打勾** | 「标注 / 打勾」（快捷键 `8`）支持半透明荧光高亮、矢量矩形框注、箭头指引，以及单击/拖框快速放置 **打勾 ✓ / 叉号 ✗ / 圆圈 ○**，可调 5 种预设色 + 自选色与线宽，支持 `Ctrl+Z` 撤销。 |
| **剪贴板截图直粘 & 签名印章库** | 空闲时按 `Ctrl+V` 直接把剪贴板截图载入改字（编辑中可选新建或贴为插图），`Ctrl+Shift+V` 直接作为插图贴入当前页；「插图」支持 **自动去白底导入签名 / 红章** 并存入本地图章库一键复用。 |
| **全文查找与替换** | 按 `Ctrl+F` / `Ctrl+H` 默认同时检索普通文字、扫描件、嵌入图片、倾斜文字与矢量轮廓字；涉及识别文字的替换先弹出前后对照预览，确认后整批提交为一次撤销。 |
| **规则表格编辑** | 「改表格」（快捷键 `5`）支持单击单元格填写（`Tab` / `Shift+Tab` 切换）、拖动内部分隔线调整行高/列宽、上下插行与左右插列，保持表格外框固定。 |
| **多页批量管理与导出** | 左侧缩略图支持拖拽排序与 `Ctrl`/`Shift` 多选，右键可批量 **顺/逆时针旋转 90°**、**导出本页为高清 PNG/JPG**、**提取所选页为新 PDF**、**批量删除**、插空白页或合并 PDF；顶部「最近」一键重开最近文档。 |
| **高效交互与异常恢复** | `Ctrl+滚轮` 鼠标锚点缩放、`Space + 拖动` 或中键平移画布、数字键 `1–8` 与左侧 8 个工具 1-to-1 对齐并带角标提示、按住 `\` 对比原稿、胶囊 Toast 提示与页面渲染 LRU 缓存；修改自动写入本地恢复副本。 |

> 隐私提示：**「AI 无痕擦除」**与普通背景覆盖仅用于视觉编辑；如需彻底清除身份证号、手机号、金额等敏感内容，请切换到 **「擦除 / 脱敏（快捷键 `7`）→ 安全涂黑 / 涂白脱敏」**，以物理销毁底层文字流与位图像素。

---

## 常用快捷键（应用内按 `F1` 可随时查看）

| 快捷键 | 功能 |
| --- | --- |
| `Ctrl+O` / `Ctrl+S` | 打开文件 / 另存 PDF 或原尺寸图片副本 |
| `Ctrl+V` / `Ctrl+Shift+V` | 粘贴剪贴板截图直接改字 / 直接作为插图贴到当前页 |
| `Ctrl+F` / `Ctrl+H` | 查找 / 查找并替换（含扫描件、图片与倾斜字） |
| `F3` / `Shift+F3` | 下一处 / 上一处匹配 |
| `Ctrl+Z` / `Ctrl+Y` | 撤销 / 重做 |
| `Ctrl+B` / `Ctrl+I` / `Ctrl+U` / `Ctrl+Shift+X` | 局部加粗 / 斜体 / 下划线 / 删除线 |
| `Enter` / `Ctrl+Enter` / `Shift+Enter` | 单行应用 / 段落应用 / 强制换行 |
| `Esc` | 放弃编辑、取消拖动、退出吸色、取消识别或关闭查找 |
| `1` – `8`（空闲时） | 与左侧 8 个工具 1-to-1 对齐（`7` 擦除 / 脱敏，`8` 标注 / 打勾） |
| `Space + 拖动` / `中键拖动` | 抓手平移画布 |
| `Ctrl+滚轮` / `Ctrl+=` / `Ctrl+-` | 鼠标锚点缩放 / 放大 / 缩小 |
| 按住 `\` 键 | 非输入焦点时快速对比原稿 |
| `PgUp` / `PgDn`（编辑时加 `Ctrl`） | 上一页 / 下一页 |
| `Tab` / `Shift+Tab` | 表格单元格切换 |
| `Shift + 拖入 PDF` | 将 PDF 页面插入到当前页后 |
| `F1` / `Ctrl+/` | 打开应用内快捷键速查与使用技巧 |

---

## 目录结构

```text
paper-edit/
├── app.py              # 主窗口、画布交互与编辑流程入口
├── desk.py             # 北杉风格无边框窗口、Win32 原生缩放/动画与毛玻璃合成
├── ui_polish.py        # 快捷键速查窗、原稿/改后拉帘对比器、胶囊 Toast、拖放浮层与页面缓存
├── annotations.py      # 矢量标注（高亮/框注/箭头/打勾/叉号/圆圈）与物理安全脱敏引擎
├── engine.py           # PDF 解析、倾斜扶正 OCR、字体/墨色匹配与写回引擎
├── scan_blend.py       # 扫描件/照片光学柔边与纸纹融合合成
├── scan_slots.py       # 扫描件行中原位字格切分与原像素平移
├── scan_match.py       # 扫描字形、笔画粗细、模糊清晰度与基线自动校准
├── scan_paragraph.py   # 扫描段落多行自动换行与行距保持
├── scan_small.py       # 低清/小字号字体匹配与复核
├── scan_preview.py     # 扫描改字实时无痕预览合成
├── glyph_finder.py     # 全篇/跨页原图字形借用
├── glyph_cutout.py     # 艺术字/商标/手写体逐字透明抠图保留
├── local_fonts.py      # 本地字体库与内置 8 款免费商用字体管理
├── font_dialog.py      # 本地字体导入、试排与管理窗口
├── bundled_fonts/      # 8 款 SIL OFL 1.1 开源商用中文字体及授权文件
├── restore.py          # 本地 LaMa ONNX 背景修复（Lab 掩膜、色温对齐与颗粒匹配）
├── stamps.py           # 签名/印章去白底、本地图章库与最近文件管理
├── faces.py            # 原字形复用与字号/基线估计
├── typeset.py          # 智能排版、换行与自动续页
├── paragraphs.py       # 段落识别与跨行光标映射
├── text_format.py      # 局部样式（加粗/字色）与实时预览
├── cells.py            # 表格单元格识别
├── grid_edit.py        # 规则网格增删行列与线框调整
├── geometry_edit.py    # 文本块/图片移动与等比缩放
├── gestures.py         # 纸面指针手势
├── document_ops.py     # 文档批处理、页面旋转/提取/导出与替换生成
├── document_ui.py      # 查找栏、多选页面菜单、图章库与图片放置界面
├── visual_search.py    # 图片/扫描件/倾斜字 OCR 查找与笔画裁切
├── search_review.py    # 替换前后对照预览对话框
├── recovery.py         # 本地异常恢复副本管理
├── paper.ico / .png    # 应用图标
├── 练习册.pdf / 表格练习.pdf  # 内置练习样例
├── requirements.txt    # Python 依赖清单
├── build.ps1           # PyInstaller 打包脚本
└── verify.ps1          # 打包产物自检脚本
```

---

## 从源码运行与打包

需要 Windows 10/11 与 **Python 3.12**。

```powershell
git clone https://github.com/NorthenCedar/paper-edit.git
cd paper-edit

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

由于体积超过 GitHub 单文件 100 MB 限制，仓库源码中不包含 `models/lama_fp32.onnx`（约 198 MB）：
- 如需本地 AI 背景修复，可从上方 [Release 压缩包](https://github.com/NorthenCedar/paper-edit/releases/tag/v0.9.20) 中取出 `_internal/models/lama_fp32.onnx` 放到仓库的 `models/lama_fp32.onnx`；
- 即使没有该模型，普通文字编辑、表格、页面管理及纯色/快速修补模式仍可正常使用。

```powershell
# 从源码启动
.\.venv\Scripts\python.exe app.py

# 打包为免安装目录（输出至 stage\PaperEdit）
.\build.ps1

# 运行自检（对 bin\PaperEdit\PaperEdit.exe 执行 --self-test）
.\verify.ps1
```

更详尽的功能说明与练习步骤见 [使用说明.txt](使用说明.txt)。
