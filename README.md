# 文件指纹 · Windows 与 Android

文件改了名字、放在不同目录，仍然可以按内容找出副本。对裁剪过、压缩过或调过色的照片，可以单独运行 AI 图片扫描，逐对放大核对。扫描和图片处理都在本机完成。

## 下载 3.3.0

| 设备 | 安装包 | 说明 |
| --- | --- | --- |
| Windows 10 / 11 x64 | **[下载 EXE](https://github.com/jackelinvaldin/FileFingerprint/releases/download/v3.3.0/FileFingerprint-3.3.0-Windows-x64.exe)** | [版本与校验值](https://github.com/jackelinvaldin/FileFingerprint/releases/tag/v3.3.0) · [使用说明](software/docs/软件说明.txt) · [更新表](software/更新记录/内容更新表_3.3.0.csv) |
| Android 8.0 及以上，ARM 手机 | **[下载 APK](https://github.com/jackelinvaldin/FileFingerprint/releases/download/android-v3.3.0/FileFingerprint-3.3.0-Android.apk)** | [版本与校验值](https://github.com/jackelinvaldin/FileFingerprint/releases/tag/android-v3.3.0) · [安装、权限和构建](android/README.md) |

手机端需要 Android System WebView 111 或更高版本。首次扫描会请求文件访问权限。两端的扫描记录、反馈学习和独立回收站都保存在各自的设备上。

![文件指纹 3.3.0 首页，可选常规扫描或 AI 图片扫描](images/scan-home.png)

## Windows 安装与使用

适用于 Windows 10 或 11 的 x64 电脑。下载上方的 EXE，双击按向导安装。电脑缺少 Microsoft Edge WebView2 时，安装程序会联网补齐。此版本未签名，安装前可按发布页的 SHA-256 核对文件。

| 你想做的事 | 从哪里开始 | 怎么判断结果 |
| --- | --- | --- |
| 查找完全相同的文件 | 新建扫描 → 常规扫描 | 默认按大小筛选，再比对 SHA-256 和逐字节内容。核对后勾选多余副本，每组至少保留一份。 |
| 对比相似照片 | 新建扫描 → AI 图片扫描 | 并排或滑动对比。“确认相似”和“不同”可训练本机偏好排序。AI 扫描只读。 |
| 按名称、路径查找文件 | 快速查找 · Ctrl + 3 | 支持指定磁盘或文件夹。点击“定位”在资源管理器中查看。 |
| 看空间用在哪里 | 存储分析 · Ctrl + 6 | 点击环形图逐层查看，按类型或大小筛选。选择“在此查重”可直接扫描当前目录。 |
| 找回移走的文件 | 回收站 · Ctrl + 4 | 选择文件后点击“还原”。同名时可另取文件名。 |

**删除前请核对备份。** 软件使用独立回收站，移入后仍占用磁盘空间。存储分析移入的“单个文件”可能只有一份，彻底删除后无法撤销。移动扫描目录或卸载软件前，请先还原需要的文件。

## Windows 3.3.0 更新

- 新增存储分析，可查看整台电脑、单个磁盘或指定目录，支持按目录和类型查看占比。
- 列出当前位置最大的 1,000 个文件，支持筛选、定位、移入回收站和撤销。系统文件和受保护文件只供查看。
- 增加单个文件的删除风险提示，修复启动时快速切页导致水幕高度异常的问题。

## 从源码运行 Windows 版

准备 Python 3.12 x64、Node.js 22.12 或更新版本，以及 Microsoft Edge WebView2 Runtime。以下命令从仓库根目录的 PowerShell 运行。

```powershell
Set-Location software
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe launcher.py
```

模型权重位于 `software/models/`，常规图片指纹比对和独立 AI 扫描均可离线运行。重新训练同源判别模型时，参阅[训练与评估说明](software/docs/AI模型许可/同源判别模型.txt)。训练图片不在仓库内。

### 测试与打包

保持在 `software` 目录下。测试使用生成的样本，建议在全新的工作目录中运行。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe tools/release_notes.py --check
```

制作安装程序还需要 PowerShell 7、带简体中文语言文件的 Inno Setup 7 和 [Microsoft WebView2 Evergreen Bootstrapper](https://developer.microsoft.com/microsoft-edge/webview2/)。把微软引导程序保存为 `packaging/MicrosoftEdgeWebview2Setup.exe`，再按本机实际路径指定 `ISCC.exe`。

```powershell
pwsh -File .\tools\build.ps1 -Compiler "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe"
```

构建脚本会运行测试、编译界面、生成安装程序，并按新安装包的实际校验值更新表格。输出目录为仓库根目录下的 `交付/3.3.0/`。

## 工程导航

| 位置 | 内容 |
| --- | --- |
| [android](android) | 手机端 Java 引擎、触控界面、模型资源和 APK 构建脚本 |
| [软件结构与开发说明](software/README.txt) | 启动入口、目录说明、样本生成和测试方法 |
| [app](software/app) | 桌面窗口、扫描引擎、存储分析、回收站、AI 比对和反馈学习 |
| [frontend/src](software/frontend/src) · [界面设计](software/DESIGN.md) | Vue 界面、主题样式、交互和动效 |
| [tests](software/tests) · [tools](software/tools) | 自动化测试、训练、性能对照和打包工具 |
| [模型与许可](software/docs/AI模型许可) · [第三方许可](software/docs/第三方许可.txt) | 模型来源、权重说明及依赖和字体许可 |

主分支包含两个平台的 3.3.0 源码。`v3.3.0` 对应 Windows 发布快照，`android-v3.3.0` 在同一份桌面源码上加入手机端。源码使用范围见[原工程说明](software/README.txt)，第三方组件沿用各自许可。
