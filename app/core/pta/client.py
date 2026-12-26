"""PTA protocol client built against the platform's real API semantics.

Every method maps to one verified endpoint (see docs/PTA_PROTOCOL.md):

    GET  passport.pintia.cn/api/u/current            current user
    GET  /api/problem-sets                           my problem sets + examId map
    GET  /api/problem-sets/{psid}/exams              exam, compilers, permission
    GET  /api/problem-sets/{psid}/problem-summaries  counts per problem type
    GET  /api/problem-sets/{psid}/exam-problems      full statements + samples
    GET  /api/problem-sets/{psid}/exam-problem-list  lightweight list (paged)
    GET  /api/problem-sets/{psid}/exam-problem-status whole-set status in one call
    GET  /api/problem-sets/{psid}/last-submissions   latest submission incl. source
    GET  /api/problem-sets/{psid}/submissions        history (cursor paging)
    GET  /api/submissions/{sid}                      judge detail
    POST /api/exams/{examId}/exam-submissions        submit (and online debug)
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.pta.compilers import DEFAULT_COMPILER
from app.core.pta.models import (
    CompileResult,
    JudgeCase,
    JudgeResult,
    Problem,
    ProblemSet,
    ProblemType,
    Sample,
    Submission,
)
from app.core.pta.rate_limit import global_limiter, retry_delay
from app.core.pta.session import SessionKeeper
from app.infra.logger import logger


class PtaError(RuntimeError):
    """Protocol-level failure with a human-readable Chinese message."""

    def __init__(self, message: str, status_code: int | None = None, code: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


# --- statement parsing ------------------------------------------------------
_FENCED_SAMPLE_RE = re.compile(
    r"(?:输入样例|样例输入|Sample\s+Input)\s*\d*\s*[:：]?\s*\n"
    r"(?:```[a-zA-Z]*\s*\n)?(.*?)\n?\s*```\s*\n?\s*"
    r"(?:###\s*)?(?:输出样例|样例输出|Sample\s+Output)\s*\d*\s*[:：]?\s*\n"
    r"(?:```[a-zA-Z]*\s*\n)?(.*?)(?=\n?\s*```|\n\s*(?:###\s*)?(?:输入样例|样例输入|输出样例|样例输出|提示|说明|Sample\s+)|$)",
    re.IGNORECASE | re.DOTALL,
)
_PLAIN_SAMPLE_RE = re.compile(
    r"(?:输入样例|样例输入|Sample\s+Input)\s*[:：]?\s*\n(.*?)\n\s*"
    r"(?:输出样例|样例输出|Sample\s+Output)\s*[:：]?\s*\n(.*?)(?=\n\s*(?:输入样例|样例输入|输出样例|样例输出|提示|说明|Sample\s+)|$)",
    re.IGNORECASE | re.DOTALL,
)
_COMMENT_PAREN_RE = re.compile(r"[（(][^）)]*(?:[=＝]|[\u4e00-\u9fff])[^）)]*[）)]")
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
_CHOICE_LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def clean_sample_text(text: str) -> str:
    """Strip explanatory annotations such as ``(repeat=2)`` from legacy samples."""
    lines: list[str] = []
    for line in (text or "").splitlines():
        cleaned = _COMMENT_PAREN_RE.sub("", line).rstrip()
        if cleaned.strip():
            lines.append(cleaned)
    return "\n".join(lines)


def _walk(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk(item)


def find_choices(config: dict[str, Any]) -> list[tuple[str, str]]:
    """Locate objective-question options inside ``problemConfig.*Config.choices``."""
    for node in _walk(config):
        choices = node.get("choices")
        if isinstance(choices, list) and choices:
            result: list[tuple[str, str]] = []
            for idx, item in enumerate(choices):
                label = _CHOICE_LABELS[idx] if idx < len(_CHOICE_LABELS) else str(idx + 1)
                if isinstance(item, dict):
                    label = str(item.get("label") or item.get("option") or label).strip()
                    text = str(item.get("content") or item.get("text") or item.get("value") or "").strip()
                else:
                    text = str(item).strip()
                if text:
                    result.append((label, text))
            if result:
                return result
    return []


def ensure_choices(content: str, config: dict[str, Any]) -> str:
    """Append ``A. … B. …`` options when the statement only carries the stem."""
    if not config or re.search(r"(?m)^\s*A[\.、\)]", content):
        return content
    choices = find_choices(config)
    if not choices:
        return content
    return f"{content.rstrip()}\n\n" + "\n".join(f"{label}. {text}" for label, text in choices)


def extract_samples(content: str, config: dict[str, Any]) -> list[Sample]:
    """Samples come from ``exampleTestDatas`` first, then from the statement text."""
    for node in _walk(config):
        raw = node.get("exampleTestDatas") or node.get("samples") or node.get("sampleList")
        if isinstance(raw, list) and raw:
            samples = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                inp = item.get("input") or item.get("sampleInput") or item.get("stdin") or ""
                out = item.get("output") or item.get("sampleOutput") or item.get("stdout") or ""
                if str(inp) or str(out):
                    samples.append(Sample(input=str(inp).rstrip("\n"), output=str(out).rstrip("\n")))
            if samples:
                return samples
    samples = []
    for pattern in (_FENCED_SAMPLE_RE, _PLAIN_SAMPLE_RE):
        for match in pattern.finditer(content or ""):
            samples.append(Sample(input=clean_sample_text(match.group(1)), output=clean_sample_text(match.group(2))))
        if samples:
            break
    return samples


def extract_problem_config(config: dict[str, Any]) -> dict[str, int]:
    """Pull limits out of ``problemConfig.programmingProblemConfig``."""
    node = {}
    for item in _walk(config):
        if "timeLimit" in item or "memoryLimit" in item:
            node = item
            break
    return {
        "time_limit_ms": _as_int(node.get("timeLimit")),
        "memory_limit_kb": _as_int(node.get("memoryLimit")),
        "code_size_limit_kb": _as_int(node.get("codeSizeLimit")),
    }


def parse_judge_detail(payload: Any, submission_id: str = "") -> JudgeResult:
    """Parse ``GET /api/submissions/{sid}`` (or the custom-test variant) into a JudgeResult."""
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    if not isinstance(data, dict):
        return JudgeResult(submission_id=submission_id)
    sub = data.get("submission", data) if isinstance(data.get("submission"), dict) else data
    if not isinstance(sub, dict):
        return JudgeResult(submission_id=submission_id)

    result = JudgeResult(
        submission_id=str(sub.get("id") or submission_id),
        status=str(sub.get("status") or ""),
        score=sub.get("score"),
        compiler=str(sub.get("compiler") or ""),
        time_sec=_as_float(sub.get("time")),
        memory_bytes=_as_int(sub.get("memory")),
        submitted_at=str(sub.get("submitAt") or ""),
        judged_at=str(sub.get("judgeAt") or ""),
        raw=data,
    )
    public_cases = data.get("publicCases")
    if isinstance(public_cases, dict):
        result.public_cases = {str(k): bool(v) for k, v in public_cases.items()}

    for content in sub.get("judgeResponseContents") or []:
        if not isinstance(content, dict):
            continue
        prog = content.get("programmingJudgeResponseContent") or {}
        if not isinstance(prog, dict):
            continue
        compile_raw = prog.get("compilationResult")
        if isinstance(compile_raw, dict):
            result.compile = CompileResult(
                success=bool(compile_raw.get("success")),
                log=str(compile_raw.get("log") or ""),
                error=str(compile_raw.get("error") or ""),
            )
        for cid, case in (prog.get("testcaseJudgeResults") or {}).items():
            if not isinstance(case, dict):
                continue
            result.cases.append(JudgeCase(
                name=str(cid),
                result=str(case.get("result") or ""),
                score=_as_float(case.get("testcaseScore")),
                time_sec=_as_float(case.get("time")),
                memory_bytes=_as_int(case.get("memory")),
                exit_code=_as_int(case.get("exitcode")),
                signal=_as_int(case.get("termsig")),
                stdout=str(case.get("stdout") or ""),
                stderr=str(case.get("stderr") or ""),
                error=str(case.get("error") or ""),
                exceed=str(case.get("exceed") or ""),
                is_public=result.public_cases.get(str(cid), False),
                shown=bool(case.get("showOutput")),
            ))
        break
    return result


def _as_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


def _as_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _local_time(value: str) -> str:
    """PTA returns UTC ISO strings; store local 'YYYY-MM-DD HH:MM:SS'."""
    text = (value or "").strip()
    if not text:
        return ""
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return stamp.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text[:19].replace("T", " ")


class PtaClient:
    """Stateless wrapper over one authenticated SessionKeeper.

    PTA throttles bursts (HTTP 429 "您访问得太快啦").  Every request is spaced
    by a shared minimum interval and retried with backoff on 429 / 5xx.
    """

    #: Minimum seconds between two requests from this client.
    min_interval: float = 0.35
    max_retries: int = 3

    def __init__(self, session: SessionKeeper) -> None:
        self.session = session
        self._last_request = 0.0

    def _pace(self) -> None:
        # min_interval == 0 is used by tests to bypass pacing.
        if self.min_interval > 0:
            global_limiter().wait()

    # ------------------------------------------------------------ transport
    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Perform a request and normalise platform errors.

        PTA answers unknown/unauthorised paths with HTTP 406 and an empty body,
        permission failures with HTTP 403 + ``PERMISSION_DENIED``, and rate
        limits with HTTP 429.  Only idempotent GET requests are retried; a POST
        submission is never replayed to avoid duplicate judge records.
        """
        resp: httpx.Response | None = None
        retryable = method.upper() == "GET"
        for attempt in range(self.max_retries + 1):
            self._pace()
            try:
                resp = self.session.client.request(method, path, **kwargs)
            except httpx.HTTPError as exc:
                if retryable and attempt < self.max_retries:
                    time.sleep(retry_delay(attempt, base=0.8))
                    continue
                raise PtaError(f"网络错误：{exc}") from exc
            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                cooldown = global_limiter().penalize(retry_after, base=1.5 * (attempt + 1))
                if retryable and attempt < self.max_retries:
                    time.sleep(retry_delay(attempt, retry_after, base=cooldown))
                    continue
                raise PtaError("请求过于频繁（429），请稍后再试", 429, "RATE_LIMITED")
            if resp.status_code in (500, 502, 503, 504) and retryable and attempt < self.max_retries:
                time.sleep(retry_delay(attempt, base=0.8))
                continue
            break
        assert resp is not None

        if resp.status_code == 406:
            raise PtaError("PTA 接口返回 406（未登录或接口不可用）", 406, "NOT_AVAILABLE")
        if resp.status_code == 401:
            raise PtaError("登录状态已失效，请重新登录", 401, "NOT_LOGGED_IN")
        if resp.status_code >= 400:
            code = ""
            message = ""
            try:
                body = resp.json()
                if isinstance(body, dict):
                    err = body.get("error") or {}
                    code = str(err.get("code") or body.get("code") or "")
                    message = str(err.get("message") or body.get("message") or "")
            except ValueError:
                pass
            if resp.status_code == 403:
                raise PtaError(message or "无操作权限", 403, code or "PERMISSION_DENIED")
            if "GATEWAY_WRONG_CAPTCHA" in code or "GATEWAY_WRONG_CAPTCHA" in resp.text:
                raise PtaError("触发平台风控，请稍后再试", resp.status_code, "RISK_CONTROL")
            raise PtaError(
                f"接口返回 {resp.status_code}{('：' + message) if message else ''}",
                resp.status_code, code,
            )
        try:
            return resp.json()
        except ValueError as exc:
            raise PtaError("接口返回非 JSON", resp.status_code, "NOT_JSON") from exc

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, params=params)

    # --------------------------------------------------------------- account
    def current_user(self) -> dict[str, Any]:
        """Return the signed-in user object from passport.

        The endpoint answers protobuf unless ``Accept: application/json`` is sent.
        """
        base = self.session.settings.pta.passport_api_url.rstrip("/")
        payload = self._request(
            "GET", f"{base}/api/u/current",
            headers={"Accept": "application/json;charset=UTF-8"},
        )
        user = payload.get("user") if isinstance(payload, dict) else None
        return user if isinstance(user, dict) else {}

    def current_user_id(self) -> str:
        return str(self.current_user().get("id") or "")

    # ----------------------------------------------------------- problem sets
    def list_problem_sets(self, limit: int = 100, only_active: bool = False) -> list[ProblemSet]:
        """My problem sets; ``filter`` is mandatory (``{}`` for all)."""
        flt = "{}"
        if only_active:
            now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            flt = json.dumps({"endAtAfter": now}, separators=(",", ":"))
        data = self._get(
            "/api/problem-sets",
            params={"filter": flt, "limit": limit, "order_by": "END_AT", "asc": "true"},
        )
        exam_map = (data or {}).get("examIdByProblemSetId") or {}
        result: list[ProblemSet] = []
        for item in (data or {}).get("problemSets") or []:
            psid = str(item.get("id") or "")
            if not psid:
                continue
            result.append(ProblemSet(
                id=psid,
                title=str(item.get("name") or item.get("title") or ""),
                exam_id=str(exam_map.get(psid) or item.get("examId") or "") or None,
                kind=str(item.get("type") or ""),
                status=str(item.get("status") or ""),
                time_type=str(item.get("timeType") or ""),
                start_at=item.get("startAt"),
                end_at=item.get("endAt"),
                organization=str(item.get("organizationName") or ""),
                owner=str(item.get("ownerNickname") or ""),
                scoring_rule=str(item.get("scoringRule") or ""),
                manageable=bool(item.get("manageable")),
            ))
        return result

    def get_problem_set_meta(self, problem_set_id: str) -> dict[str, Any]:
        """Exam container + allowed compilers + permission for one problem set."""
        data = self._get(f"/api/problem-sets/{problem_set_id}/exams") or {}
        exam = data.get("exam") or {}
        ps = data.get("problemSet") or {}
        cfg = ps.get("problemSetConfig") or {}
        permission = data.get("permission") or {}
        return {
            "exam_id": str(exam.get("id") or ""),
            "exam_score": float(exam.get("score") or 0),
            "exam_status": str(exam.get("status") or ""),
            "exam_ended": bool(exam.get("ended")),
            "exam_start_at": exam.get("startAt"),
            "exam_end_at": exam.get("endAt"),
            "accept_count": int(exam.get("acceptCount") or 0),
            "status": str(data.get("status") or ""),
            "permission": int(permission.get("permission") or 0),
            "compilers": [str(c) for c in (cfg.get("compilers") or [])],
            "enable_custom_test": bool(cfg.get("enableCustomTestData", True)),
            "scoring_rule": str(cfg.get("scoringRule") or ""),
            "problem_set_type": str(ps.get("type") or ""),
            "name": str(ps.get("name") or ""),
            "server_time": str(data.get("serverTime") or ""),
        }

    def get_summaries(self, problem_set_id: str) -> dict[str, dict[str, float]]:
        """``{problemType: {total, totalScore}}`` for the whole set."""
        data = self._get(f"/api/problem-sets/{problem_set_id}/problem-summaries") or {}
        summaries = data.get("summaries") or {}
        result: dict[str, dict[str, float]] = {}
        for ptype, info in summaries.items():
            if isinstance(info, dict):
                result[str(ptype)] = {
                    "total": float(info.get("total") or 0),
                    "total_score": float(info.get("totalScore") or 0),
                }
            else:
                result[str(ptype)] = {"total": float(info or 0), "total_score": 0.0}
        return result

    # -------------------------------------------------------------- problems
    def list_exam_problems(
        self,
        problem_set_id: str,
        problem_type: ProblemType | str | None = None,
    ) -> list[Problem]:
        """Full statements for one problem type (or all when ``problem_type`` is None)."""
        params: dict[str, Any] = {}
        if problem_type is not None:
            params["problem_type"] = getattr(problem_type, "value", str(problem_type))
        data = self._get(f"/api/problem-sets/{problem_set_id}/exam-problems", params=params) or {}
        labels = data.get("examLabelByProblemSetProblemId") or {}
        orgs = data.get("organizationById") or {}
        items = data.get("problemSetProblems") or []
        problems = [
            self.parse_problem(item, problem_set_id, labels, orgs, index)
            for index, item in enumerate(items)
        ]
        return problems

    def fetch_all_problems(self, problem_set_id: str) -> list[Problem]:
        """Fetch every supported problem type, verifying counts against summaries."""
        summaries = self.get_summaries(problem_set_id)
        problems: list[Problem] = []
        for type_name, info in summaries.items():
            try:
                ptype = ProblemType(type_name)
            except ValueError:
                continue
            fetched = self.list_exam_problems(problem_set_id, ptype)
            expected = int(info.get("total") or 0)
            if expected and len(fetched) != expected:
                logger.warning(
                    "题目集 %s 题型 %s 数量不一致：期望 %d，实际 %d",
                    problem_set_id, type_name, expected, len(fetched),
                )
            problems.extend(fetched)
        return problems

    @staticmethod
    def parse_problem(
        raw: dict[str, Any],
        problem_set_id: str,
        labels: dict[str, str] | None = None,
        organizations: dict[str, Any] | None = None,
        order_index: int = 0,
    ) -> Problem:
        type_value = str(raw.get("problemType") or raw.get("type") or "PROGRAMMING")
        try:
            problem_type = ProblemType(type_value)
        except ValueError:
            problem_type = ProblemType.PROGRAMMING
        content = str(raw.get("content") or raw.get("description") or "")
        config = raw.get("problemConfig") or raw.get("config") or {}
        if not isinstance(config, dict):
            config = {}
        pid = str(raw.get("id") or raw.get("problemSetProblemId") or raw.get("problemId") or "")
        labels = labels or {}
        org_id = str(raw.get("authorOrganizationId") or "")
        org = (organizations or {}).get(org_id) or {}
        compiler_raw = str(raw.get("compiler") or "")
        limits = extract_problem_config(config)
        return Problem(
            id=pid,
            problem_set_id=problem_set_id,
            problem_type=problem_type,
            label=str(labels.get(pid) or raw.get("label") or raw.get("examLabel") or ""),
            title=str(raw.get("title") or ""),
            content=ensure_choices(content, config),
            score=float(raw.get("score") or 0),
            difficulty=int(raw.get("difficulty") or 0),
            accept_count=int(raw.get("acceptCount") or 0),
            submit_count=int(raw.get("submitCount") or 0),
            order_index=int(raw.get("problemPoolIndex") or raw.get("orderIndex") or order_index),
            compiler="" if compiler_raw in ("", "NO_COMPILER") else compiler_raw,
            problem_status=str(raw.get("problemStatus") or ""),
            samples=extract_samples(content, config),
            time_limit_ms=limits["time_limit_ms"],
            memory_limit_kb=limits["memory_limit_kb"],
            code_size_limit_kb=limits["code_size_limit_kb"],
            author=str(raw.get("author") or ""),
            organization=str(org.get("name") or ""),
        )

    def list_exam_problem_brief(
        self,
        problem_set_id: str,
        problem_type: ProblemType | str | None = None,
        page: int = 0,
        limit: int = 200,
    ) -> dict[str, Any]:
        """Lightweight list (no statements); returns ``{total, problems, labels}``."""
        params: dict[str, Any] = {"page": page, "limit": min(max(limit, 1), 200)}
        if problem_type is not None:
            params["problem_type"] = getattr(problem_type, "value", str(problem_type))
        data = self._get(f"/api/problem-sets/{problem_set_id}/exam-problem-list", params=params) or {}
        labels = data.get("examLabelByProblemSetProblemId") or {}
        problems = [
            self.parse_problem(item, problem_set_id, labels, None, index)
            for index, item in enumerate(data.get("problemSetProblems") or [])
        ]
        return {"total": int(data.get("total") or 0), "problems": problems, "labels": labels}

    # ---------------------------------------------------------------- status
    def get_problem_status(self, problem_set_id: str) -> dict[str, str]:
        """Whole-set status in one call: ``{problemSetProblemId: problemSubmissionStatus}``."""
        data = self._get(f"/api/problem-sets/{problem_set_id}/exam-problem-status") or {}
        result: dict[str, str] = {}
        for item in data.get("problemStatus") or []:
            if isinstance(item, dict) and item.get("id"):
                result[str(item["id"])] = str(item.get("problemSubmissionStatus") or "")
        return result

    # ----------------------------------------------------------- submissions
    def get_last_submission(self, problem_set_id: str, problem_id: str) -> dict[str, Any] | None:
        """Latest submission for one problem, including the submitted source code."""
        data = self._get(
            f"/api/problem-sets/{problem_set_id}/last-submissions",
            params={"problem_set_problem_id": problem_id},
        ) or {}
        sub = data.get("submission")
        return sub if isinstance(sub, dict) else None

    def list_my_submissions(
        self,
        problem_set_id: str,
        user_id: str,
        limit: int = 100,
        max_pages: int = 20,
    ) -> list[Submission]:
        """All of the user's submissions in one problem set (cursor paging)."""
        flt = json.dumps({"userId": user_id}, separators=(",", ":"))
        collected: list[Submission] = []
        before = ""
        for _ in range(max_pages):
            params: dict[str, Any] = {"limit": min(max(limit, 1), 200), "filter": flt}
            if before:
                params["before"] = before
            data = self._get(f"/api/problem-sets/{problem_set_id}/submissions", params=params) or {}
            items = data.get("submissions") or []
            if not isinstance(items, list) or not items:
                break
            for item in items:
                collected.append(self.parse_submission(item))
            if not data.get("hasBefore"):
                break
            before = str(items[-1].get("id") or "")
            if not before:
                break
        return collected

    @staticmethod
    def parse_submission(raw: dict[str, Any]) -> Submission:
        try:
            ptype = ProblemType(str(raw.get("problemType") or "PROGRAMMING"))
        except ValueError:
            ptype = ProblemType.PROGRAMMING
        return Submission(
            id=str(raw.get("id") or ""),
            problem_set_problem_id=str(raw.get("problemSetProblemId") or ""),
            problem_type=ptype,
            status=str(raw.get("status") or ""),
            score=raw.get("score"),
            compiler=str(raw.get("compiler") or ""),
            time_sec=_as_float(raw.get("time")),
            memory_bytes=_as_int(raw.get("memory")),
            submitted_at=_local_time(str(raw.get("submitAt") or "")),
            judged_at=_local_time(str(raw.get("judgeAt") or "")),
            is_preview=bool(raw.get("previewSubmission")),
        )

    def get_submission_detail(
        self,
        submission_id: str,
        custom_test: bool = False,
    ) -> JudgeResult:
        """Judge detail; ``custom_test=True`` reads the online-debug result."""
        params = {"custom_test_data_submission": "true"} if custom_test else None
        payload = self._get(f"/api/submissions/{submission_id}", params=params)
        return parse_judge_detail(payload, submission_id)

    # ------------------------------------------------------------ submission
    def submit_program(
        self,
        exam_id: str,
        problem_id: str,
        code: str,
        compiler: str = DEFAULT_COMPILER,
        problem_type: ProblemType = ProblemType.PROGRAMMING,
        test_input: str | None = None,
    ) -> str:
        """Submit a program; when ``test_input`` is given it becomes an online debug run.

        Returns the submission id. Online debug uses the same endpoint with an
        extra ``customTestData`` block and does not affect the score.
        """
        detail_key = "programmingSubmissionDetail"
        if problem_type == ProblemType.CODE_COMPLETION:
            detail_key = "codeCompletionSubmissionDetail"
        detail: dict[str, Any] = {
            "problemId": "0",
            "problemSetProblemId": problem_id,
            detail_key: {"program": code, "compiler": compiler},
        }
        if test_input is not None:
            content = test_input if test_input.endswith("\n") else f"{test_input}\n"
            detail["customTestData"] = {"hasCustomTestData": True, "content": content}
        body = {"problemType": problem_type.value, "details": [detail]}
        data = self._request("POST", f"/api/exams/{exam_id}/exam-submissions", json=body)
        submission_id = self._extract_submission_id(data)
        if not submission_id:
            raise PtaError("提交成功但未返回 submissionId")
        return submission_id

    def submit_answers(
        self,
        exam_id: str,
        problem_type: ProblemType,
        answers: dict[str, dict[str, Any]],
    ) -> None:
        """Objective questions are upserted as a whole set per problem type."""
        from app.core.pta.models import DETAIL_KEYS

        detail_key = DETAIL_KEYS.get(problem_type)
        if not detail_key:
            raise PtaError(f"不支持的题型：{problem_type.value}")
        details = [
            {"problemId": "0", "problemSetProblemId": pid, detail_key: payload}
            for pid, payload in answers.items()
        ]
        if not details:
            raise PtaError("没有可提交的答案")
        body = {"problemType": problem_type.value, "details": details}
        self._request("POST", f"/api/exams/{exam_id}/exam-submissions", json=body)

    def end_exam(self, exam_id: str) -> None:
        """Hand in the exam (irreversible for objective questions)."""
        self._request("PUT", f"/api/exams/{exam_id}/end")

    @staticmethod
    def _extract_submission_id(data: Any) -> str:
        if not isinstance(data, dict):
            return ""
        for key in ("submissionId", "submission_id"):
            if data.get(key):
                return str(data[key])
        payload = data.get("data", data)
        if isinstance(payload, dict):
            for key in ("id", "submissionId", "submission_id"):
                if payload.get(key):
                    return str(payload[key])
            first = payload.get("submissions")
            if isinstance(first, list) and first and isinstance(first[0], dict):
                return str(first[0].get("id") or first[0].get("submissionId") or "")
        return ""


