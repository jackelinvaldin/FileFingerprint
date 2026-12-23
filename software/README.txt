文件指纹毕业设计源码

桌面版 3.3.0。
本项目对应《基于文件指纹的重复文件检测与清理系统的设计与实现》。
技术：Python 3.12、FastAPI、Uvicorn、Vue 3、Vite、SQLite、Pillow、ImageHash。

源码运行（Windows）
1. 安装Python 3.12与Node.js 22.12以上。
2. 在software目录创建虚拟环境：python -m venv .venv
3. 安装依赖：.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
4. 在frontend目录执行npm ci，然后npm run build。
5. 回到software目录执行.venv\Scripts\python.exe launcher.py。
程序直接创建Windows软件窗口，不启动外部浏览器。内部服务仅监听本机，端口自动选择。开发测试可用--headless禁用窗口，--debug-port仅用于本地验收。

文件说明
app/filesystem.py：流式读取、稳定文件句柄、Windows句柄重命名和清除。
app/engine.py 负责 SQLite 存储、扫描、指纹及字节核验、清理计划、还原与彻底删除、故障核对和 CSV。
app/scan_pictures.py 对 64 位图片指纹逐行计算精确汉明距离，按需展开字节相同的副本。大图库复用 NumPy 缓冲区，最多返回 2000 对供人工核对。
app/scan_io.py 负责扫描目录、打开只读文件、限制并发和有序返回。
app/ai_vision.py 使用 ONNX Runtime CPU 加载 models/mobilenetv2-gap.onnx，模型来源、变更及许可见 docs/AI模型许可。使用项目自带权重即可离线运行。
app/ai_matcher.py 加载 models/pair-v1.npz，负责图片对的特征组合与神经网络推理。训练与验证步骤见 docs/AI模型许可/同源判别模型.txt。
app/ai_assist.py 负责可取消的视觉分析、特征缓存、手选图片及学习样本管理。app/ai_rank.py 分块比较 1280 维特征，并使用人工反馈做个性化排序。测试见 tests/test_ai_*.py。
app/results.py 按页读取重复组、成员与可预览图片，按文件路径匹配全部结果。
app/recycle.py：创建本软件独立回收站的同卷存储目录，生成不重复的存储路径。
app/finder.py 负责仅在内存中保留的文件列表，支持指定文件夹或本机固定磁盘、分页、筛选及资源管理器定位。
app/storage.py 负责存储分析：每个文件夹只调用一次系统目录读取，取得文件名、占用大小、时间和文件编号，不打开文件。硬链接只计一次，结果以列式数组保存在内存中。选中的大文件由 app/engine.py 的 isolate_file 核验后移入独立回收站。
app/look.py：读取已保存的外观，让窗口底色、标题栏和首帧颜色从一开始就跟随主题。
app/desktop.py：独立窗口、窗口关闭/取消扫描、单实例激活、原生选择与报告保存。
app/server.py：本机API、会话与来源校验、文件夹选择器、图片缩略图、静态前端。
launcher.py：单实例、本机端口、桌面窗口启动、正常退出及日志。
frontend/src：可编辑的Vue界面。views 为六个页面，parts 为控制条、命令面板、对话框等部件，lib/model.js 管理状态，lib/arches.js 由 SHA-256 生成拱形标识，lib/falls.js 与 parts/Falls.vue 绘制水幕和大指纹，lib/flow.js 负责流动高亮、惯性滚动和按钮反馈，lib/tips.js 绘制悬停提示，lib/space.js 与 parts/Donut.vue 管理存储分析状态并绘制环形图，parts/Pick.vue、Stepper.vue、Slider.vue 为下拉列表、数字框和滑块，style 存放配色、标题字体与基础样式。
tools/generate_icon.py：用同一拱形标识算法绘制程序图标。
tools/build_font.py：从 Windows 11 自带的开源字体 Noto Sans SC 裁出标题字体，只保留界面用字。修改界面文案后重新运行，需要 fontTools。
app/preview.py：核验扫描快照，生成缩略图及大图预览。
tests/test_engine.py、tests/test_recycle.py、tests/test_preview.py、tests/test_finder.py、tests/test_results.py、tests/test_scan_speed.py、tests/test_storage.py 覆盖核心流程和边界测试。
tools/make_samples.py：生成一次性可重建的测试素材，不覆盖现有素材。
tools/benchmark.py：生成1000/5000/10000文件的对比实验，交替执行全量哈希与大小预筛选，每种至少3次。
tools/ui_check.cjs：通过 Playwright 验收本地界面。先以 --headless --data-dir .qa/e2e 启动程序，使用独立的空测试目录，在 software 目录运行 npm.cmd install --no-save --package-lock=false playwright，然后运行 node tools/ui_check.cjs。需安装 Microsoft Edge。请只使用新建的空验收目录，本脚本会在生成的样本中验证永久清除。
tools/build.ps1：使用 PowerShell 7 运行，-Compiler 指向带简体中文语言包的 Inno Setup 7 编译器 ISCC.exe。安装包生成在上一级交付目录下的版本子目录。
tools/release_notes.py：每次发布请为新版本补充变更记录。构建时同步生成独立 HTML、CSV 更新表至 software/更新记录，保留每个版本并写入安装包校验值。
packaging/setup.iss：中文安装包、当前用户安装、快捷方式与卸载配置。
docs：使用说明、第三方许可和数据库结构。

测试：.venv\Scripts\python.exe -m pytest -q
生成素材：.venv\Scripts\python.exe tools/make_samples.py 新素材目录
对比实验：.venv\Scripts\python.exe tools/benchmark.py 新实验目录 --count 5000 --repeats 3
实验会写入该新目录，不使用真实重要资料。目录已经存在时会拒绝覆盖。

数据与文件安全
扫描结果为检测时的快照。移入独立回收站前会重新校验副本内容。移入时文件仍占用原磁盘空间。SQLite提交不能撤销文件移动，操作日志用于启动时核对，歧义状态交给人工处理。
首次打开旧数据库时会对缺少恢复路径列的旧库自动备份记录，升级后不要切回 1.1 版写入。
修改恢复逻辑前，请先阅读并运行故障和冲突测试。不要把最终清除改成未经复核的批量直接删除。

许可
本项目源码提供给刘世杰用于本毕业设计的学习、修改和提交。第三方库保留各自许可。安装包未购买代码签名证书。
