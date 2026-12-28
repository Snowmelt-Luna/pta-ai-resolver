# 开发指南

## 1. 环境

- Windows 10/11，Python 3.11+
- `pip install -r requirements.txt`（PyQt6 6.11.x、PyQt6-WebEngine、PyQt6-Fluent-Widgets、httpx、pydantic、pywin32）
- 运行：`python main.py`；测试：`python -m pytest -q`

海外模型端点需要系统代理（`CloudProvider` 用 `trust_env=True`）；PTA 请求 `trust_env=False` 强制直连，两者互不干扰。

## 2. 目录结构

```
app/
├── ui/
│   ├── main_window.py      # 无边框外壳 + 顶部横栏 + 页面装配 + 登录/同步/引导/异常弹窗编排
│   ├── window_geometry.py  # 默认 1920×1080 物理像素（按 DPR 换算逻辑尺寸并居中）
│   ├── interface/          # workbench.py · solver.py · records.py · settings.py
│   ├── widgets/            # components · code_editor · statement_view · judge_panel · login_dialog · flow_layout
│   │                       # glyphs（矢量图标）· toast · message_box · onboarding
│   │                       # command_palette（Ctrl+Shift+P）· update_dialog
│   └── theme/              # tokens（设计令牌）· fonts（HarmonyOS Sans 加载）· theme_manager · native（DWM）
├── core/
│   ├── pta/                # client · models · compilers · runner · sync · session · login · cookie_import · image_refs/cache
│   ├── solver/             # provider · prompts · loop
│   ├── updates.py          # GitHub Releases 更新检查（httpx，可注入 MockTransport）
│   ├── export.py           # 判题历史 CSV / 错题本 Markdown 导出
│   ├── coordinator.py      # TaskCoordinator（QThreadPool）
│   ├── task_queue.py       # 批量队列状态
│   ├── tasks.py            # run_async
│   ├── sync_worker.py      # SyncWorker(QThread)
│   └── events.py           # EventBus
├── resources/fonts/        # HarmonyOS_Sans_SC_{Regular,Medium,Bold}.ttf（子集）+ 许可说明
└── infra/                  # config · db · secure_store · logger · errors（全局异常钩子）
tests/                      # conftest · test_core · test_protocol · test_runner_sync · test_solver_loop · test_m5_vision · test_ui_polish · test_v040 · test_v050
docs/                       # 文档 + mockups/ 效果图（ui-preview.html 与 png）
tools/                      # build_icons.py
```

## 3. 测试

```powershell
python -m pytest -q            # 98 项，覆盖协议解析、限频与 429 冷却、在线调试/提交、解题循环、同步、配置、DPAPI、UI 外壳、更新检查、导出与 v0.4/v0.5 回归
python -m ruff check app tests tools
```

- `tests/conftest.py` 在导入任何 app 模块前设置 `PTA_RESOLVER_DATA_DIR`，并通过 autouse fixture 把 `data_dir / db_path / app.log` 重定向到临时目录，**单测不会读写真实数据库、配置与日志**。
- `tests/test_runner_sync.py` / `test_protocol.py` 用 `httpx.MockTransport` 构造官方响应，不依赖网络。
- 不要写死真实题目集/账号；需要手工联调时写临时脚本放 `%TEMP%`，验证完删除。
- `tests/test_ui_polish.py` 以 `QT_QPA_PLATFORM=offscreen` 覆盖：默认 1920×1080 物理像素换算（100% / 125% / 150% / 200% DPI）、字体加载、`EmptyState`、`MessageBox`、Toast 自动清理、新手引导翻页、异常钩子转发、顶栏标题栏按钮单击生效与拖拽事件隔离。
- `tests/test_v050.py` 覆盖：更新版本解析与 MockTransport、更新弹窗、设置更新偏好与原子写入、快捷命令过滤、CSV/错题本导出、Cookie 域隔离、提交节流门、提交后轮询失败、同步失败保留旧缓存、草稿切题落盘、语言锁定、跨筛选全选与连接测试失效。

## 4. UI 开发约定（踩过的坑）

