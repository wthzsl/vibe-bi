"""导出报表配置 JSON Schema：供前端编辑器校验与 AI skill 参考。

用法：cd server; python scripts/export_schema.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVER_ROOT.parent
sys.path.insert(0, str(SERVER_ROOT))

from app.schemas.dashboard import DashboardConfig  # noqa: E402

TARGETS = [
    REPO_ROOT / "skill" / "references" / "dashboard.schema.json",
]


def main() -> None:
    schema = DashboardConfig.model_json_schema()
    payload = json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    for target in TARGETS:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding="utf-8")
        print(f"written: {target}")


if __name__ == "__main__":
    main()
