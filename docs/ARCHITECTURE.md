# 架构说明

## 1. 设计原则

1. **数据来自平台**：做题状态取 `exam-problem-status`、语言取题集 `compilers`、提交与判题走官方接口；本地 SQLite 只做秒开缓存。
2. **错误在官方评测机暴露**：模型只负责生成候选代码，正确性由 **PTA 在线调试**（不计分、不写历史、与评测机同环境）和真实判题两层物理判定；本机无需安装任何编译器。
3. **UI 与网络彻底分离**：所有网络、AI、同步任务在线程池执行，结果通过 `pyqtSignal` 回 UI 线程；主线程零阻塞。
4. **自绘界面**：窗口壳与全部页面控件自绘，颜色全部来自设计令牌，亮 / 暗两套调色板完整定义。

## 2. 分层

```
┌────────────────────────────────────────────────────────────────┐
│ 表现层 app/ui                                                   │
│  main_window.py   无边框 QMainWindow + 顶部横栏 + 引导/异常弹窗  │
│  window_geometry  默认 1920×1080 物理像素（按 DPR 换算并居中）   │
│  interface/       workbench · solver · records · settings       │
│  widgets/         components · glyphs · message_box · toast ·   │
│                   onboarding · code_editor · statement_view ·   │
│                   judge_panel · login_dialog · flow_layout ·    │
│                   command_palette · update_dialog              │
│  theme/           tokens（设计令牌）· fonts（HarmonyOS Sans）·   │
│                   theme_manager · native                        │
├────────────────────────────────────────────────────────────────┤
│ 编排层 app/core                                                 │
│  coordinator.py   TaskCoordinator + QThreadPool（AI 并发）       │
│  task_queue.py    批量任务状态（单题取消 / 进度计数）            │
│  tasks.py         run_async：QRunnable → 信号回 UI 线程          │
│  sync_worker.py   SyncWorker(QThread)：题集/状态/提交历史同步    │
│  events.py        EventBus（status/progress/session/logout）     │
├────────────────────────────────────────────────────────────────┤
│ 领域层 app/core                                                 │
│  pta/client.py    PtaClient（进程级限频 + 全局 429 冷却）· ProblemStore
│  pta/rate_limit.py 全局节流与 429 冷却窗口（Retry-After + 抖动退避）
│  pta/custom_samples.py 用户自定义样例与草稿清理
│  pta/runner.py    PtaRunner：在线调试 / 正式提交 / 判题轮询      │
│  pta/sync.py      同步与进度聚合（SetProgress / filter_problems）│
│  updates.py       GitHub Releases 更新检查（不自动安装）         │
│  export.py        判题历史 CSV 与错题本 Markdown 导出            │
│  pta/session.py   SessionKeeper：Cookie + 双重判活              │
│  pta/login.py     LoginFlow：内置浏览器登录状态机                │
│  pta/compilers.py 36 个编译器表（展示名、扩展名、是否编译型）     │
│  pta/models.py    Problem / ProblemSet / JudgeResult / ...       │
│  pta/image_*.py   题面图片地址解析、磁盘缓存、视觉 data URL       │
│  solver/provider.py  OpenAI 兼容 Provider（含多模态 image_url）  │
│  solver/prompts.py   按语言/题型的 Prompt 与反馈格式化           │
│  solver/loop.py      SolverLoop：生成 → 在线调试 → 反馈修复循环   │
├────────────────────────────────────────────────────────────────┤
│ 基础设施 app/infra                                              │
│  db.py (SQLite 表 + 自动迁移) · secure_store.py (DPAPI)          │
│  config.py (pydantic Settings) · logger.py (滚动日志 + 总线)     │
│  errors.py (全局异常钩子 + 去重 + UI 线程桥)                     │
└────────────────────────────────────────────────────────────────┘
```

## 3. 关键模块

