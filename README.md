<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/banner-light.svg">
  <img src="docs/assets/banner-light.svg" alt="PTA AI Resolver — 让每一道题，都有可验证的答案" width="100%">
</picture>

<br/>

[![Release](https://img.shields.io/github/v/release/Snowmelt-Luna/pta-ai-resolver?style=flat-square&color=4F46E5&label=release&logo=github)](https://github.com/Snowmelt-Luna/pta-ai-resolver/releases/latest) [![License](https://img.shields.io/badge/license-GPL--3.0-0EA5E9?style=flat-square)](LICENSE) [![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/) [![PyQt6](https://img.shields.io/badge/PyQt6-6.11-41CD52?style=flat-square&logo=qt&logoColor=white)](https://www.riverbankcomputing.com/software/pyqt/) [![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?style=flat-square&logo=windows&logoColor=white)](https://www.microsoft.com/) [![Tests](https://img.shields.io/badge/tests-98%20passed-0E9F6E?style=flat-square)](tests/) [![Stars](https://img.shields.io/github/stars/Snowmelt-Luna/pta-ai-resolver?style=flat-square&color=FBBF24&logo=github)](https://github.com/Snowmelt-Luna/pta-ai-resolver/stargazers)

**让每一道题，都有可验证的答案。**

面向普通用户的 Windows 桌面端 PTA 辅助工具：官方登录 · 云端大模型 · PTA 在线调试验证 · 失败反馈修复

[亮点](#亮点) · [界面预览](#界面预览) · [功能地图](#功能地图) · [系统架构](#系统架构) · [解题闭环](#解题闭环) · [实测记录](#实测记录) · [快速开始](#快速开始) · [文档](#文档)

</div>

---

## 亮点

不是把题面丢给模型就结束。PTA AI Resolver 把模型当作候选生成器，把正确性交给 **PTA 自己的评测机**，再用一套原生桌面体验把整个过程做得安静、清晰、可控。

<table>
  <tr>
    <td width="50%" valign="top">
      <b>在线调试，与评测机同环境</b><br/>
      生成代码后直接用 PTA 在线调试跑完全部样例——不计分、不写提交记录；失败差异回灌模型定向修复（默认最多 3 轮），通过后再提交。
    </td>
    <td width="50%" valign="top">
      <b>36 种语言，零本地环境</b><br/>
      编译器列表取自题目集实际开放的配置：C / C++ / Go / Java / Python / Rust… 本机无需安装任何编译器或 SDK，也不依赖本地沙箱。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>官方登录，零风控对抗</b><br/>
      内置浏览器打开官方登录页，账号密码 / 验证码 / 微信扫码均由你亲自完成；Cookie 自动采集、DPAPI 加密、双重判活，不碰滑块协议。
    </td>
    <td width="50%" valign="top">
      <b>数据实时同步</b><br/>
      登录即静默同步题目集、真实做题状态、官方提交记录与完成度；工作台、题库页头、统计看板共用同一份聚合数据并即时刷新。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>自绘桌面体验</b><br/>
      无边框窗口 + 设计令牌亮暗主题，内置 HarmonyOS Sans SC；默认窗口 1920×1080，四步新手引导，图标化空态直接给出下一步动作。
    </td>
    <td width="50%" valign="top">
      <b>统一反馈与异常保护</b><br/>
      自绘 MessageBox 与 Toast 取代系统弹窗；全局捕获主线程与工作线程未处理异常，记录日志并弹出可复制的错误详情，应用继续运行。
    </td>
  </tr>
</table>

---

## 界面预览

全部截图均为实机运行抓取（默认窗口 **1920×1080**），支持浅色 / 深色 / 跟随系统即时切换。

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/workbench-light.png" alt="工作台 · 浅色" width="100%"><br/>
      <sub><b>工作台</b> · 四指标、继续学习、题目集完成度、最近提交与运行队列</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/solver-light.png" alt="题库三栏工作台 · 浅色" width="100%"><br/>
      <sub><b>题库</b> · 题目列表 / 题面 / 代码编辑器 + 判题面板</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/solver-dark.png" alt="题库三栏工作台 · 深色" width="100%"><br/>
      <sub><b>深色主题</b> · 同一套设计令牌，一键切换</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/records-stats-light.png" alt="记录 · 统计" width="100%"><br/>
      <sub><b>记录</b> · 判题历史、统计看板与近 7 天提交趋势</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/settings-light.png" alt="设置" width="100%"><br/>
      <sub><b>设置</b> · 模型与连接、解题参数、外观与更新、账号</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/onboarding-light.png" alt="新手引导" width="100%"><br/>
      <sub><b>新手引导</b> · 首次启动四步上手，可在设置中随时重看</sub>
    </td>
  </tr>
</table>

> 更多静态效果图与可交互原型见 [`docs/mockups/ui-preview.html`](docs/mockups/ui-preview.html)（顶部页签切换四页、主题按钮切换亮暗）。

---

## 功能地图

| 页面 | 能做什么 |
|---|---|
| **工作台** | 已通过 / 已尝试 / 待修正 / 今日提交四项指标；继续学习（当前题目集进度 + 下一道未作答题目一键进入）；全部题目集完成度；最近提交；批量运行队列实时进度 |
| **题库** | 三栏工作区：① 题目列表（筛选胶囊：全部 / 未作答 / 未通过 / 已通过 / 有草稿 / 已收藏；搜索防抖；「全选 / 取消全选」（按当前筛选可见题）+ 多选批量解题与批量提交；草稿标记与收藏星标）② 题面（PTA Markdown 子集 + 图片异步预缓存与本地缓存，失败用例说明清晰）③ 语言下拉（该题目集开放的编译器；题目指定语言时自动锁定并提示）+ 代码编辑器（行号 / 高亮 / 草稿自动保存，切题和关窗前强制保存）+ 判题面板（状态、得分、用例表、失败差异、一键「按此反馈修复代码」、编译与运行输出）；底部队列条提供「提交本次成功」；记住每题集上次浏览断点 |
| **记录** | 判题历史（点击查看用例详情与编译输出）、统计（总提交 / 通过提交 / 通过率 / 平均分 + 题目集完成度 + 近 7 天提交柱状图）、运行日志（级别筛选、关键字检索、一键复制）；「导出数据」支持判题历史 CSV（Excel 可直接打开）与按题目集分组的错题本 Markdown（保留本机草稿） |
| **设置** | 模型与连接（DeepSeek / 通义千问 / Kimi / OpenAI 预设与自定义 OpenAI 兼容端点，API Key 加密保存，一键「测试连接」；配置改动后旧测试结果自动失效）；解题（默认语言 / AI 并发 / 最大修复轮次 / 调试超时 / 提交间隔 / 样例通过后自动提交编程题 / 客观题自动写入，后两项默认关闭）；外观、更新与引导（主题即时预览、每 24 小时自动检查更新、手动检查并查看 Release 说明、前往下载、重看新手引导）；账号（登录状态 / 退出登录）；吸底保存条 |

**细节设计**

- **空态不是空白**：未同步题库、筛选无结果、无判题记录等关键空态会显示矢量图标 + 原因说明 + 下一步按钮（如「立即同步题库」「清空筛选」「同步官方记录」）；队列空闲与暂无提交时给出简洁占位说明。
- **确认与反馈**：退出登录、清空代码、取消全部任务、恢复默认设置均有二次确认；退出登录会取消正在运行的批量任务并中断同步；操作结果用顶部居中的圆角 Toast 轻提示。
- **快捷键**：`Ctrl+Shift+P` 打开全局快捷命令面板（跳转页面、同步、切换主题、检查更新等）；题库页内 `Ctrl+K` 聚焦搜索、`Ctrl+Enter` 提交到 PTA、`Ctrl+D` 在线调试、`Ctrl+S` 保存草稿、`Alt+↑/↓` 切换题目；`Esc` 可收起空闲的队列条。题库快捷键仅在题库页生效，并受按钮可用状态约束。
- **自动更新提示**：启动后异步读取 GitHub Releases 最新正式版，每 24 小时最多检查一次、可关闭；有新版本时显示更新说明并可一键打开官方 Release 页面，不会自动下载或安装。
- **异常优雅降级**：任何未捕获异常都会写入滚动日志并弹出「出现了一点问题」对话框，附带可滚动的 traceback 与「复制错误信息」按钮，关闭后应用继续可用。
- **极端内容**：超长题名单行省略并保留悬浮完整标题；大量条目滚动区按需渲染；缺字段/题面已不在缓存中的记录有明确占位说明。

---

## 系统架构

PyQt6 前后端一体、四层解耦。所有网络与 AI 任务在线程池运行，通过 `pyqtSignal` 回到主线程刷新自绘界面。

```mermaid
flowchart TB
    subgraph UI["表现层 · PyQt6 自绘界面"]
        direction LR
        SHELL["无边框主窗口 + 顶部横栏<br/>工作台 · 题库 · 记录 · 设置"]
        KIT["组件层<br/>EmptyState · MessageBox · Toast · Onboarding"]
        THEME["主题与字体<br/>设计令牌 · HarmonyOS Sans"]
    end

    subgraph APP["应用编排层"]
        direction LR
        BUS["EventBus 信号总线"]
        COORD["TaskCoordinator<br/>并发队列 · 取消 · 进度"]
        SYNC["SyncWorker<br/>题集 / 状态 / 提交记录"]
    end

    subgraph CORE["领域层"]
        direction LR
        PTA["PtaClient · SessionKeeper<br/>官方登录 · 题面解析 · 限频重试"]
        RUNNER["PtaRunner<br/>在线调试 · 正式提交 · 判题轮询"]
        SOLVER["SolverLoop · CloudProvider<br/>多轮修复 · 视觉题面"]
    end

    subgraph INFRA["基础设施"]
        direction LR
        DB[("SQLite")]
        DPAPI["DPAPI 加密"]
        ERR["全局异常钩子 · 滚动日志"]
    end

    SHELL --> BUS
    KIT --> SHELL
    THEME --> SHELL
    BUS --> COORD
    COORD --> SOLVER
    COORD --> RUNNER
    SHELL --> SYNC
    SYNC --> PTA
    RUNNER --> PTA
    PTA --> DB
    RUNNER --> DB
    SOLVER --> DPAPI
    PTA --> DPAPI
```

应用内更新检查（`app/core/updates.py`）通过 GitHub Releases API 获取版本号、说明与安装包信息，只打开浏览器下载页，不自动执行更新；记录导出（`app/core/export.py`）直接读取本机 SQLite，不访问网络。

---

## 解题闭环

```mermaid
sequenceDiagram
    autonumber
    actor U as 用户
    participant UI as PTA AI Resolver
    participant AI as 云端模型
    participant PTA as PTA 平台

    U->>UI: 首次启动：新手引导 → 官方登录
    UI->>PTA: 内置浏览器加载官方登录页
    PTA-->>UI: cookieAdded + 持久 Cookie 库
    UI->>PTA: 双重判活（passport + 主域）
    UI->>PTA: 静默同步题目集 / 状态 / 提交记录
    U->>UI: 选择题目 → 点击「解题」
    loop 最多 N 轮修复
        UI->>AI: 题面（含图片）+ 编译器提示词
        AI-->>UI: 候选代码
        UI->>PTA: 在线调试（customTestData，不计分）
        alt 样例全部通过
            PTA-->>UI: AC → 代码写入编辑器
        else 存在失败样例
            PTA-->>UI: 输入 / 期望 / 实际差异
            UI->>AI: 回灌失败差异，定向修复
        end
    end
    U->>UI: 点击「提交到 PTA」
    UI->>PTA: 串行提交（带节流）
    PTA-->>UI: submission_id → 轮询判题详情
    alt Accepted
        UI-->>U: 进度与工作台实时刷新
    else 未通过
        UI-->>U: 失败用例优先展示，可修复后重提
    end
```

> 验证环节使用 PTA 官方在线调试通道（`customTestData` + `custom_test_data_submission=true`），在平台评测机上运行且不计分、不写入提交记录；应用内不提供交卷入口，避免不可逆误操作。

---

## 设计系统

界面完全自绘，颜色、字号、圆角与间距收敛在 `app/ui/theme/tokens.py` 一套三层令牌里，浅色与深色共用同一套语义。

| 令牌 | 浅色 | 深色 |
|---|---|---|
| 页面底色 / 卡片表面 | `#F3F5F9` / `#FFFFFF` | `#0B0E14` / `#121722` |
| 文字：主 / 次 / 弱 | `#0F172A` / `#505C72` / `#8793A8` | `#E9EDF5` / `#9AA6BC` / `#66728A` |
| 强调色 / 柔和底 | `#4F46E5` / `#EEF0FF` | `#818CF8` / `#1E2542` |
| 成功 / 警告 / 危险 / 信息 | `#0E9F6E` · `#C2710C` · `#DC3E42` · `#2563EB` | `#34D399` · `#FBBF24` · `#F87171` · `#60A5FA` |

- **字体**：界面使用内置 **HarmonyOS Sans SC**（Regular / Medium / Bold 三字重，GB2312 + 符号子集，约 5.3 MB，随安装包分发；缺失时自动回退微软雅黑）；代码与日志使用 Cascadia Mono / Consolas。
- **图标**：24×24 网格线性矢量图标，由 `QPainter` 直接绘制，任意 DPI 清晰，颜色跟随主题。
- **窗口**：默认 **1920×1080 物理像素**（高 DPI 屏幕按缩放比换算逻辑尺寸并居中，例如 150% 缩放为 1280×720 逻辑像素）；无系统标题栏，顶部横栏可拖动、双击最大化、边缘八向缩放，Win11 下自动圆角。

---

## 语言支持

编译器列表**不是写死的**：每次切换题目集都会读取该题集 `problemSetConfig.compilers`，下拉框只展示平台实际开放的语言。当前实测覆盖 36 种：

| 类别 | 编译器代码 |
|---|---|
| C 系 | `GCC` `GXX` `CLANG` `CLANGXX` `OBJC` |
| JVM | `JAVAC` `KOTLIN` `SCALA` |
| Python | `PYTHON3` `PYTHON2` `PYPY3` |
| 系统级 | `GO` `RUST` `SWIFT` `DMD` |
| 脚本 | `BASH` `AWK` `PERL` `PHP` `RUBY` `LUA` `LUAJIT` `RLANG` `OCTAVE` |
| 函数式 / 其他 | `GHC` `OCAMLC` `RKT` `CLISP` `FPC` `VALAC` `VBNC` `FORTRAN` `MCS` `NODE` `ASM` `CAT` |

---

## 实测记录

以下数据来自真实账号与真实 PTA 环境的联调运行：

| 验证项 | 结果 |
|---|---|
| 官方数据同步 | 8 个题目集 · 644 道题 · 793 条官方提交记录，进度与完成度实时聚合 |
| 真实解题与提交 | 7-82、7-83、7-88 等题目 1 轮样例 AC 后提交，判题 **Accepted · 10/10** |
| 失败反馈闭环 | 故意提交错误代码 → **WA · 0/10**，判题面板优先展示 5 个失败用例 → 还原代码重提 **Accepted** |
| 自动化回归 | **98 项** pytest 全部通过 + `ruff check` 零告警（协议解析、限频与 429 冷却、在线调试 / 提交、解题循环、同步、配置与 DPAPI、UI 外壳、更新检查、导出、快捷命令、版本管理） |
| 界面验证 | 实机逐页截图核对：亮暗主题、四步引导、空态、Toast、确认框、异常框与三栏布局 |

---

## 快速开始

### 直接下载（推荐）

1. 前往 [Releases](https://github.com/Snowmelt-Luna/pta-ai-resolver/releases/latest) 下载 `PTA-AI-Resolver-v0.5.0.zip`（内置 Qt WebEngine 运行时与字体，one-folder 形态）。
2. 解压后双击 `PTA-AI-Resolver.exe`（仅 Windows 10/11，无需 Python 环境）。
3. 首次启动按四步引导完成：欢迎 → 登录 PTA → 配置模型 → 开始解题。

### 从源码运行

```powershell
git clone https://github.com/Snowmelt-Luna/pta-ai-resolver.git
cd pta-ai-resolver

python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

> 需要 Python 3.11–3.13 与 Windows 10/11。

### 三步上手

1. **登录 PTA** — 内置窗口加载 `https://pintia.cn/auth/login`，完成官方登录后自动关闭并静默同步题库与进度。
2. **配置模型** — 进入「设置 → 模型与连接」，选择预设（DeepSeek / 通义千问 / Kimi / OpenAI）或填写自定义 OpenAI 兼容端点与模型，填入 API Key 后点击「测试连接」并保存。
3. **开始解题** — 在「题库」选择题目与语言 → 点击「解题」自动生成并在 PTA 在线调试 → 通过后「提交到 PTA」；在「记录」查看判题历史与统计。

<details>
<summary><b>打包为 Windows 目录版（one-folder，Qt WebEngine 更稳定）</b></summary>

```powershell
pip install -r requirements.txt
pyinstaller --noconfirm --clean --windowed --onedir --name "PTA-AI-Resolver" `
  --icon "app/resources/app.ico" --add-data "app/resources/app.png;app/resources" `
  --add-data "app/resources/fonts;app/resources/fonts" `
  --collect-all PyQt6 --collect-all qfluentwidgets `
  --hidden-import PyQt6.QtWebEngineWidgets --hidden-import PyQt6.QtWebEngineCore main.py
python tools/verify_bundle.py dist/PTA-AI-Resolver
```

</details>

---

## 安全与隐私

- **凭据不落明文**：Cookie 与 API Key 经 Windows DPAPI（绑定当前用户账户）加密保存于 `%LOCALAPPDATA%\PTA AI Resolver\secrets.bin`，不进入项目目录与 Git。
- **流量隔离**：PTA 请求强制直连（`trust_env=False`），AI 请求跟随系统代理（`trust_env=True`），国内平台与海外端点互不干扰。
- **验证不污染记录**：在线调试使用官方不计分通道，不写入提交记录、不影响平台成绩。
- **交卷不可逆保护**：应用内不提供交卷入口，避免误操作；需要交卷请前往 PTA 官网确认。
- **本地优先**：题目缓存、提交记录、草稿与统计全部保存在本机 SQLite；除 AI 请求外不上传任何数据。
- **可诊断**：全局异常钩子与滚动日志 `app.log` 保留完整现场，错误弹窗支持一键复制。

---

## 项目结构

```text
app/
├── ui/
│   ├── main_window.py        # 无边框外壳 · 顶部横栏 · 引导 / 异常弹窗编排
│   ├── window_geometry.py    # 默认 1920×1080（按屏幕 DPR 换算）居中
│   ├── interface/            # workbench · solver · records · settings
│   ├── widgets/              # components · glyphs · message_box · toast · onboarding
│   │                         # code_editor · statement_view · judge_panel · login_dialog
│   └── theme/                # tokens · fonts · theme_manager · native
├── core/
│   ├── pta/                  # client · rate_limit · runner · sync · session · login · custom_samples · compilers · models
│   ├── solver/               # provider · prompts · loop
│   ├── updates.py            # GitHub Releases 更新检查
│   ├── export.py             # 判题历史 CSV / 错题本 Markdown 导出
│   └── coordinator.py · task_queue.py · tasks.py · sync_worker.py · events.py
├── infra/                    # config · db · secure_store · logger · errors
└── resources/                # app.ico · app.png · fonts/HarmonyOS_Sans_SC_*
tests/                        # 98 项 pytest（协议 / 限频 / 解题 / 同步 / UI / 更新 / 导出 / 版本回归）
tools/                        # build_icons · verify_bundle
docs/                         # 架构 · 协议 · 使用指南 · 开发指南 · 效果图 · 截图
```

---

## 测试与交付

- **单元测试**：`python -m pytest -q` 运行 98 项测试；`python -m ruff check app tests tools` 零告警；`tests/conftest.py` 通过 `PTA_RESOLVER_DATA_DIR` 与重定向将数据目录、数据库和日志全部隔离到临时目录，测试不接触真实账号数据。
- **实机验证**：真实窗口逐页截图，覆盖亮暗主题、新手引导、空态、Toast、确认框、异常框与标题栏按钮单击 / 最大化 / 最小化 / 关闭。
- **持续集成**：push 到主分支或 PR 自动运行 `pytest` 与 `ruff check`。
- **持续交付**：推送 `v*` 标签触发 GitHub Actions：校验 tag 与 `app/__init__.py` 的 `__version__` 一致 → 安装依赖 → 运行测试 → PyInstaller one-folder 构建（含字体与 Qt WebEngine 资源）→ `tools/verify_bundle.py` 资源完整性校验 → 打包 zip → 发布 GitHub Release。
- **版本单一来源**：`app/__init__.py` 的 `__version__` 同时驱动顶栏品牌、新手引导卡片与 `pyproject.toml` 动态版本，发版只需改一处。

---

## 文档

| 文档 | 内容 |
|---|---|
| [架构设计](docs/ARCHITECTURE.md) | 分层架构、线程模型、数据流、设计系统与异常处理 |
| [PTA 协议手册](docs/PTA_PROTOCOL.md) | 实测接口、题型 payload、在线调试与提交语义、风控要点 |
| [用户使用手册](docs/USER_GUIDE.md) | 安装、登录、配置、解题、提交、引导与常见问题 |
| [开发与发布指南](docs/DEVELOPMENT.md) | 目录结构、测试、UI 约定、打包、CI/CD 与扩展方式 |
| [可交互原型](docs/mockups/ui-preview.html) | 纯静态高保真原型（四页切换 + 亮暗主题） |

---

## 路线图

- [x] 官方登录、题目同步、PTA 在线调试与判题闭环
- [x] 三栏题库、批量并发队列、收藏筛选、统计看板
- [x] 自绘设计系统、亮暗主题、HarmonyOS Sans、新手引导、统一反馈与异常保护
- [x] GitHub Actions 自动测试、构建与 Release（含版本一致性校验）
- [x] 应用内更新检查与版本提示
- [x] 判题历史 CSV 与错题本 Markdown 导出
- [ ] 更多题型支持（SQL 编程、主观题）
- [ ] 错题复习计划

---

## 致谢与许可

本项目采用 [GPL-3.0](LICENSE) 开源，与 PyQt6 等依赖的授权保持一致。仅供学习与个人自用，请遵守所在平台的使用规范。

- 界面字体：[HarmonyOS Sans SC](app/resources/fonts/LICENSE-HarmonyOS-Sans.txt)（Huawei Device Co., Ltd.，许可允许免费商用，随项目附带许可原文）
- 桌面框架：[PyQt6](https://www.riverbankcomputing.com/software/pyqt/) · [PyQt6-Fluent-Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets) · QtWebEngine
- 网络与数据：[httpx](https://www.python-httpx.org/) · [pydantic](https://docs.pydantic.dev/)

<div align="center">
  <br/>
  <b>如果这个项目对你有帮助，欢迎点一个 Star 支持持续更新。</b><br/>
  <sub>PTA AI Resolver · v0.5.0 · Built with PyQt6 &amp; HarmonyOS Sans SC</sub>
</div>
