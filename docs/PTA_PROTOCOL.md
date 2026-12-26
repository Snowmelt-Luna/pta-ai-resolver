# PTA 协议手册

本手册整理自 PTA 生产前端 `exam-app` 与真实账号联调结果，供开发与排障使用。接口可能随平台更新变化，遇到 404 / 非 JSON 响应时优先核对本文。

## 基础信息

| 项 | 值 |
|---|---|
| 主站 | `https://pintia.cn` |
| 登录页 | `https://pintia.cn/auth/login` |
| 判活与登录 API 域 | `https://passport.pintia.cn` |
| 协议 | JSON over HTTPS，Cookie 会话鉴权 |
| 请求头 | `Accept: application/json;charset=UTF-8`、`Origin: https://pintia.cn`、`Referer: https://pintia.cn/` |

> `https://passport.pintia.cn` 根路径返回 404；登录必须走主站 `/auth/login`。

## 会话与 Cookie

| Cookie | 域 | 作用 |
|---|---|---|
| `PTASession` | `.pintia.cn` | **主域业务接口必需**，HttpOnly，缺失时返回 `USER_NOT_FOUND` |
| `JSESSIONID` | `pintia.cn` | 会话相关 |
| `_ga` / `_ga_ZHCNP8KECW` / `_bl_uid` | `.pintia.cn` / `pintia.cn` | 统计与设备标识 |

登录成功后执行双重判活：

1. `GET https://passport.pintia.cn/api/u/current` → 200 且响应含 `user` 对象。
2. `GET https://pintia.cn/api/problem-sets?filter=&limit=1&order_by=END_AT&asc=true` → 200 且非 `USER_NOT_FOUND`。

QtWebEngine 的持久 Cookie 库位于 `web_profile/Cookies`（SQLite，`host_key / name / value / path`），作为 `cookieAdded` 信号之外的权威兜底来源。

## 接口清单

| 用途 | 方法与路径 | 关键参数 |
|---|---|---|
| 题目集列表 | `GET /api/problem-sets` | **`filter` 必传**（`""` 或 `{"endAtAfter":"<UTC ISO>"}`）、`limit`、`order_by=END_AT`、`asc=true` |
| 题目集详情 | `GET /api/problem-sets/{psid}/exams` | — |
| 题型题量 | `GET /api/problem-sets/{psid}/problem-summaries` | 响应 `summaries[题型].total` |
| 题目列表 | `GET /api/problem-sets/{psid}/exam-problems` | `problem_type=<枚举>`；响应 `problemSetProblems[]` |
| 提交答案 | `POST /api/exams/{exam_id}/exam-submissions` | body `{problemType, details}` |
| 判题详情 | `GET /api/exams/{exam_id}/submissions/{submission_id}` | 响应 `submission` 包装 |
| 交卷 | `PUT /api/exams/{exam_id}/end` | 不可逆 |

题目集列表返回 `problemSets[]` 与 `examIdByProblemSetId` 映射；名称字段为 `name`，题目集 ID 为 `id`，对应 `exam_id` 从映射中取。

## 题型与 detailKey

| 题型枚举 | detailKey | payload 字段 |
|---|---|---|
| `TRUE_OR_FALSE` | `trueOrFalseSubmissionDetail` | `{"answer": "TRUE"\|"FALSE"}` |
| `MULTIPLE_CHOICE` | `multipleChoiceSubmissionDetail` | `{"answer": "B"}` |
| `MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER` | `multipleChoiceMoreThanOneAnswerSubmissionDetail` | `{"answers": ["A","C"]}` |
| `FILL_IN_THE_BLANK` | `fillInTheBlankSubmissionDetail` | `{"answers": ["..."]}` |
| `FILL_IN_THE_BLANK_FOR_PROGRAMMING` | `fillInTheBlankForProgrammingSubmissionDetail` | `{"answers": ["..."]}` |
| `CHOICE_BLANK` | `choiceBlankSubmissionDetail` | `{"answers": ["..."]}` |
| `PROGRAMMING` | `programmingSubmissionDetail` | `{"program": "...", "compiler": "PYTHON3"}` |
| `CODE_COMPLETION` | `codeCompletionSubmissionDetail` | `{"program": "...", "compiler": "..."}` |
| `SQL_PROGRAMMING` | `sqlProgrammingSubmissionDetail` | `{"program": "..."}` |

首版支持：判断 / 单选 / 多选 / 填空 + 编程题。

## 提交语义

- **客观题**：同一题型按整卷 upsert，一次 POST 会覆盖该题型此前全部答案，因此必须一次提交该题型全部答案；交卷前不返回对错，`standard-answers` 为空。
- **编程题**：逐题独立提交，可反复提交并重新判题，约 1 秒出结果；响应顶层含 `submissionId`。
- **编译器**：`PYTHON3`、`GXX`、`GCC`、`JAVAC` 等，`NO_COMPILER` 表示未锁定。

提交体示例（编程题）：

```json
{
  "problemType": "PROGRAMMING",
  "details": [
    {
      "problemId": "0",
      "problemSetProblemId": "2107836493740183572",
      "programmingSubmissionDetail": {"program": "print(...)", "compiler": "PYTHON3"}
    }
  ]
}
```

## 判题详情结构

`GET /api/exams/{exam_id}/submissions/{submission_id}` 返回 `submission`：

- `status`：如 `ACCEPTED`、`WRONG_ANSWER`、`TIME_LIMIT_EXCEEDED`、`COMPILE_ERROR`
- `score`：得分
- `judgeResponseContents[].programmingJudgeResponseContent.testcaseJudgeResults`：以用例编号为键的字典，含 `result`、`testcaseScore`、`time`、`stdout`、`stderr`、`error`

程序将其规整为 `{status, score, cases[], failing[]}`，并把失败用例格式化为 AI 回灌反馈。

## 题面解析规则

| 字段 | 来源与处理 |
|---|---|
| 标题 | `problemSetProblems[].title` 优先，回退题面首行 |
| 选项 | content 仅有题干时，从 `problemConfig.*Config.choices` 补齐 `A. … B. …` |
| 样例（优先） | `problemConfig.programmingProblemConfig.exampleTestDatas[]` 的 `input` / `output` |
| 样例（回退） | 题面中 `### 输入样例N:` + 代码围栏，或无围栏的 `输入样例:` / `输出样例:` |
| 样例清洗 | 剔除 `(repeat=2)`、`(n=3)`、`（说明）` 等括号内说明文字 |
| 题面图片 | `~/xxx.jpg` 对应 `https://images.ptausercontent.com/xxx.jpg`，下载后转 `data:image/jpeg;base64,...` 作为 `image_url` 发给视觉模型 |

注意：题目未明确小数位时，答案键通常是参考实现的原始浮点字符串，**不要自行四舍五入**。

## 错误码与风控

| 现象 | 含义 | 处理 |
|---|---|---|
| `USER_NOT_FOUND` (404) | 未登录或缺少 `PTASession` | 重新打开官方登录页，检查 Cookie 完整性 |
| `GATEWAY_WRONG_CAPTCHA` | 验证码错误或网关风控兜底 | 停止高频重试，等待或换出口；本项目不绕过滑块 |
| `NOT_JSON` / 406 | 路径不存在被 SPA 兜底返回 HTML | 核对路径与必填参数（尤其 `filter`） |
| `PERMISSION_DENIED` | 账号无该资源权限 | 跳过该题目集 |

提交遵循 `submit_interval_sec` 最小间隔（默认 1.5s）串行执行，避免触发风控窗口。