| 模块 | 职责 |
|---|---|
| `app/ui/main_window.py` | 无边框窗口（`FramelessWindowHint` + `startSystemMove/Resize` + 8 个拖拽柄）、DWM 圆角与深色边框、顶部横栏、页面装配、启动判活与同步编排、账号菜单、主题切换 |
| `app/ui/interface/solver.py` | 三栏工作台：题目列表（多选/收藏/筛选）、题面、代码 + 判题；解题/在线调试/提交的动作编排；草稿自动保存；批量队列条 |
| `app/ui/widgets/judge_panel.py` | 判题视图模型（`JudgeView`）与三种后端结果到视图的转换（`view_from_judge` / `view_from_solve` / `view_from_debug`）；失败用例优先展示 |
| `app/ui/widgets/statement_view.py` | PTA Markdown 子集渲染（围栏代码、图片、标题、行内代码、粗体），占位符分段避免二次转义 |
| `app/ui/widgets/code_editor.py` | 行号侧栏、当前行高亮、多语言关键字高亮（含块注释状态）、主题化占位文字 |
| `app/ui/widgets/glyphs.py` | 24×24 线性矢量图标（`paint_glyph`）+ `GlyphIcon` / `IconBadge`，空态、弹窗、提示、引导共用 |
| `app/ui/widgets/message_box.py` | 统一 `MessageBox`：info / success / warning / error / confirm，语义徽标、可复制错误详情、破坏性操作红色按钮 |
| `app/ui/widgets/toast.py` | `ToastHost` 窗口级浮层 + `toast()`：顶部居中堆叠、悬停暂停、自动淡出，替代 `InfoBar` |
| `app/ui/widgets/onboarding.py` | 四步新手引导覆盖层（品牌渐变侧栏 + 步骤页 + 圆点指示），`settings.onboarding_done` 持久化 |
| `app/ui/theme/fonts.py` | 加载 `app/resources/fonts` 下三字重 HarmonyOS Sans SC，失败时回退系统字体；`app_font()` 全局默认字体 |
| `app/ui/window_geometry.py` | `logical_default_size()` / `default_window_size()` / `centered_position()`：默认窗口 1920×1080 物理像素，按屏幕 DPR 换算为逻辑尺寸，再夹取到可用区并居中 |
| `app/ui/widgets/command_palette.py` | `Ctrl+Shift+P` 全局快捷命令：页面跳转、同步、主题切换、检查更新、重看引导与刷新当前页；支持关键词过滤与键盘选择 |
| `app/ui/widgets/update_dialog.py` | 展示新版本号、Release 说明与安装包信息；提供「前往下载 / 稍后提醒 / 跳过此版本」 |
| `app/infra/errors.py` | `install_exception_hooks()` 接管 `sys.excepthook` 与 `threading.excepthook`，Qt 信号回 UI 线程；`report_exception()` 供后台回调使用 |
| `app/core/pta/runner.py` | `debug()`（`customTestData` + `custom_test_data_submission=true`）、`submit()`、`submit_objective()`、判题轮询与落库 |
| `app/core/pta/sync.py` | `sync_problem_sets / sync_problems / refresh_statuses / sync_submissions / sync_one_set / sync_all`；`SyncReport.failed_sets`；`load_progress / load_all_progress / overall_progress / filter_problems` |
| `app/core/solver/loop.py` | `solve(exam_id, problem, compiler)`、`repair()`、`verify_code()`；每轮生成后 `debug_samples` 全部样例，失败用 `format_debug_feedback` 回灌 |
| `app/core/coordinator.py` | 单个任务：建独立 `SessionKeeper + PtaClient + PtaRunner + SolverLoop`；复制带域/path 的完整 Cookie 记录；队列状态与 UI 信号 |
| `app/core/updates.py` | 调用 GitHub `releases/latest`，校验 HTTPS 链接、semver 比较、提取 Windows zip 资产；异常统一为 `UpdateCheckError` |
| `app/core/export.py` | 直接读取 SQLite，生成 Excel 友好的判题历史 CSV 与按题目集分组的错题本 Markdown（含本机草稿） |

