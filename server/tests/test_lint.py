"""后端代码风格门禁：把 ruff lint + format 检查并入 pytest。

任何人跑 `pytest` 就等于跑了 `ruff check` / `ruff format --check`；
不合规直接判红，等价于把代码风格约束变成硬门禁（无需额外 CI）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]
RUFF_CONFIG = SERVER_DIR.parent / "ruff.toml"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", *args, "--config", str(RUFF_CONFIG)],
        cwd=SERVER_DIR,
        capture_output=True,
        text=True,
    )


def test_ruff_lint_clean() -> None:
    """app/ 必须通过 ruff lint。"""
    result = _run("check", "app")
    assert result.returncode == 0, f"ruff check 未通过：\n{result.stdout}\n{result.stderr}"


def test_ruff_format_clean() -> None:
    """app/ 必须已按 ruff format 排版（未排版请先运行 ruff format）。"""
    result = _run("format", "--check", "app")
    assert result.returncode == 0, (
        f"ruff format --check 未通过，请先运行 ruff format：\n{result.stdout}\n{result.stderr}"
    )
