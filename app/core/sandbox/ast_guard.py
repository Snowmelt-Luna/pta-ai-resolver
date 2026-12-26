"""AST static security audit for LLM-generated Python code."""

from __future__ import annotations

import ast

FORBIDDEN_MODULES = frozenset({
    "os", "subprocess", "socket", "ctypes", "importlib", "shutil",
    "pathlib", "multiprocessing", "pickle", "marshal", "code",
    "win32api", "win32process", "win32job", "ftplib", "http",
    "urllib", "requests", "httpx", "tempfile", "signal", "atexit",
})

FORBIDDEN_CALLS = frozenset({
    "eval", "exec", "compile", "__import__", "open", "breakpoint",
    "globals", "locals", "vars", "getattr", "setattr", "delattr",
})


class SecurityViolationError(Exception):
    """Raised when generated code contains disallowed constructs."""


def audit(code: str) -> None:
    """Validate Python source with AST before sandbox execution."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise SecurityViolationError(f"语法错误: {exc}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_MODULES:
                    raise SecurityViolationError(f"禁用模块导入: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in FORBIDDEN_MODULES:
                raise SecurityViolationError(f"禁用模块导入: {node.module}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in FORBIDDEN_CALLS:
                raise SecurityViolationError(f"禁用函数调用: {node.func.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                raise SecurityViolationError(f"禁用魔法属性访问: {node.attr}")
