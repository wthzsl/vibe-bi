"""把云端工作区（本地）的 asset.json + index.html 发布为线上版本。

等价于 MCP 工具链 save_version + publish，只是走 HTTP，便于人工核对。
用法：cd server && .venv\\Scripts\\python scripts\\publish_workspace.py <report_key> [note]
"""

import json
import sys
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
SERVER_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    report_key = sys.argv[1] if len(sys.argv) > 1 else "cloud_demo"
    note = sys.argv[2] if len(sys.argv) > 2 else "发布本地工作区版本"

    ws = SERVER_ROOT / "data" / "workspace" / report_key
    manifest = Path(ws / "asset.json").read_text(encoding="utf-8")
    html = Path(ws / "index.html").read_text(encoding="utf-8")

    with httpx.Client(timeout=60) as client:
        token = client.post(f"{BASE}/api/auth/login", json={"username": "dev-admin"}).json()[
            "access_token"
        ]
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

        resp = client.post(f"{BASE}/api/dashboards/{report_key}/publish", json={}, headers=headers)
        ok = resp.status_code < 400
        body = resp.json() if ok else resp.text[:600]
        if ok:
            body = {"status": body["status"], "version": body["current_version"]["version"]}
        print("publish:", resp.status_code, body)

        versions = client.get(
            f"{BASE}/api/dashboards/{report_key}/versions", headers=headers
        ).json()
        print("versions after prune:", [(v["version"], v["id"]) for v in versions])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
