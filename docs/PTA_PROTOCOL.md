# PTA 协议层实测笔记

以下均为本工具在真实账号上验证过的接口与字段（2026-12 实测）。协议层实现见 `app/core/pta/client.py`、`runner.py`、`sync.py`。

## 1. 会话

| 项 | 说明 |
|---|---|
| 登录页 | `https://pintia.cn/auth/login`（`passport.pintia.cn` 根路径 404） |
| 判活 | `GET https://passport.pintia.cn/api/u/current`，必须带 `Accept: application/json`（否则返回 protobuf）；响应 `{"user": {...}}` |
| 主域判活 | `GET https://pintia.cn/api/u/current`；Cookie 齐全时正常返回，缺少 `PTASession` 时返回 `{"error":{"code":"USER_NOT_FOUND"}}` |
| Cookie 采集 | `QWebEngineProfile.cookieStore().cookieAdded` + 兜底读取持久 Profile 的 `Cookies` SQLite（`v10` 前缀 DPAPI 解密），缺 `PTASession` 时以库为准 |
| 客户端 | `httpx.Client(trust_env=False)` 强制直连（PTA 为国内站，避免系统代理带偏） |

## 2. 题集与题目

| 用途 | 接口 | 关键字段 |
|---|---|---|
| 我的题目集 | `GET /api/problem-sets?filter=&limit=100&order_by=END_AT&asc=true` | `filter` 必传（空为 `{}`）；`problemSets[]`；`examIdByProblemSetId` 映射 exam id |
| 题集元信息 | `GET /api/problem-sets/{psid}/exams` | `exam.{id,score,status,ended,startAt,endAt}`；`problemSet.problemSetConfig.compilers`（36 个编译器）；`enableCustomTestData`；顶层 `status`；`permission.permission` |
| 题量统计 | `GET /api/problem-sets/{psid}/problem-summaries` | `summaries.<TYPE>.{total,totalScore}` |
| 整卷题面 | `GET /api/problem-sets/{psid}/exam-problems?problem_type=` | `problemSetProblems[]`（含 `content`、`problemConfig`、`score`、`compiler`）；`examLabelByProblemSetProblemId`（`7-1` 等题号）；`organizationById` |
| 整卷状态 | `GET /api/problem-sets/{psid}/exam-problem-status` | `problemStatus[]`：`PROBLEM_ACCEPTED / PROBLEM_WRONG_ANSWER / PROBLEM_NO_ANSWER / NO_PROBLEM_STATUS`，一次拿整卷 |
| 单题最近提交 | `GET /api/problem-sets/{psid}/last-submissions?problem_set_problem_id=` | `submission.submissionDetails[].programmingSubmissionDetail.program`（含线上源码） |
| 我的提交历史 | `GET /api/problem-sets/{psid}/submissions?limit=100&filter={"userId":<me>}` | `before` 游标分页 + `hasBefore`；`total` 不可信；按题过滤参数被忽略，需本地筛 |

**注意**

- `permission` 是可见性位掩码：普通课程题集实测均为 `47`，不影响提交；提交门禁只看 `status != "END"` 与 `!exam_ended`。
- `exam-problem-status` 比提交历史更权威、更轻：进度聚合完全基于它，不再用本地提交表推算。

## 3. 编译器和语言

- 36 个编译器代码：`GCC GXX CLANG CLANGXX JAVAC PYTHON2 PYTHON3 PYPY3 RUBY BASH CAT CLISP FPC GO GHC LUA LUAJIT MCS NODE OCAMLC PHP PERL AWK DMD RKT VALAC VBNC KOTLIN SWIFT OBJC FORTRAN OCTAVE RLANG ASM RUST SCALA`（完整映射见 `compilers.py`）。
- 题集实际开放的列表在 `/exams` → `problemSetConfig.compilers`；题目自身若带 `compiler` 字段则强制使用该编译器。

## 4. 提交、在线调试与判题

| 操作 | 请求 | 说明 |
|---|---|---|
| 正式提交（编程题） | `POST /api/exams/{examId}/exam-submissions` | body：`{"problemType":"PROGRAMMING","details":[{"problemId":"0","problemSetProblemId":pid,"programmingSubmissionDetail":{"program":code,"compiler":"PYTHON3"}}]}`；返回 `submissionId` |
| **在线调试** | 同一接口，detail 加 `customTestData: {"hasCustomTestData": true, "content": "输入\n"}` | 实测可用；不计分、不写入提交历史；C / Go / Java 均可在官方评测机运行（Python 约 1s，Go 约 15–20s） |
| 判题结果 | `GET /api/submissions/{sid}` | `submission.{status,score,compiler,time,memory}`；`judgeResponseContents[0].programmingJudgeResponseContent.{compilationResult{success,log}, testcaseJudgeResults{id:{result,time,memory,exitcode,stdout,stderr,error,showOutput,testcaseScore}}}` |
| 在线调试结果 | `GET /api/submissions/{sid}?custom_test_data_submission=true` | `testcaseJudgeResults.custom` 含 `stdout/stderr/exitcode/time`；状态为 `NEUTRAL`（不计分） |
| 客观题提交 | 同一提交接口，按题型整卷 upsert | `TRUE_OR_FALSE → trueOrFalseSubmissionDetail`、`MULTIPLE_CHOICE → multipleChoiceSubmissionDetail`、多选 `multipleChoiceMoreThanOneAnswerSubmissionDetail`、填空 `fillInTheBlankSubmissionDetail`；一次 POST 必须带该题型全部答案，交卷前拿不到对错 |
| 交卷 | `PUT /api/exams/{examId}/end` | 不可逆；UI 不提供入口 |
| 编译失败 | `testcaseJudgeResults` 为空，`compilationResult.success=false` 且带完整日志 | 判题面板单独处理编译错误态 |

**安全与限频**

- 客户端全局最小请求间隔 1 秒（`PtaClient._pace`），429 自动退避重试；提交/调试另有 `submit_interval_sec`（默认 1.5s）。
- `GET /api/u/current` 不带 JSON Accept 返回 protobuf；`/api/problem-sets` 缺 `filter` 会 404。
- 官方历史提交的 `detail_json` 不含用例明细；只有本工具提交（`source='local'`）与在线调试保存完整用例。

## 5. 样例解析

- 优先读 `problemConfig.programmingProblemConfig.exampleTestDatas`。
- 题面 Markdown 围栏样例（`### 输入样例1` + ```in``` / ```out```）与无围栏老题样例（`输入样例:` / `输出样例:`）两套正则。
- `clean_sample_text` 剔除 `(repeat=2)`、`(n=3)`、`（说明）` 等括号内说明文字，避免污染输入。
- 数值题精度：题目未写明小数位时不要自行四舍五入。
