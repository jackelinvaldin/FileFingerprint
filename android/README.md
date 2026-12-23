# 文件指纹 · Android 3.3.0

**[下载手机安装包](https://github.com/jackelinvaldin/FileFingerprint/releases/download/android-v3.3.0/FileFingerprint-3.3.0-Android.apk)** · [查看校验值](https://github.com/jackelinvaldin/FileFingerprint/releases/tag/android-v3.3.0) · [返回工程首页](../README.md)

适用于 Android 8.0 及以上的 ARM 手机，支持 arm64-v8a 和 armeabi-v7a。请将 Android System WebView 更新至 111 或更高版本。应用包名为 `cn.fileprint.app`，版本代码为 `33000`。

## 用手机扫描

1. 安装 APK。查重、还原和存储分析需要访问设备上的文件。Android 11 及以上版本会引导你到系统设置授予“所有文件访问权限”。应用清单未申请联网权限。
2. 在“新建扫描”中选“常规扫描”核对完全相同的文件，或选“AI 图片扫描”比较相似图片。选择文件夹后开始扫描。系统限制访问的目录会跳过。
3. 点图片可放大查看。左右滑动换图，双指缩放，下滑关闭预览。AI 匹配结果只供核对。
4. 从存储分析移入回收站的单个文件可能没有其他副本。删除前请核对备份，卸载前请先还原仍需保留的文件。

## 在 Windows 上构建

使用 Git Bash。安装 JDK 17、Android SDK Platform 35 和 Build Tools 35.0.0、Python 3.12 及 Node.js 22.12 或更高版本。默认 JDK 路径为 `C:\Program Files\Java\jdk-17`。SDK 路径可由 `ANDROID_HOME` 指定。

先在仓库根目录的 PowerShell 中获取 [ONNX Runtime Android 1.23.2](https://repo.maven.apache.org/maven2/com/microsoft/onnxruntime/onnxruntime-android/1.23.2/)。以下步骤会核对依赖的 SHA-256。

```powershell
Set-Location android
New-Item -ItemType Directory -Force -Path libs/ort | Out-Null
$url = 'https://repo.maven.apache.org/maven2/com/microsoft/onnxruntime/onnxruntime-android/1.23.2/onnxruntime-android-1.23.2.aar'
Invoke-WebRequest -Uri $url -OutFile libs/ort/ort.aar
$expected = '82048d1f462218adae4ba76477089ab0ba76093d84f733540066db1a8ba6b827'
if ((Get-FileHash -LiteralPath libs/ort/ort.aar -Algorithm SHA256).Hash -ne $expected) { throw '推理库校验失败' }
npm.cmd --prefix web ci
```

在 `android` 目录打开 Git Bash，运行 `bash build.sh`。默认生成的安装包位于 `%LOCALAPPDATA%\Temp\fileprint-android\release\fileprint.apk`。指定 `FP_BUILD` 时请使用独立的英文临时目录，构建会重建其中的 `release` 或 `test` 子目录。

**签名与升级**　仓库不保存签名密钥和密码。首次从全新副本构建时，脚本会在 `keys/` 下生成新的本机签名。该签名与已发布 APK 不同，无法覆盖安装原版。需要延续原签名时，请在受信任的本地环境中使用原有签名文件，并单独保管备份。

## 源码与许可

- [java](java/cn/fileprint/app) 实现文件扫描、存储分析、回收站、图片识别和后台服务。[web/src](web/src) 提供 Vue 界面及手势操作。
- [assets](assets) 已含离线模型。仅在更新模型时，才需要从相邻的 [software](../software) 环境执行 `make_assets.py`。
- [Android 推理库许可](licenses) 来自 [ONNX Runtime v1.23.2](https://github.com/microsoft/onnxruntime/tree/v1.23.2)。另见[模型说明及许可](../software/docs/AI模型许可)和[界面依赖与字体许可](../software/docs/第三方许可.txt)。