## 4. 线程与信号

- `run_async(fn, on_done, on_error)`：一次性后台任务（判活、提交、调试、测试连接）；结果经 queued signal 回到 UI 线程。
- `SyncWorker(QThread)`：三类模式 `auto`（未缓存题集才拉题面）/ `full`（重拉全部题面）/ `sets`（只刷题集列表）。
- `TaskCoordinator`：`QThreadPool` 并发数 = `solver.ai_concurrency`；每个 `_SolveRunnable` 自带会话；`TaskQueue` 驱动队列条与工作台队列卡片。
- 更新检查与导出：完成引导后延迟 2.5 秒触发更新检查，24 小时内不重复请求；自动检查失败静默写日志，手动检查给出提示。导出在 UI 线程读取本地 SQLite 并原子写入目标文件。
- 批量任务：`_SolveRunnable` 复制带 domain/path 的完整 Cookie 记录到独立 `SessionKeeper`；提交/调试/交卷共享进程级 `SubmissionGate`，按用户设置的间隔节流。异常与清理路径保证每条启动的 runnable 恰好发出一次 `done`。
- 全局总线 `EventBus`：`status_changed`（顶栏状态胶囊）、`progress_changed`（进度实时刷新）、`problem_sets_loaded`、`session_changed`、`log_emitted`。

## 5. 进度实时同步

```
提交 / 同步 / 刷新状态
        │
        ▼
SQLite problems.problem_status  ──▶  load_all_progress()  ──▶  工作台指标 / 题目集列表
（来源：exam-problem-status）            │                    ──▶  题库页头与题目行
                                      bus.progress_changed    ──▶  记录页统计
```

进度不再由本地提交表推算：`sync_problems` 用整卷一次请求的 `exam-problem-status` 写入 `problems.problem_status`，`load_progress` 按状态计数。

## 6. 数据存储（SQLite）

| 表 | 说明 |
|---|---|
| `problem_sets` | 题集元信息：exam_id、status、permission、compilers、enable_custom_test、total_problems |
| `problems` | 题目与状态：label、title、content、score、compiler、problem_status、samples、time/memory limit、starred |
| `submissions` | 我的提交（官方历史 + 本地提交），`detail_json` 保存判题用例 |
| `debug_runs` | 在线调试记录 |
| `drafts` | 每题草稿代码与编译器（自动保存） |
| `custom_samples` | 用户自定义样例（输入 / 期望输出），纳入解题在线调试验证 |
| `kv` | 迁移版本、上次浏览题目集与题目断点 |

`connect()` 轻量连接（`busy_timeout=15000` + `synchronous=NORMAL`），建表与迁移只在首次初始化时执行一次；版本号升级会自动重建结构变化的旧表。测试通过 `PTA_RESOLVER_DATA_DIR` 将数据目录、数据库与日志全部隔离到临时目录。

## 7. 界面架构

