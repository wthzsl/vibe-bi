"""一次性数据修复：把历史遗留的 production/draft 状态归一为 active。

背景：11-02 12:02 启动的旧后端进程（状态重构之前的代码）在 11-03 发布时又写回了
`production`，而 alembic 已处于 e5f6a7b8c9d0（draft/production 合并为 active）。
新代码的取数闸门只放行 status=active，遗留值会让报表被判定为"不存在"。
"""

import sqlite3

LEGACY = ("production", "draft")

conn = sqlite3.connect("vibe_bi.db")
try:
    rows = conn.execute("SELECT report_key, status, current_version_id FROM dashboards").fetchall()
    print("before:", rows)
    bad = [r for r in rows if r[1] in LEGACY]
    if bad:
        conn.execute("UPDATE dashboards SET status='active' WHERE status IN ('production','draft')")
        conn.commit()
    print("fixed:", [r[0] for r in bad])
    print(
        "after:",
        conn.execute("SELECT report_key, status, current_version_id FROM dashboards").fetchall(),
    )
finally:
    conn.close()
