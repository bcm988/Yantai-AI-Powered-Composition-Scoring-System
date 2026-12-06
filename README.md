# 砚台 · AI 高中语文作文评阅系统

砚台是供教师使用的本地作文评阅工作台。上传多页手写作文后，系统逐页识别，按本场题目和量表独立评分，并保存原图、文本、成绩和教师复核记录。V1.1 使用 60 分制，支持 Windows 桌面和浏览器。

![砚台 V1.1 桌面工作台](docs/preview-desktop.png)

## Windows 安装与升级

1. 下载 `Yantai-1.1.0-Windows-x64-Setup.exe`。运行环境为 Windows x64 和 Microsoft Edge WebView2 Runtime。
2. **从旧便携版升级**时，先退出砚台，备份数据，然后在安装向导里选中原来含有 `Yantai.exe` 的文件夹。原有作文、成绩和模型配置会随原数据目录继续使用。使用本安装包安装过的版本会自动沿用安装位置。
3. 从开始菜单打开砚台，在「模型设置」配置图像识别和作文评分服务，即可新建考试。便携包、自定义数据目录和备份操作见[桌面使用指南](docs/desktop-guide.md)。

## 评阅与复核

- **上传**。单份作文最多 20 页，可调整顺序。批量图片按 `编号_姓名_页码.jpg` 命名，页码从 1 开始，同编号合并。支持 JPG、PNG、WebP。
- **识别**。常规作文自动进入评分。字迹严重难辨、疑似缺页或文本不足 200 个非空白字符时，教师对照原图核对并保存文本后再继续。
- **评分**。默认量表优先使用整卷阅卷经验。切题、论点有支撑或叙事完整、没有影响整体判断的问题时，从 48 分起评，依据亮点上调。系统分别记录判档、分项证据和适用的专项扣分。评分温度为 `0.2`，OCR 温度为 `0`。教师也可为新考试自定义量表。
- **成绩**。有效的模型原始分只写入一次。教师复核时可填写姓名和理由，追加成绩版本。平均分、分布和 Excel 使用当前有效分；归档可追溯原始分和每一次复核。
- **导出**。Excel 包含编号、姓名、得分、备注和五列复核信息。考试 ZIP 用于保存该场资料，整机迁移需要在退出应用后备份完整数据目录。

## 模型与数据

「模型设置」可分别指定兼容 Chat Completions 的服务地址、模型名称和 API Key。OCR 模型须支持图片输入。识别会将作文图片发送给所选 OCR 服务，评分会将本场评阅依据和单份作文文本发送给所选评分服务，费用由服务商收取。

数据默认位于程序旁的 `data/`，可用 `APP_DATA_DIR` 或桌面参数 `--data-dir` 更改。SQLite、模型密钥和作文归档都在这个目录。界面保存的密钥文件 `secrets.json` 为明文；也可用环境变量 `OCR_API_KEY` 和 `GRADING_API_KEY` 提供密钥。上传源码只需项目文件，发行安装包可作为 GitHub Release 附件。

## 从源码运行

在 Windows 上准备 Python 3.11、Node.js 22.12+ 或兼容的更新版本及 npm，运行：

```powershell
.\start.bat
```

脚本会建立 Python 虚拟环境、安装锁定依赖并构建前端。服务默认位于 `http://127.0.0.1:8000`。在已安装依赖并构建前端的环境中，可使用 `.\start.bat -SkipInstall -SkipBuild`。本地开发配置示例见 [.env.example](.env.example)。

## 构建 Windows 发行包

安装 Inno Setup 6（本次构建使用 6.7.3），在项目根目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-desktop.ps1
```

构建脚本从 `frontend/package.json` 读取版本号，在 `release/` 生成安装程序和便携 ZIP。如果编译器位于自定义位置，可传入 `-IsccPath 'D:\Tools\Inno Setup 6\ISCC.exe'`。安装器定义在 [packaging/yantai.iss](packaging/yantai.iss)。

## 开发验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q
cd frontend
npm.cmd run build
$env:PLAYWRIGHT_BROWSER_CHANNEL = 'msedge'
npm.cmd run test:e2e
```

评分对照工具接收列为 `sample_id,teacher_score,baseline_score,v11_score` 的匿名 CSV，计算偏差、平均绝对误差和各档指标。用法为 `python tools/evaluate_scores.py 对照.csv`。实现说明见[架构文档](docs/architecture.md)。