- **设计令牌**（`theme/tokens.py`）：`Palette`（底色、表面、边线、文字三级、强调色三态、语义四色、代码色、选中色）亮暗两套；`SyntaxPalette`；`tone(kind)` 语义色对；`scrollbar_qss()`。
- **组件**（`widgets/components.py`）：`Card` `PageScroll` `PageHeader` `StatusPill` `MetricTile` `ProgressBar` `FlatButton` `FilterChip` `EmptyState` `SegmentedControl` `MonoBlock` `ElideLabel` `ClickableRow` `Divider`；所有组件实现 `apply_theme()`，主题切换 `ThemeManager.apply(mode)` → `theme_signals.changed` → 各页面重刷。
- **自绘原则**：窗口无系统标题栏；滚动区显式绘制调色板背景（不使用系统默认色）；动态列表重建前先 `hide() + setParent(None) + deleteLater()`。
- **字体**：应用启动后 `load_ui_fonts()` 用 `QFontDatabase.addApplicationFont` 注册三个字重（Regular 400 / Medium 500 / Bold 700），`app.setFont(app_font(10))` 设为全局默认；所有样式表字体族取 `tokens.FONT_STACK`（`'HarmonyOS Sans SC', 'Microsoft YaHei UI', 'Segoe UI', sans-serif`）。
- **空态**：`EmptyState(title, hint, action_text, parent, icon=, tone=, compact=, action=)` 统一图标 + 标题 + 说明 + 动作按钮，支持 `set_message()/set_action()` 复用；工作台（未同步/无提交/队列空闲）、题库（无题目集/无匹配/未缓存题面）、记录（无历史/无统计/无日志）与判题面板全部使用。
- **弹窗与提示**：`MessageBox.info/success/warning/error/confirm` 为唯一模态对话框；`toast()` 挂载在窗口级 `ToastHost` 上，自动随窗口尺寸调整。
- **新手引导**：`MainWindow._startup()` 检查 `settings.onboarding_done`，首次启动先展示 `OnboardingDialog`（覆盖主窗口的半透明遮罩 + 居中卡片），结束后再走登录/同步流程；设置页与账号菜单可随时重新打开。
- **默认尺寸**：`MainWindow._apply_default_geometry()` 以 1920×1080 **物理像素**为默认窗口尺寸：100% 缩放即 1920×1080 逻辑像素，150% 缩放为 1280×720 逻辑像素（渲染结果正好 1920×1080 像素），并居中、按可用区夹取；最小尺寸随逻辑默认尺寸自动下调，避免高 DPI 下被最小尺寸顶大。
- **顶栏交互**：`WindowButton` / `AccountButton` / `ThemeToggle` / `SyncPill` 在 `mousePressEvent` 中显式 `accept()`，避免按压事件冒泡到 `TopBar.mousePressEvent` 触发 `startSystemMove()` 吞掉 release（曾导致标题栏按钮必须双击才生效、双击反而最大化）；同时拦截双击后的第二次 release，保证双击不会重复触发动作。品牌区与空白处仍冒泡到 `TopBar`，可拖动窗口、双击最大化。
- **异常处理**：`main.py` 创建主窗口后安装全局异常钩子；未捕获异常经 `_ErrorBridge`（跨线程队列连接）进入 `MainWindow._on_unhandled_error`，去重后弹出 `MessageBox.error`（含可滚动 traceback 与「复制错误信息」），主窗口继续运行；启动阶段失败走 `show_fatal_error()` 并写入 `app.log`。

## 8. 已知取舍

| 取舍 | 说明 |
|---|---|
| 在线调试代替本地沙箱 | 本地无需编译器（C/Go/Java 等 36 种语言全部可跑），结果与评测机一致；代价是每次验证多一次网络往返 |
| `permission` 不作提交门禁 | 实测普通课程题集 `permission=47` 仍可正常提交，只有 `status == "END"` / `exam_ended` 视为只读 |
| 平台历史记录无失败明细 | 官方提交历史只回状态与得分；带用例明细的只有本工具提交与在线调试结果 |
| 不提供交卷入口 | `end_exam` 能力保留在后端，UI 不暴露，避免不可逆误操作 |
| 外部写入默认关闭 | 客观题自动写入与样例通过后自动提交编程题均为设置项且默认关闭；批量提交需用户显式点击 |
| 题面图片异步预缓存 | UI 线程只查本地缓存，缺图在后台下载后按渲染序号刷新，避免网络阻塞界面 |
| 更新检查只读不安装 | 仅访问公开 GitHub Releases API，发现新版后打开浏览器下载页；自动检查可关闭/跳过版本，不引入签名校验与自动更新机制 |
| 导出不依赖服务端 | 判题历史与错题本取自本机缓存；CSV 为 UTF-8 BOM，Markdown 代码块仅包含本机草稿，可能不是平台最新提交 |
| 发布形态 one-folder | `--onedir` + `QTWEBENGINE*` 运行时路径引导 + `tools/verify_bundle.py` 资源自检，规避单文件临时解压目录的 WebEngine 子进程资源缺失 |