# --- local cache helpers ----------------------------------------------------
class ProblemStore:
    """SQLite cache for problem sets and problems (schema in app.infra.db)."""

    @staticmethod
    def save_problem_set(item: ProblemSet) -> None:
        from app.infra.db import connect

        with connect() as conn:
            conn.execute(
                """
                INSERT INTO problem_sets
                    (id, title, exam_id, kind, status, time_type, start_at, end_at,
                     organization, owner, scoring_rule, permission, compilers_json,
                     enable_custom_test, total_problems, total_score, exam_ended, manageable)
                VALUES (:id, :title, :exam_id, :kind, :status, :time_type, :start_at, :end_at,
                        :organization, :owner, :scoring_rule, :permission, :compilers_json,
                        :enable_custom_test, :total_problems, :total_score, :exam_ended, :manageable)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title, exam_id=excluded.exam_id, kind=excluded.kind,
                    status=excluded.status, time_type=excluded.time_type,
                    start_at=excluded.start_at, end_at=excluded.end_at,
                    organization=excluded.organization, owner=excluded.owner,
                    scoring_rule=excluded.scoring_rule, permission=excluded.permission,
                    compilers_json=excluded.compilers_json,
                    enable_custom_test=excluded.enable_custom_test,
                    total_problems=excluded.total_problems, total_score=excluded.total_score,
                    exam_ended=excluded.exam_ended, manageable=excluded.manageable,
                    cached_at=datetime('now')
                """,
                {
                    "id": item.id, "title": item.title, "exam_id": item.exam_id,
                    "kind": item.kind, "status": item.status, "time_type": item.time_type,
                    "start_at": item.start_at, "end_at": item.end_at,
                    "organization": item.organization, "owner": item.owner,
                    "scoring_rule": item.scoring_rule, "permission": item.permission,
                    "compilers_json": json.dumps(item.compilers, ensure_ascii=False),
                    "enable_custom_test": 1 if item.enable_custom_test else 0,
                    "total_problems": item.total_problems, "total_score": item.total_score,
                    "exam_ended": 1 if item.exam_ended else 0,
                    "manageable": 1 if item.manageable else 0,
                },
            )

    @staticmethod
    def load_problem_sets() -> list[ProblemSet]:
        from app.infra.db import connect

        with connect() as conn:
            rows = conn.execute("SELECT * FROM problem_sets ORDER BY cached_at DESC").fetchall()
        result: list[ProblemSet] = []
        for row in rows:
            try:
                compilers = json.loads(row["compilers_json"] or "[]")
            except (ValueError, sqlite3.Error, TypeError):
                compilers = []
            result.append(ProblemSet(
                id=row["id"], title=row["title"] or "", exam_id=row["exam_id"],
                kind=row["kind"] or "", status=row["status"] or "",
                time_type=row["time_type"] or "", start_at=row["start_at"], end_at=row["end_at"],
                organization=row["organization"] or "", owner=row["owner"] or "",
                scoring_rule=row["scoring_rule"] or "", permission=int(row["permission"] or 0),
                compilers=list(compilers), enable_custom_test=bool(row["enable_custom_test"]),
                total_problems=int(row["total_problems"] or 0),
                total_score=float(row["total_score"] or 0),
                exam_ended=bool(row["exam_ended"]), manageable=bool(row["manageable"]),
            ))
        return result

    @staticmethod
    def save_problems(problems: list[Problem]) -> None:
        from app.infra.db import connect

        if not problems:
            return
        with connect() as conn:
            conn.executemany(
                """
                INSERT INTO problems
                    (id, problem_set_id, problem_type, label, title, content, score, difficulty,
                     accept_count, submit_count, order_index, compiler, problem_status,
                     samples_json, time_limit_ms, memory_limit_kb, code_size_limit_kb,
                     author, organization, cached_at)
                VALUES
                    (:id, :problem_set_id, :problem_type, :label, :title, :content, :score, :difficulty,
                     :accept_count, :submit_count, :order_index, :compiler, :problem_status,
                     :samples_json, :time_limit_ms, :memory_limit_kb, :code_size_limit_kb,
                     :author, :organization, datetime('now'))
                ON CONFLICT(id) DO UPDATE SET
                    problem_set_id=excluded.problem_set_id, problem_type=excluded.problem_type,
                    label=excluded.label, title=excluded.title, content=excluded.content,
                    score=excluded.score, difficulty=excluded.difficulty,
                    accept_count=excluded.accept_count, submit_count=excluded.submit_count,
                    order_index=excluded.order_index, compiler=excluded.compiler,
                    problem_status=excluded.problem_status, samples_json=excluded.samples_json,
                    time_limit_ms=excluded.time_limit_ms, memory_limit_kb=excluded.memory_limit_kb,
                    code_size_limit_kb=excluded.code_size_limit_kb,
                    author=excluded.author, organization=excluded.organization,
                    cached_at=datetime('now')
                """,
                [
                    {
                        "id": p.id, "problem_set_id": p.problem_set_id,
                        "problem_type": p.problem_type.value, "label": p.label,
                        "title": p.title, "content": p.content, "score": p.score,
                        "difficulty": p.difficulty, "accept_count": p.accept_count,
                        "submit_count": p.submit_count, "order_index": p.order_index,
                        "compiler": p.compiler, "problem_status": p.problem_status,
                        "samples_json": json.dumps([s.model_dump() for s in p.samples], ensure_ascii=False),
                        "time_limit_ms": p.time_limit_ms, "memory_limit_kb": p.memory_limit_kb,
                        "code_size_limit_kb": p.code_size_limit_kb,
                        "author": p.author, "organization": p.organization,
                    }
                    for p in problems
                ],
            )

    @staticmethod
    def update_statuses(problem_set_id: str, statuses: dict[str, str]) -> int:
        """Apply the whole-set status map from exam-problem-status."""
        from app.infra.db import connect

        if not statuses:
            return 0
        with connect() as conn:
            conn.executemany(
                "UPDATE problems SET problem_status=? WHERE id=? AND problem_set_id=?",
                [(status, pid, problem_set_id) for pid, status in statuses.items()],
            )
            return conn.total_changes

    @staticmethod
    def load_problems(problem_set_id: str) -> list[Problem]:
        from app.infra.db import connect

        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM problems WHERE problem_set_id=? ORDER BY order_index, id",
                (problem_set_id,),
            ).fetchall()
        result: list[Problem] = []
        for row in rows:
            try:
                samples = [Sample(**s) for s in json.loads(row["samples_json"] or "[]")]
            except (ValueError, sqlite3.Error, TypeError):
                samples = []
            try:
                ptype = ProblemType(row["problem_type"])
            except ValueError:
                ptype = ProblemType.PROGRAMMING
            result.append(Problem(
                id=row["id"], problem_set_id=row["problem_set_id"], problem_type=ptype,
                label=row["label"] or "", title=row["title"] or "", content=row["content"] or "",
                score=float(row["score"] or 0), difficulty=int(row["difficulty"] or 0),
                accept_count=int(row["accept_count"] or 0),
                submit_count=int(row["submit_count"] or 0),
                order_index=int(row["order_index"] or 0),
                compiler=row["compiler"] or "", problem_status=row["problem_status"] or "",
                samples=samples, time_limit_ms=int(row["time_limit_ms"] or 0),
                memory_limit_kb=int(row["memory_limit_kb"] or 0),
                code_size_limit_kb=int(row["code_size_limit_kb"] or 0),
                author=row["author"] or "", organization=row["organization"] or "",
                starred=bool(row["starred"]) if "starred" in row.keys() else False,
                cached_at=row["cached_at"] or "",
            ))
        return result

    @staticmethod
    def toggle_star(problem_id: str) -> bool:
        """Flip the local favourite flag and return the new value."""
        from app.infra.db import connect

        with connect() as conn:
            row = conn.execute(
                "SELECT starred FROM problems WHERE id=?", (problem_id,)
            ).fetchone()
            if row is None:
                return False
            new_value = 0 if row["starred"] else 1
            conn.execute("UPDATE problems SET starred=? WHERE id=?", (new_value, problem_id))
        return bool(new_value)

    @staticmethod
    def set_status(problem_id: str, status: str) -> None:
        """Persist the latest platform status for one problem (after a submission)."""
        from app.infra.db import connect

        with connect() as conn:
            conn.execute(
                "UPDATE problems SET problem_status=? WHERE id=?", (status, problem_id)
            )
