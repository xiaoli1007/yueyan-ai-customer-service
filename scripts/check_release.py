"""发布前静态检查（CI 用，仅标准库）。

检查：强制文件存在、敏感文件未被 git 跟踪、常见密钥/本机绝对路径泄漏。
用法：python scripts/check_release.py
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED = (
    "README.md", "README.en.md", "LICENSE", "SECURITY.md", "CHANGELOG.md",
    "CONTRIBUTING.md", ".env.example", ".gitignore", ".dockerignore", "Dockerfile",
    "server.py", "app/api.py", "app/auth.py", "app/config.py", "app/chat.py",
    "static/login.html", "static/assets/login.js", ".github/workflows/ci.yml",
)
SKIP_DIRS = {".git", "data", "__pycache__", "node_modules", ".venv", "venv", "docs", "research", "eval", "tests"}
TEXT_EXT = {".py", ".js", ".mjs", ".html", ".css", ".md", ".yml", ".yaml", ".json", ".txt", ".example", ".bat", ".toml", ".ini"}
SECRET_PATTERNS = (
    ("DeepSeek/OpenAI style key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{25,}")),
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)
LOCAL_PATH = re.compile(r"[A-Za-z]:\\\\?(?:DSH工作区|Users\\\\?[^\\/\s]+)")


def git(*args: str) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return ""


def main() -> int:
    problems: list[str] = []
    for rel in REQUIRED:
        if not (ROOT / rel).is_file():
            problems.append(f"缺少必需文件：{rel}")

    tracked = set(git("ls-files").splitlines())
    for rel in tracked:
        if rel == ".env" or rel.startswith("data/") or rel.endswith(".db") or rel.endswith(".sqlite"):
            problems.append(f"敏感/运行时文件被版本控制跟踪：{rel}")
        if rel == "knowledge/learned_pending.md":
            problems.append("待审核知识文件被跟踪：knowledge/learned_pending.md")

    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        try:
            rel_parts = path.relative_to(ROOT).parts
        except ValueError:
            continue
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if path.name == ".env" or path.suffix.lower() not in TEXT_EXT or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = path.relative_to(ROOT).as_posix()
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                problems.append(f"{rel}: 疑似 {label} 泄漏")
        if LOCAL_PATH.search(text) and rel not in ("tests/browser_e2e.mjs",):
            problems.append(f"{rel}: 出现本机绝对路径，请改为相对路径/占位符")

    if problems:
        print("RELEASE CHECK FAILED:")
        for item in problems:
            print("  - " + item)
        return 1
    print(f"RELEASE CHECK OK: required files={len(REQUIRED)}, tracked={len(tracked)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
