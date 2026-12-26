# 开发与发布指南

## 环境

- Windows 10/11
- Python 3.11–3.13
- 依赖锁定：`PyQt6>=6.11,<6.12`、`PyQt6-WebEngine>=6.11,<6.12`、`PyQt6-Fluent-Widgets[full]>=1.11.3,<2`

> 版本锁定原因：QFluentWidgets 1.11.3 要求 `PyQt6-Qt6<6.12.0`；QtWebEngine 需在 `QApplication` 创建前设置 `AA_ShareOpenGLContexts`。

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## 目录结构

```
pta-ai-resolver/
├── main.py                     # 入口：高 DPI、图标、全局异常钩子
├── app/
│   ├── ui/                     # FluentWindow、功能页、登录弹窗、主题
│   ├── core/                   # PTA 协议、AI 解题、沙箱、任务编排、回灌闭环
│   ├── infra/                  # SQLite、DPAPI、配置、日志
│   └── resources/              # app.png / app.ico
├── docs/
│   ├── assets/                 # logo.svg / banner.svg
│   └── *.md                    # 架构、协议、用户、开发文档
├── tools/build_icons.py        # 从 SVG 重建 PNG 与 ICO
├── tests/                      # pytest 测试套件
└── .github/workflows/release.yml
```

## 测试

```powershell
python -m pytest -q
```

测试覆盖：配置与 API 预设、主题管理、DPAPI 加解密、SQLite schema、主窗口创建、真实协议字段解析、会话判活、AST 安全审查、Windows 沙箱 AC/WA/RE/TLE/SECURITY、提交 payload 与交卷门禁、判题回灌闭环。

## 图标资产

品牌源图为 `docs/assets/logo.svg`，海报为 `docs/assets/banner.svg`。修改品牌图形后执行：

```powershell
pip install pillow
python tools/build_icons.py
```

会重新生成：

- `app/resources/app.png`（512×512，窗口标题栏）
- `app/resources/app.ico`（16/24/32/48/64/128/256，exe 文件图标）

`main.py:resource_path()` 兼容源码运行与 PyInstaller 打包后的资源定位。

## 本地打包

```powershell
pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --onefile --name "PTA-AI-Resolver" `
  --icon "app/resources/app.ico" --add-data "app/resources/app.png;app/resources" `
  --collect-all PyQt6 --collect-all qfluentwidgets `
  --hidden-import PyQt6.QtWebEngineWidgets --hidden-import PyQt6.QtWebEngineCore main.py
```

产物位于 `dist/PTA-AI-Resolver.exe`。因内置 QtWebEngine，体积较大（约 150MB+）。

## GitHub Actions 自动 Release

`.github/workflows/release.yml` 在推送 `v*` 标签时触发：

1. `windows-latest` + Python 3.11，缓存 pip 依赖
2. 运行 `pytest -q`
3. PyInstaller 打包 exe（带图标与资源）
4. 将 exe + LICENSE + README 打包为 zip
5. 通过 `softprops/action-gh-release` 发布 Release

```powershell
git tag v0.1.0
git push origin v0.1.0
```

> 若推送 workflow 文件被拒，执行 `gh auth refresh --scopes workflow` 补充权限。

## 扩展指南

### 新增云端模型预设

在 `app/infra/config.py:API_PRESETS` 增加条目，并在设置页Combo自动读取；请求统一走 `/v1/chat/completions`。

### 新增题型

1. `app/core/pta/models.py`：在 `ProblemType` 与 `DETAIL_KEYS` 注册；按需加入 `SUPPORTED_TYPES` / `OBJECTIVE_TYPES`。
2. `app/core/solver/prompts.py`：补充答案格式约束与 payload 构造。
3. `tests/`：补充 payload 与解析测试。

### 新增沙箱语言

在 `app/core/sandbox/win_runner.py:SandboxRunner.run` 增加编译与执行分支，并复用同一 Job Object 限制逻辑。

## 编码约定

- UTF-8 源码；Python 类型注解；行宽 110（`ruff` 配置）。
- 仅主线程操作 QWidget；耗时任务放 `QThreadPool` / `QThread`，以 `pyqtSignal` 回传。
- 不把凭据写入源码、日志或 Git；运行时状态一律放在 `%LOCALAPPDATA%`。