1. **主题**：颜色只从 `app.ui.theme.tokens.palette()` 取；自定义控件实现 `apply_theme()`；页面构造完成、主题切换后由 `ThemeManager.apply()` → `theme_signals.changed` 触发重刷。
2. **列表重建**：先 `widget.hide(); widget.setParent(None); widget.deleteLater()`（`components.clear_layout`），并显式 `show()` 新控件；只 `takeAt` 会残留旧控件造成重叠。
3. **滚动区背景**：`PageScroll(surface=True/False)` 显式给 viewport 设置调色板颜色，避免 AUTO 主题下出现系统浅底叠深色卡片。
4. **ElideLabel**：水平 `QSizePolicy` 用 `Preferred` 而不是 `Ignored`——`Ignored + setFixedWidth` 在 `QHBoxLayout` 里会出现后续控件与固定宽度标签重叠的错位。
5. **后续添加在隐藏页里的动态行**：页面重新显示后再渲染（例如记录页统计在 `show_page("stats")` 时延迟 `reload`），否则行内布局按不可见时的宽度计算。
6. **QPalette 在 QtGui**，不在 QtWidgets；`QRunnable` 子类必须实现 `run()`。
7. **无边框窗口**：`FramelessWindowHint`；`windowHandle().startSystemMove/startSystemResize` 负责拖动与缩放；8 个 5px 拖拽柄由 `MainWindow._layout_grips()` 在 `resizeEvent` 里定位，最大化时隐藏；`theme/native.py` 负责 Win11 圆角与深色边框（老系统自动忽略）。
8. **代码编辑器**：占位文字由 `paintEvent` 自绘（跟随主题 `text_tertiary`）；当前行高亮用不透明 `palette.current_line`。
9. **判题视图模型**：后端结果先转 `JudgeView`（`view_from_judge / view_from_solve / view_from_debug`），面板只负责渲染；失败用例优先于通过用例显示。
10. **字体的唯一入口**：`theme/fonts.py:load_ui_fonts()` 在 `QApplication` 创建后调用一次；`tokens.font_stack()` 动态反映内置字体是否加载成功，并由 `main.py:refresh_font_stack()` 刷新；打包时必须带上 `app/resources/fonts`。
11. **换行 QLabel 的坑**：`wordWrap=True` 的标签如果同时设置 `addWidget(..., alignment)` 或 `setMaximumWidth`，布局会按单行 `sizeHint` 给高度，换行文字被压成细条。`EmptyState` 的说明文字因此按“普通全宽布局项 + 标签自身 `AlignCenter`”放置；新组件请沿用。
12. **弹窗与提示**：原生 `QMessageBox` / qfluentwidgets `InfoBar` 已全面替换为 `widgets/message_box.py:MessageBox` 与 `widgets/toast.py:toast`；确认类操作统一 `MessageBox.confirm(...)`，破坏性操作传 `danger=True`。
13. **图标**：`widgets/glyphs.py:paint_glyph` 在 24×24 坐标系绘制线性图标，`GlyphIcon` / `IconBadge` 直接跟随主题色；新增图标只需加一个分支。内置字体不含 `✓` `✗`，界面文本使用 `√` `×` `●` `○` 等已覆盖字形。
14. **全局异常**：`main.py` 在窗口创建后 `install_exception_hooks(window._on_unhandled_error)`；`sys.excepthook` 与 `threading.excepthook` 都经 Qt 信号回到 UI 线程，去重后弹出 `MessageBox.error`；后台回调异常走 `errors.report_exception(exc, context)`。
15. **顶栏自绘控件的点击**：放在 `TopBar` 里的自定义 `QWidget`（标题栏按钮、账号、主题切换、同步胶囊）必须在 `mousePressEvent` 里 `event.accept()`——默认 `QWidget` 忽略按压会冒泡到 `TopBar.mousePressEvent`，触发 `startSystemMove()` 原生拖动循环并吞掉 `mouseReleaseEvent`，表现为「单击无效、双击反而最大化」。同时在 `mouseDoubleClickEvent` 中置位 `_suppress_release` 吞掉双击后的第二次 release，避免动作触发两次。
16. **快捷键作用域**：题库的 `Ctrl+K / Ctrl+Enter / Ctrl+D / Ctrl+S / Alt+↑↓` 使用 `WidgetWithChildrenShortcut`，且提交/调试入口再次校验可见性、登录态、题目集可提交与忙碌状态；`Ctrl+Shift+P` 是主窗口级 `ApplicationShortcut`。不要把题库快捷键改回 `WindowShortcut`，否则会在设置/记录页误触发。
17. **草稿与编译器**：编辑器 `textChanged` 立即更新本题内存缓冲，定时器只负责 600ms 防抖落库；切题/切题集/窗口关闭/批量提交前必须 flush 当前编辑。题目级 `compiler` 是权威来源，选中时锁定语言下拉并在解题/调试/提交统一通过 `_resolved_compiler()` 解析。
18. **更新与导出**：更新检查只读公开 GitHub Releases，发现新版本由用户打开浏览器下载，不实现自动静默安装；测试用 `httpx.MockTransport` 注入。导出函数统一以 `.tmp + os.replace` 原子写入，CSV 使用 `utf-8-sig` 只写一个 BOM。

