# 架构设计

## 设计目标

1. **轻量**：面向普通用户，双击即用，无浏览器驱动、无本地大模型、无后台服务。
2. **可验证**：模型只负责生成候选，正确性由 AST 审查 + Windows 沙箱 + PTA 判题三层物理判定。
3. **可控**：交卷门禁、串行节流、手工编辑、失败回灌，每一步都可观察可干预。
4. **安全**：凭据 DPAPI 加密，国内/海外流量隔离，敏感数据不进入项目目录与 Git。

## 四层架构

```mermaid
flowchart TB
    subgraph UI["表现层 · 仅主线程"]
        FW["FluentWindow"]
        LI["LoginDialog · QWebEngineView"]
        IF["Overview / Exams / Solver / History / Settings"]
        TM["ThemeManager · qconfig"]
    end
    subgraph APP["编排层"]
        EB["EventBus · pyqtSignal"]
        TC["TaskCoordinator · QThreadPool"]
        FL["FeedbackLoop"]
    end
    subgraph CORE["领域层"]
        SK["SessionKeeper + LoginFlow"]
        PC["PtaClient + cookie_import"]
        CP["CloudProvider + Prompts + SolverLoop"]
        SB["AST Guard + SandboxRunner"]
        SM["Submitter"]
    end
    subgraph INFRA["基础设施层"]
        DB[("SQLite · resolver.db")]
        DS["SecretStore · DPAPI"]
        CFG["Settings · pydantic"]
        LOG["Logger · RotatingFileHandler"]
    end

    FW --> IF --> EB
    FW --> LI --> SK
    EB --> TC --> CP
    TC --> SB
    TC --> SM
    FL --> SM
    FL --> CP
    SK --> DS
    PC --> DB
    SM --> DB
    CP --> CFG
    LOG --> DB
```

## 模块职责

| 模块 | 职责 |
|---|---|
| `app/ui/main_window.py` | FluentWindow 外壳、五个导航页装配、启动判活与资源清理 |
| `app/ui/widgets/login_dialog.py` | 独立登录弹窗，承载 `QWebEngineView` 与取消操作 |
| `app/ui/interface/exams_interface.py` | 题目集异步刷新、题面预览、SQLite 缓存 |
| `app/ui/interface/solver_interface.py` | 解题台：单题/批量解题、可编辑代码、提交、判题回灌、交卷 |
| `app/core/events.py` | 全局信号总线，解耦 UI 与后台任务 |
| `app/core/coordinator.py` | `QThreadPool` 并发解题调度，上限取 `solver.ai_concurrency` |
| `app/core/feedback_loop.py` | 判题失败回灌修复 + 手工代码本地校验提交 |
| `app/core/pta/login.py` | 登录状态机：官方页 → Cookie 采集 → 双重判活 → 持久化 → 自动关闭 |
| `app/core/pta/session.py` | 按 `(name, domain, path)` 管理 Cookie，DPAPI 读写与双重判活 |
| `app/core/pta/cookie_import.py` | 从 QtWebEngine 持久 Cookie SQLite 兜底读取 HttpOnly Cookie |
| `app/core/pta/client.py` | 拉题接口、选项补齐、样例提取与清洗、SQLite 缓存 |
| `app/core/pta/submitter.py` | 客观题整卷 upsert、编程题逐题提交、判题轮询与落库、交卷门禁 |
| `app/core/solver/provider.py` | OpenAI 兼容 Chat Completions 客户端与 JSON 提取 |
| `app/core/solver/prompts.py` | 客观题 / 编程题分流 Prompt 与失败反馈格式化 |
| `app/core/solver/loop.py` | 生成 → AST 审查 → 样例验证 → 多轮修复闭环 |
| `app/core/sandbox/ast_guard.py` | AST 静态安全审查 |
| `app/core/sandbox/win_runner.py` | Win32 Job Object 内存/超时受限子进程执行器 |
| `app/infra/db.py` | SQLite schema 与连接上下文 |
| `app/infra/secure_store.py` | Windows DPAPI 加密存储 |
| `app/infra/config.py` | pydantic 配置模型与官方核实的 API 预设 |

## 线程模型

| 对象 | 所在线程 | 约束 |
|---|---|---|
| `QWidget` / `QWebEngineView` | 主线程 | 严禁工作线程直接操作 |
| `QWebEngineCookieStore.cookieAdded` | Chromium IO 线程 | 槽函数仅做轻量字典写入，不做耗时或 UI 操作 |
| `CloudProvider` / `SandboxRunner` | `QThreadPool` 工作线程 | 每个任务独立实例，`pyqtSignal` 回传结果 |
| 拉题 / 提交 / 判题轮询 | 专用 `QThread` worker | 结果通过 `_FetchSignals` / `_SubmitSignals` 回主线程 |

QtWebEngine 必须在创建 `QApplication` 之前设置 `AA_ShareOpenGLContexts`，否则 `QtWebEngineWidgets` 导入失败；`main.py` 与 `tests/conftest.py` 均已处理。

## 关键设计决策

| 决策 | 理由 |
|---|---|
| PyQt6 锁 `6.11.x` | `PyQt6-Fluent-Widgets 1.11.3` 依赖 `PyQt6-Qt6<6.12.0` |
| 自定义持久 `QWebEngineProfile("pta-login")` | `defaultProfile()` 是 off-the-record，Cookie 不持久 |
| Cookie 按域保存 + WebEngine 库兜底 | `cookieAdded` 增量可能漏掉 HttpOnly 的 `PTASession` |
| 双重判活（passport + 主域） | 主域业务接口需要完整 Cookie，仅 passport 判活会误判 |
| PTA 直连 / AI 跟随系统代理 | `trust_env=False` 避免国内流量被代理带偏；海外模型可走系统代理 |
| Win32 Job Object 沙箱 | Windows 无 Unix `resource` 模块，Job Object 可硬限内存并终止进程树 |
| 样例注释清洗 | PTA 老题样例混入 `(repeat=2)` 等说明，需剔除后才能正确解析 |
| 提交串行 + AI 并发 2~3 | 提速解题，同时降低 PTA 网关风控概率 |

## 存储设计

`%LOCALAPPDATA%/PTA AI Resolver/`：

| 文件 | 内容 | 敏感级别 |
|---|---|---|
| `resolver.db` | `problem_sets` / `problems` / `answers` / `submissions` / `event_logs` | 低 |
| `secrets.bin` | DPAPI 加密的 `pta_cookie_records` 与 `api_key` | 高 |
| `config.json` | 主题、API 预设、并发与限频、自动化模式 | 低 |
| `app.log` | 滚动日志（最多 3 × 2MB） | 低 |
| `web_profile/` | QtWebEngine 持久 Profile（含 Cookies SQLite） | 高 |

均在 `%LOCALAPPDATA%`，不在项目目录内；`.gitignore` 已排除运行时产物。

## 扩展点

- **新增云端 Provider**：在 `infra/config.py:API_PRESETS` 增加预设，请求统一走 `/v1/chat/completions`。
- **新增题型**：在 `core/pta/models.py:ProblemType` 与 `DETAIL_KEYS` 注册，并在 `SUPPORTED_TYPES` 与 `prompts.py` 补充求解策略。
- **新增沙箱语言**：在 `core/sandbox/win_runner.py:SandboxRunner.run` 增加编译与执行分支。
