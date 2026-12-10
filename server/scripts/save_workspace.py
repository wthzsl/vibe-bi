"""把本地云工作区（server/data/workspace/<id>）的 asset.json + index.html 保存为新版本。

等价于 MCP 工具链 write_file + save_version；保存会立即替换当前版本：
已上线的报表直接生效，新报表保存后是下线状态，到门户点「上线」才对业务用户可见。

用法：
  cd server && VIBE_EMPLOYEE_ID=<工号> VIBE_PASSWORD=<密码> \
    .venv\\Scripts\\python scripts\\save_workspace.py <report_key> [note]
"""

import json
import os
import sys
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
SERVER_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    report_key = sys.argv[1] if len(sys.argv) > 1 else "cloud_demo"
    note = sys.argv[2] if len(sys.argv) > 2 else "保存本地工作区版本"

    employee_id = os.environ.get("VIBE_EMPLOYEE_ID")
    password = os.environ.get("VIBE_PASSWORD")
    if not employee_id or not password:
        print("需要环境变量 VIBE_EMPLOYEE_ID / VIBE_PASSWORD")
        return 2

    ws = SERVER_ROOT / "data" / "workspace" / report_key
    manifest = Path(ws / "asset.json").read_text(encoding="utf-8")
    html = Path(ws / "index.html").read_text(encoding="utf-8")

    with httpx.Client(timeout=60) as client:
        token = client.post(
            f"{BASE}/api/auth/login",
            json={"employee_id": employee_id, "password": password},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.put(
            f"{BASE}/api/dashboards/{report_key}/asset",
            json={"manifest": json.loads(manifest), "html": html, "note": note},
            headers=headers,
        )
        ok = resp.status_code < 400
        print("save_version:", resp.status_code, resp.json() if ok else resp.text[:600])
        if not ok:
            return 1

        detail = client.get(f"{BASE}/api/dashboards/{report_key}", headers=headers).json()
        print("status:", detail["status"], "version:", detail["current_version"]["version"])
        if detail["status"] == "active":
            print("已保存并替换线上版本，业务用户立即看到新版本")
        else:
            print("已保存为下线版本；到门户报表目录卡片菜单点「上线」后业务用户可见")

        versions = client.get(
            f"{BASE}/api/dashboards/{report_key}/versions", headers=headers
        ).json()
        print("versions after prune:", [(v["version"], v["id"]) for v in versions])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