## 5. 效果图

`docs/mockups/ui-preview.html` 是纯静态可交互原型（顶部页签切换四页、右上角按钮切亮暗；可用 `#page=solver&tab=stats&theme=dark` 直接打开指定状态）。`docs/mockups/*.png` 是与之对应的静态截图。

## 6. 图标重建

`docs/assets/logo.svg` 为源文件，修改后执行：

```powershell
python tools/build_icons.py    # 生成 app/resources/app.png (512²) 与 app.ico（7 个尺寸）
```

`main.py` 设置窗口图标；`main_window` 未设置独立图标（沿用应用图标）。

## 7. 打包与发布

```powershell
pyinstaller --noconfirm --clean --windowed --onedir --name "PTA-AI-Resolver" `
  --icon "app/resources/app.ico" --add-data "app/resources/app.png;app/resources" `
  --add-data "app/resources/fonts;app/resources/fonts" `
  --collect-all PyQt6 --collect-all qfluentwidgets `
  --hidden-import PyQt6.QtWebEngineWidgets --hidden-import PyQt6.QtWebEngineCore main.py
python tools/verify_bundle.py dist/PTA-AI-Resolver
```

推送 `v*` 标签触发 `.github/workflows/release.yml`：校验 tag 与版本号 → 安装依赖 → `pytest` → PyInstaller one-folder 构建 → `verify_bundle.py` 校验 Qt WebEngine 资源 → 压缩 → GitHub Release。普通 push / PR 触发 `.github/workflows/ci.yml` 运行 `pytest` 与 `ruff check`。
`main.py:_configure_frozen_qt()` 在冻结运行态显式设置 `QT_PLUGIN_PATH` / `QTWEBENGINEPROCESS_PATH` / `QTWEBENGINE_RESOURCES_PATH` / `QTWEBENGINE_LOCALES_PATH`，避免 WebEngine 子进程找不到资源。

发布新版本时**只需改一处**：`app/__init__.py` 的 `__version__`（顶部品牌版本、新手引导卡片、`pyproject.toml` 动态版本都读取它）。随后 `git tag vX.Y.Z && git push origin vX.Y.Z`；若 tag 与 `__version__` 不一致，CI 会在第一步失败并提示。

## 8. 扩展点

| 目标 | 位置 |
|---|---|
| 支持新编译器 / 改语言显示名 | `core/pta/compilers.py` |
| 调整提示词 / 修复反馈格式 | `core/solver/prompts.py` |
| 改验证策略（并行调试、更多测试点） | `core/solver/loop.py`、`core/pta/runner.py` |
| 新增题目集筛选维度 | `core/pta/sync.py:filter_problems` + 左栏 chips |
| 新增页面 | `app/ui/interface/` 新建页面 → `main_window.py` 的 `_NAV_ITEMS` / `_pages` 注册 |
| 改配色 / 字号 / 圆角 | `app/ui/theme/tokens.py` |
| 更换 / 增删字体字重 | `app/resources/fonts/` + `app/ui/theme/fonts.py` |
| 调整默认窗口尺寸 | `app/ui/window_geometry.py` |
| 新手引导步骤 / 文案 | `app/ui/widgets/onboarding.py:STEPS` |
| 图标样式 | `app/ui/widgets/glyphs.py` |
