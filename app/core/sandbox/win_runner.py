"""Windows resource-limited sandbox runner for candidate solutions."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

from app.core.pta.models import Sample
from app.core.sandbox.ast_guard import SecurityViolationError, audit
from app.infra.logger import logger

RunStatus = Literal["AC", "WA", "RE", "TLE", "MLE", "SECURITY", "ENV_ERROR"]


class RunResult:
    def __init__(
        self,
        status: RunStatus,
        stdout: str = "",
        stderr: str = "",
        elapsed_ms: float = 0.0,
        detail: str = "",
    ) -> None:
        self.status = status
        self.stdout = stdout
        self.stderr = stderr
        self.elapsed_ms = elapsed_ms
        self.detail = detail

    def __repr__(self) -> str:
        return f"RunResult({self.status}, {self.elapsed_ms:.1f}ms, {self.detail[:80]})"


class SandboxRunner:
    """Runs code in a Win32 Job Object with memory and timeout limits."""

    def __init__(self, timeout_sec: float = 3.0, memory_mb: int = 512) -> None:
        self.timeout_sec = timeout_sec
        self.memory_mb = memory_mb

    def _create_job(self):
        import win32job

        hjob = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(hjob, win32job.JobObjectExtendedLimitInformation)
        flags = (
            win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | win32job.JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK
        )
        info["BasicLimitInformation"]["LimitFlags"] = (
            info["BasicLimitInformation"].get("LimitFlags", 0) | flags
        )
        info["ProcessMemoryLimit"] = self.memory_mb * 1024 * 1024
        win32job.SetInformationJobObject(
            hjob, win32job.JobObjectExtendedLimitInformation, info
        )
        return hjob

    def _assign(self, hjob, pid: int) -> None:
        import win32api
        import win32con
        import win32job

        hproc = win32api.OpenProcess(win32con.PROCESS_ALL_ACCESS, False, pid)
        try:
            win32job.AssignProcessToJobObject(hjob, hproc)
        except Exception as exc:  # noqa: BLE001 - nested job restriction on old Windows
            logger.debug("Job 分配受限（仍由超时与进程树终止保护）: %s", exc)
        finally:
            win32api.CloseHandle(hproc)

    @staticmethod
    def _terminate_tree(hjob, proc: subprocess.Popen) -> None:
        import win32job

        try:
            win32job.TerminateJobObject(hjob, 1)
        except Exception:  # noqa: BLE001
            pass
        if proc.poll() is None:
            proc.kill()
            try:
                proc.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                pass

    def run(
        self,
        code: str,
        stdin: str = "",
        language: str = "PYTHON3",
    ) -> RunResult:
        import win32con

        if language == "PYTHON3":
            try:
                audit(code)
            except SecurityViolationError as exc:
                return RunResult("SECURITY", detail=str(exc))
        elif language not in {"GXX", "NO_COMPILER"}:
            return RunResult("ENV_ERROR", detail=f"暂不支持编译器: {language}")

        workdir = Path(tempfile.mkdtemp(prefix="pta_sandbox_"))
        hjob = None
        proc: subprocess.Popen | None = None
        try:
            if language == "PYTHON3":
                script = workdir / "solution.py"
                script.write_text(code, encoding="utf-8")
                cmd = [sys.executable, "-I", "-S", str(script)]
            else:
                src = workdir / "solution.cpp"
                exe = workdir / "solution.exe"
                src.write_text(code, encoding="utf-8")
                gxx = shutil.which("g++")
                if not gxx:
                    return RunResult("ENV_ERROR", detail="未找到 g++，无法编译 C++ 代码")
                compiled = subprocess.run(
                    [gxx, "-std=c++17", "-O2", str(src), "-o", str(exe)],
                    capture_output=True, timeout=15, text=True,
                    creationflags=win32con.CREATE_NO_WINDOW,
                )
                if compiled.returncode != 0:
                    return RunResult("RE", stderr=compiled.stderr, detail="编译失败")
                cmd = [str(exe)]

            hjob = self._create_job()
            import time
            started = time.perf_counter()
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(workdir),
                text=True,
                encoding="utf-8",
                errors="replace",
                env={"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
                creationflags=win32con.CREATE_NEW_PROCESS_GROUP | win32con.CREATE_NO_WINDOW,
            )
            self._assign(hjob, proc.pid)
            try:
                stdout, stderr = proc.communicate(input=stdin, timeout=self.timeout_sec)
            except subprocess.TimeoutExpired:
                self._terminate_tree(hjob, proc)
                return RunResult("TLE", detail=f"超过 {self.timeout_sec}s 时限")
            elapsed = (time.perf_counter() - started) * 1000

            if proc.returncode != 0:
                if "MemoryError" in stderr or proc.returncode == -1073741819:
                    return RunResult("MLE", stdout=stdout, stderr=stderr, elapsed_ms=elapsed, detail="内存超限或访问违规")
                return RunResult("RE", stdout=stdout, stderr=stderr, elapsed_ms=elapsed,
                                 detail=f"退出码 {proc.returncode}")
            return RunResult("AC", stdout=stdout, stderr=stderr, elapsed_ms=elapsed)
        except Exception as exc:  # noqa: BLE001
            if proc is not None and hjob is not None:
                self._terminate_tree(hjob, proc)
            return RunResult("ENV_ERROR", detail=str(exc))
        finally:
            if hjob is not None:
                import win32api
                win32api.CloseHandle(hjob)
            shutil.rmtree(workdir, ignore_errors=True)

    def run_samples(self, code: str, samples: list[Sample], language: str = "PYTHON3") -> list[RunResult]:
        results: list[RunResult] = []
        for sample in samples:
            result = self.run(code, stdin=sample.input, language=language)
            if result.status == "AC":
                actual = result.stdout.strip()
                expected = sample.output.strip()
                if actual != expected:
                    result.status = "WA"
                    result.detail = f"期望输出={expected!r}，实际输出={actual!r}"
            results.append(result)
        return results
