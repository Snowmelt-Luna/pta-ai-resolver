"""PTA compiler catalogue (taken from the platform's own ``ptaCompiler`` constant).

``GET /api/problem-sets/{psid}/exams`` returns the subset enabled for a given
problem set in ``problemSet.problemSetConfig.compilers``; this module maps each
compiler code to its human-readable label, source extension and language name so
the UI and the AI prompt layer can work with any of the 36 codes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Compiler:
    code: str
    language: str          # display language, e.g. "C", "C++", "Go"
    tool: str              # toolchain name, e.g. "gcc", "g++", "go"
    ext: str               # source file extension without dot
    compiled: bool         # True for compiled languages

    @property
    def label(self) -> str:
        return f"{self.language} ({self.tool})"

    @property
    def prompt_name(self) -> str:
        """Language name used inside AI prompts."""
        return self.language


# Codes and toolchain names mirror the platform; extensions match PTA's judge.
COMPILERS: dict[str, Compiler] = {
    "GCC": Compiler("GCC", "C", "gcc", "c", True),
    "GXX": Compiler("GXX", "C++", "g++", "cpp", True),
    "CLANG": Compiler("CLANG", "C", "clang", "c", True),
    "CLANGXX": Compiler("CLANGXX", "C++", "clang++", "cpp", True),
    "JAVAC": Compiler("JAVAC", "Java", "javac", "java", True),
    "PYTHON2": Compiler("PYTHON2", "Python 2", "python2", "py", False),
    "PYTHON3": Compiler("PYTHON3", "Python 3", "python3", "py", False),
    "PYPY3": Compiler("PYPY3", "Python 3", "pypy3", "py", False),
    "RUBY": Compiler("RUBY", "Ruby", "ruby", "rb", False),
    "BASH": Compiler("BASH", "Bash", "bash", "sh", False),
    "CAT": Compiler("CAT", "Cat", "cat", "txt", False),
    "CLISP": Compiler("CLISP", "Common Lisp", "clisp", "lisp", False),
    "FPC": Compiler("FPC", "Pascal", "fpc", "pas", True),
    "GO": Compiler("GO", "Go", "go", "go", True),
    "GHC": Compiler("GHC", "Haskell", "ghc", "hs", True),
    "LUA": Compiler("LUA", "Lua", "lua", "lua", False),
    "LUAJIT": Compiler("LUAJIT", "Lua", "luajit", "lua", False),
    "MCS": Compiler("MCS", "C#", "mcs", "cs", True),
    "NODE": Compiler("NODE", "JavaScript", "node", "js", False),
    "OCAMLC": Compiler("OCAMLC", "OCaml", "ocamlc", "ml", True),
    "PHP": Compiler("PHP", "PHP", "php", "php", False),
    "PERL": Compiler("PERL", "Perl", "perl", "pl", False),
    "AWK": Compiler("AWK", "Awk", "awk", "awk", False),
    "DMD": Compiler("DMD", "D", "dmd", "d", True),
    "RKT": Compiler("RKT", "Racket", "racket", "rkt", False),
    "VALAC": Compiler("VALAC", "Vala", "valac", "vala", True),
    "VBNC": Compiler("VBNC", "Visual Basic", "vbnc", "vb", True),
    "KOTLIN": Compiler("KOTLIN", "Kotlin", "kotlinc", "kt", True),
    "SWIFT": Compiler("SWIFT", "Swift", "swiftc", "swift", True),
    "OBJC": Compiler("OBJC", "Objective-C", "gcc", "m", True),
    "FORTRAN": Compiler("FORTRAN", "Fortran", "gfortran", "f90", True),
    "OCTAVE": Compiler("OCTAVE", "Octave", "octave", "m", False),
    "RLANG": Compiler("RLANG", "R", "Rscript", "r", False),
    "ASM": Compiler("ASM", "Assembly", "gcc", "s", True),
    "RUST": Compiler("RUST", "Rust", "rustc", "rs", True),
    "SCALA": Compiler("SCALA", "Scala", "scalac", "scala", True),
}

DEFAULT_COMPILER = "PYTHON3"

# Compiler preference when the problem or user has not chosen one yet.
_PREFERRED_ORDER = [
    "PYTHON3", "GXX", "GCC", "JAVAC", "GO", "CLANGXX", "CLANG",
    "NODE", "RUST", "KOTLIN", "PYTHON2", "PYPY3", "SWIFT",
]


def get_compiler(code: str) -> Compiler:
    """Look up a compiler, falling back to a synthetic entry for unknown codes."""
    code = (code or "").upper()
    return COMPILERS.get(code) or Compiler(code or "UNKNOWN", code or "Unknown", code.lower(), "txt", True)


def label(code: str) -> str:
    return get_compiler(code).label


def is_compiled(code: str) -> bool:
    return get_compiler(code).compiled


def sort_codes(codes: list[str]) -> list[str]:
    """Order compiler codes with the most common choices first, then alphabetically."""
    known = [c for c in codes if c in COMPILERS]
    unknown = [c for c in codes if c not in COMPILERS]
    order = {code: i for i, code in enumerate(_PREFERRED_ORDER)}
    known.sort(key=lambda c: (order.get(c, 100), c))
    unknown.sort()
    return known + unknown


def pick_default(codes: list[str], preferred: str = "") -> str:
    """Choose a default compiler from the set allowed by a problem set."""
    codes = [c.upper() for c in codes]
    if preferred and preferred.upper() in codes:
        return preferred.upper()
    for candidate in _PREFERRED_ORDER:
        if candidate in codes:
            return candidate
    return codes[0] if codes else DEFAULT_COMPILER


def normalize(code: str) -> str:
    """Accept legacy/alias spellings and return a platform compiler code."""
    text = (code or "").upper()
    aliases = {
        "G++": "GXX", "CPP": "GXX", "C++": "GXX",
        "C": "GCC", "PY": "PYTHON3", "PY3": "PYTHON3", "PYTHON": "PYTHON3",
        "JAVA": "JAVAC", "JS": "NODE", "JAVASCRIPT": "NODE",
        "NO_COMPILER": "", "": "",
    }
    return aliases.get(text, text)
