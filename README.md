<div align="center">

![PTA AI Resolver Banner](docs/assets/banner.svg)

<p>
  <img src="docs/assets/logo.svg" width="76" height="76" alt="PTA AI Resolver 项目图标" />
</p>

# PTA AI Resolver

**让每一道题，都有可验证的答案。**

面向普通用户的 Windows 桌面端 PTA 辅助工具 —— 内置官方登录、云端大模型推理、PTA 在线调试验证与失败反馈修复，全程轻量、可视、可控。

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/PyQt6-6.11-00D2BE?logo=qt&logoColor=white)](https://www.riverbankcomputing.com/software/pyqt/)
[![Windows](https://img.shields.io/badge/Windows-10%2F11-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/)
[![Tests](https://img.shields.io/badge/Tests-56%2F56%20passing-brightgreen)](tests/)
[![Release](https://img.shields.io/github/v/release/Snowmelt-Luna/pta-ai-resolver?color=4CAF50)](https://github.com/Snowmelt-Luna/pta-ai-resolver/releases/latest)
[![License](https://img.shields.io/badge/License-GPL--3.0-4CAF50?logo=gnu&logoColor=white)](LICENSE)

[快速开始](#-60-秒快速开始) · [系统架构](#-系统架构) · [解题闭环](#-端到端解题闭环) · [真实战绩](#-真实联调战绩) · [使用手册](docs/USER_GUIDE.md) · [协议文档](docs/PTA_PROTOCOL.md)

</div>

---

## ✨ 为什么不只是「接个大模型」

绝大多数 AI 刷题工具止步于「把题面丢给模型，抄回答案」。本项目的核心是**把模型降级为候选生成器，把正确性交给物理判定环**：

> **🖼 多模态读图**：自动解析题面中的 `~/xxx.jpg` 图片资源（规则图、公式图、示意图），以 OpenAI 兼容 `image_url` 发给支持视觉的模型；解题台也直接渲染题面图片。

<table>
  <tr>
    <td width="25%" align="center"><b>🔐 官方登录，零风控对抗</b><br/>内置浏览器打开 <code>pintia.cn/auth/login</code>，你亲自完成官方验证，程序自动采集并加密会话，不碰滑块协议。</td>
    <td width="25%" align="center"><b>🧪 本地沙箱硬判定</b><br/>AST 静态审查 + Win32 Job Object 内存/超时限制，先跑通题面样例，才允许提交。</td>
    <td width="25%" align="center"><b>🔁 判题失败回灌修复</b><br/>真实 PTA 失败用例自动反馈给模型定向修复，重生成、重验证、重提交，形成闭环。</td>
    <td width="25%" align="center"><b>🎛 交卷门禁可调</b><br/>练习集可全自动，考试类强制二次确认；客观题交卷前无法自查的风险会被明确提示。</td>
  </tr>
</table>

---

## 🏗 系统架构

PyQt6 前后端一体、四层解耦；所有网络与 AI 任务在线程池运行，通过 `pyqtSignal` 回传主线程刷新自绘界面。

```mermaid
flowchart LR
    subgraph UI["表现层 · Windows 11 Fluent"]
        MW["无边框 QMainWindow + 顶部横栏<br/>工作台 / 题库 / 记录 / 设置"]
        LOGIN["独立登录弹窗<br/>QWebEngineView"]
        THEME["ThemeManager + tokens<br/>亮 / 暗 / 跟随系统 · 自绘令牌"]
    end

    subgraph APP["应用编排层"]
        BUS["EventBus 信号总线"]
        COORD["TaskCoordinator<br/>AI 并发 2~3 · 任务队列"]
        SYNC["SyncWorker<br/>题集 / 状态 / 提交历史"]
    end

    subgraph CORE["领域层"]
        PTA["PtaClient / SessionKeeper<br/>题面解析 · 样例清洗 · 状态同步"]
        SUB["PtaRunner<br/>在线调试 · 正式提交 · 判题轮询"]
        LLM["CloudProvider<br/>OpenAI 兼容 / 厂商预设 / 视觉"]
        SBX["编译器表<br/>36 语言取自题目集配置"]
    end

    subgraph INFRA["基础设施层"]
        DB[("SQLite<br/>题集 · 题目 · 状态 · 提交 · 草稿")]
        DPAPI["DPAPI 加密存储<br/>Cookie · API Key"]
        LOG["RotatingFileHandler"]
    end

    LOGIN -->|"cookieAdded"| PTA
    MW --> BUS --> COORD
    COORD --> LLM
    COORD --> SBX
    COORD --> SUB
    MW --> SYNC --> PTA
    SUB --> PTA
    PTA --> DB
    SUB --> DB
    PTA --> DPAPI
    LLM --> DPAPI
    BUS --> LOG
```

---

## 🔄 端到端解题闭环

```mermaid
sequenceDiagram
    autonumber
    actor U as 用户
    participant W as 内置浏览器
    participant P as PTA 协议层
    participant A as 云端 AI
    participant S as PTA 在线调试
    participant J as PTA 判题

    U->>W: 打开官方登录页并登录
    W-->>P: cookieAdded + 持久 Cookie 库
    P->>P: 双重判活 (passport + 主域)
    P-->>U: 自动关闭登录窗
    U->>P: 刷新题目集 / 拉取题面
    P->>P: 选项补齐 · 样例清洗 · 写入 SQLite
    P-->>U: 展示题目与样例

    loop 最多 N 轮修复
        U->>A: 生成候选代码 / 答案
        A-->>S: JSON 代码
        S->>S: customTestData 在评测机跑样例（不计分）
        alt 样例未全过
            S-->>A: 注入输入 / 期望 / 实际差异
        else 样例全过
            S-->>U: 允许提交
        end
    end

    U->>J: 串行提交 (客观题整卷 / 编程题逐题)
    J-->>P: submission_id
    P->>J: 轮询判题详情
    alt ACCEPTED
        J-->>U: 得分与用例通过 ✓
    else 判题失败
        J-->>P: 真实 failing 用例
        P->>A: 判题回灌修复 → 重新提交
    end
```

### 判题与自动化状态机

```mermaid
stateDiagram-v2
    [*] --> Unauthenticated
    Unauthenticated --> Ready: 官方登录 + 双重判活
    Ready --> Solving: 单题 / 批量解题
    Solving --> LocalVerified: PTA 在线调试全部样例 AC
    Solving --> Solving: 失败样例反馈定向修复
    LocalVerified --> Submitted: 提交（带节流）
    Submitted --> Accepted: 判题 ACCEPTED
    Submitted --> Repairing: 判题 WA / RE / TLE
    Repairing --> Submitted: 修改后重提
    Accepted --> [*]
```

---

## 📊 真实联调战绩

在真实账号与自定义 `deepseek-r1` 端点上完成全链路验证，数据来自实际运行日志：

<table>
  <tr>
    <td align="center"><b>7</b><br/><sub>题目集</sub></td>
    <td align="center"><b>566</b><br/><sub>缓存题目</sub></td>
    <td align="center"><b>564</b><br/><sub>样例提取</sub></td>
    <td align="center"><b>10 / 10</b><br/><sub>批量样例 AC</sub></td>
    <td align="center"><b>10 / 10</b><br/><sub>真实提交得分</sub></td>
    <td align="center"><b>30 / 30</b><br/><sub>核心测试通过</sub></td>
  </tr>
</table>

```mermaid
pie showData
    title 批量 10 题解题验证结果（样例清洗修复后）
    "一轮 AC" : 8
    "多轮修复后 AC" : 2
    "未通过" : 0
```

| 验证场景 | 输入 | 结果 |
|---|---|---|
| 官方登录自动关闭 | 浏览器完成登录并跳回主站 | Cookie 持久化 + 双重判活通过，弹窗自动关闭 |
| 全量拉题与解析 | 7 个题目集 / 566 道题 | 564 道样例提取成功，老题括号说明自动清洗 |
| AI 生成 + 沙箱 | 批量 10 道真实编程题 | 样例通过率 10/10（含 2 道多轮定向修复） |
| 真实提交 + 判题 | 2 道编程题 | 均 `ACCEPTED`，10/10 分，用例详情解析正确 |
| 判题回灌闭环 | 故意提交硬编码样例代码 | `WRONG_ANSWER` → 回灌真实失败用例 → 修复重提 `ACCEPTED` |

---

## 🚀 60 秒快速开始

> 仅支持 Windows 10/11，Python 3.11–3.13。

```powershell
git clone https://github.com/Snowmelt-Luna/pta-ai-resolver.git
cd pta-ai-resolver

python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

1. 独立无边框登录窗加载 `https://pintia.cn/auth/login`，完成官方登录后自动关闭并进入主界面。
2. 启动即静默同步题目集、真实做题状态与提交历史；顶部横栏右侧随时可点同步状态查看进度。
3. 「设置」选择服务商预设或自定义 OpenAI 兼容端点，填入 API Key（DPAPI 加密保存），可一键「测试连接」。
4. 「工作台」看总体进度与「继续做题」；「题库」三栏作业：左侧筛选/多选/收藏，中间题面，右侧选语言（题集开放的 36 种编译器）→「解题」→「在线调试」→「提交到 PTA」。
5. 「记录」查看判题历史（含用例详情）、统计看板与运行日志。

### 打包为 Windows exe

```powershell
pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --onefile --name "PTA-AI-Resolver" `
  --icon "app/resources/app.ico" --add-data "app/resources/app.png;app/resources" `
  --add-data "app/resources/fonts;app/resources/fonts" `
  --collect-all PyQt6 --collect-all qfluentwidgets `
  --hidden-import PyQt6.QtWebEngineWidgets --hidden-import PyQt6.QtWebEngineCore main.py
```

推送 `v*` 标签时，GitHub Actions 会自动完成测试、打包与 Release 发布。

---

## 🎨 界面与交互

无边框窗口 + 顶部横栏（品牌 / 四个页签 / 同步状态 / 账号 / 明暗切换 / 窗口控制），页面内全部自绘（设计令牌 `app/ui/theme/tokens.py`）。

- **默认窗口尺寸 1920×1080**（自动适配当前屏幕可用区域并居中，最小 1100×690）。
- **内置 HarmonyOS Sans SC**（Regular / Medium / Bold 三字重，GB2312 + 符号子集，约 5.3 MB），启动时注册；缺失时自动回退到 Microsoft YaHei UI。
- **新手引导**：首次启动展示四步引导（欢迎 / 登录 PTA / 配置模型 / 解题与提交），完成后写入配置；可在「设置 → 外观与引导」或账号菜单重新观看。
- **统一反馈体系**：自绘 `MessageBox`（信息 / 成功 / 警告 / 错误 / 确认，支持可复制的异常详情）与顶部居中 Toast，替代系统原生弹窗与默认 InfoBar。
- **完善空态**：工作台、题库、记录、判题面板的空白场景均提供矢量图标 + 说明文字 + 下一步动作按钮（如「立即同步题库」「清空筛选」）。
- **异常优雅处理**：全局捕获主线程与工作线程未处理异常 → 记录日志 → 弹出可复制详情的错误对话框，应用继续运行不崩溃。

| 页面 | 能力 |
|---|---|
| **工作台** | 已通过 / 已尝试 / 待修正 / 今日提交四指标；继续学习（当前题目集 + 下一题一键进入）；全部题目集完成度；最近提交；批量运行队列 |
| **题库** | 三栏工作区：① 题目列表（筛选胶囊 / 搜索 / 多选批量 / 收藏）② 题面（Markdown + 图片本地缓存）③ 代码编辑器（行号 / 高亮 / 草稿自动保存）+ 判题面板（状态、得分、用例表、失败差异、编译日志）；底部队列条 |
| **记录** | 判题历史（点击看用例详情）/ 统计（4 指标 + 题目集完成度 + 近 7 天提交柱状图）/ 运行日志 |
| **设置** | 模型与连接（预设 / Base URL / 模型 / API Key + 测试连接）、解题（默认语言 36 项 / 并发 / 轮次 / 调试超时 / 提交间隔）、外观（即时预览）、账号（登录状态 / 退出登录），吸底保存条 |

> 界面效果图与可交互原型：`docs/mockups/ui-preview.html`（顶部页签可切换四页、主题按钮可切换亮暗），静态截图见 `docs/mockups/*.png`。

**品牌与图标资产**

| 资产 | 路径 | 用途 |
|---|---|---|
| 项目图标（SVG） | `docs/assets/logo.svg` | README 与文档品牌标识 |
| 海报横幅（SVG） | `docs/assets/banner.svg` | README 顶部视觉海报 |
| 应用图标（PNG 512²） | `app/resources/app.png` | 窗口标题栏与资源 |
| Windows 图标（ICO 多尺寸） | `app/resources/app.ico` | exe 文件图标（16–256px） |
| 界面字体（TTF ×3） | `app/resources/fonts/` | HarmonyOS Sans SC Regular / Medium / Bold 与许可说明 |

运行 `python tools/build_icons.py` 可从 `logo.svg` 一键重建 PNG 与 ICO。

---

## 🗺 里程碑路线图

```mermaid
gantt
    title 开发里程碑
    dateFormat  YYYY-MM-DD
    axisFormat  %m-%d
    section 基座
    M0 脚手架与 Fluent 窗口      :done, m0, 2026-12-26, 1d
    M1 官方登录与协议层          :done, m1, after m0, 1d
    section 核心闭环
    M3 AI 解题与 Windows 沙箱    :done, m3, after m1, 1d
    M4 提交器与判题门禁          :done, m4, after m3, 1d
    section 体验与交付
    M5 判题回灌与界面拓展        :done, m5, after m4, 1d
    M6 GitHub Actions 自动 Release :active, m6, after m5, 1d
```

---

## 🛡 安全与隐私

- **凭据不落明文**：Cookie 与 API Key 经 Windows DPAPI（用户账户绑定）加密保存于 `%LOCALAPPDATA%`，不进入项目目录与 Git。
- **国内/海外流量隔离**：PTA 客户端 `trust_env=False` 强制直连，AI 请求跟随系统代理，互不干扰。
- **沙箱隔离**：AST 静态审查拦截危险模块与魔法属性；Win32 Job Object 限制内存并在关闭时终止进程树。
- **交卷不可逆保护**：默认半自动，交卷始终弹窗二次确认；客观题交卷前不可自查的副作用会在界面明示。

---

## 📚 文档索引

| 文档 | 内容 |
|---|---|
| [架构设计](docs/ARCHITECTURE.md) | 分层架构、线程模型、数据流与关键设计决策 |
| [PTA 协议手册](docs/PTA_PROTOCOL.md) | 实测接口、题型 payload、提交语义与风控要点 |
| [用户使用手册](docs/USER_GUIDE.md) | 安装、登录、配置、解题、提交、回灌与常见问题 |
| [开发与发布指南](docs/DEVELOPMENT.md) | 目录结构、测试、打包、CI/CD 与扩展方式 |

---

## 📄 许可

本项目采用 [GPL-3.0](LICENSE) 开源，与 PyQt6、PyQt6-Fluent-Widgets 授权一致。仅供学习与个人自用，请遵守所在平台的使用规范。

<div align="center">
  <sub>Built with PyQt6 · PyQt6-Fluent-Widgets · QtWebEngine · httpx · pydantic · pywin32</sub>
</div>
