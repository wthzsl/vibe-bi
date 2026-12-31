"""审计日志按需查询与统计：筛选、分页、聚合口径。"""

from datetime import datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models import AuditLog, Dashboard, QueryLog, ReportEvent


def _h(user) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def _seed(db: AsyncSession, admin, alice, bob) -> None:
    rows = [
        (
            "dashboard.update_status",
            alice.id,
            "report_a",
            "status=active",
            datetime(2026, 12, 1, 10),
        ),
        ("dashboard.save_version", alice.id, "report_a", "version=2", datetime(2026, 12, 1, 11)),
        (
            "user.update_roles",
            admin.id,
            str(bob.id),
            "viewer",
            datetime(2026, 12, 2, 9),
        ),
        ("login.failed", None, "ghost", None, datetime(2026, 12, 2, 20)),
        ("login", bob.id, "bob", None, datetime(2026, 12, 3, 8)),
        ("token.create", bob.id, "1", "name=示例令牌", datetime(2026, 12, 3, 12)),
    ]
    for action, user_id, target, detail, created_at in rows:
        db.add(
            AuditLog(
                action=action, user_id=user_id, target=target, detail=detail, created_at=created_at
            )
        )
    await db.commit()


async def test_audit_query_pagination_and_order(client: AsyncClient, make_user, db_session) -> None:
    admin = await make_user("admin_q", "admin")
    alice = await make_user("alice_q", "developer")
    bob = await make_user("bob_q", "viewer")
    await _seed(db_session, admin, alice, bob)

    resp = await client.get("/api/admin/audit?limit=2&offset=1", headers=_h(admin))
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 6
    assert [item["action"] for item in body["items"]] == ["login", "login.failed"]


async def test_audit_query_filters(client: AsyncClient, make_user, db_session) -> None:
    admin = await make_user("admin_q2", "admin")
    alice = await make_user("alice_q2", "developer")
    bob = await make_user("bob_q2", "viewer")
    await _seed(db_session, admin, alice, bob)

    by_category = await client.get("/api/admin/audit?category=report", headers=_h(admin))
    assert by_category.json()["total"] == 2
    assert {item["action"] for item in by_category.json()["items"]} == {
        "dashboard.update_status",
        "dashboard.save_version",
    }

    by_login = await client.get("/api/admin/audit?category=login", headers=_h(admin))
    assert by_login.json()["total"] == 2

    by_user = await client.get(f"/api/admin/audit?user_id={alice.id}", headers=_h(admin))
    assert by_user.json()["total"] == 2

    by_target = await client.get("/api/admin/audit?target=report_a", headers=_h(admin))
    assert by_target.json()["total"] == 2

    by_keyword = await client.get("/api/admin/audit?q=%E7%A4%BA%E4%BE%8B", headers=_h(admin))
    assert by_keyword.json()["total"] == 1
    assert by_keyword.json()["items"][0]["action"] == "token.create"

    in_range = await client.get(
        "/api/admin/audit?start=2026-12-02T00:00:00Z&end=2026-12-03T00:00:00Z", headers=_h(admin)
    )
    assert in_range.json()["total"] == 2
    assert {item["action"] for item in in_range.json()["items"]} == {
        "user.update_roles",
        "login.failed",
    }


async def test_audit_query_rejects_bad_params(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin_q3", "admin")
    bad_category = await client.get("/api/admin/audit?category=nope", headers=_h(admin))
    assert bad_category.status_code == 400
    bad_time = await client.get("/api/admin/audit?start=not-a-time", headers=_h(admin))
    assert bad_time.status_code == 400


async def test_audit_stats(client: AsyncClient, make_user, db_session) -> None:
    admin = await make_user("admin_q4", "admin")
    alice = await make_user("alice_q4", "developer")
    bob = await make_user("bob_q4", "viewer")
    await _seed(db_session, admin, alice, bob)

    resp = await client.get("/api/admin/audit/stats", headers=_h(admin))
    assert resp.status_code == 200
    stats = resp.json()
    assert stats["total"] == 6
    assert {item["category"]: item["count"] for item in stats["by_category"]} == {
        "report": 2,
        "account": 1,
        "login": 2,
        "token": 1,
    }
    assert stats["top_actions"][0]["count"] == 1
    users = {(item["user_id"], item["name"]): item["count"] for item in stats["by_user"]}
    assert users[(alice.id, "alice_q4")] == 2
    assert users[(None, "系统")] == 1
    assert stats["by_day"] == [
        {"date": "2026-12-01", "count": 2},
        {"date": "2026-12-02", "count": 2},
        {"date": "2026-12-03", "count": 2},
    ]

    filtered = await client.get(
        "/api/admin/audit/stats?category=report&user_id=" + str(alice.id), headers=_h(admin)
    )
    assert filtered.json()["total"] == 2
    assert filtered.json()["by_day"] == [{"date": "2026-12-01", "count": 2}]


async def test_viewer_cannot_read_audit_stats(client: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer_stats", "viewer")
    resp = await client.get("/api/admin/audit/stats", headers=_h(viewer))
    assert resp.status_code == 403


async def test_audit_stats_kpis_usage_and_ranking(
    client: AsyncClient, make_user, db_session
) -> None:
    admin = await make_user("admin_kpi", "admin")
    alice = await make_user("alice_kpi", "developer")
    bob = await make_user("bob_kpi", "viewer")
    db_session.add_all(
        [
            Dashboard(report_key="report_a", name="示例报表甲"),
            Dashboard(report_key="report_b", name="示例报表乙"),
        ]
    )
    events = [
        (alice.id, "report_a", "portal", datetime(2026, 12, 6, 9)),
        (bob.id, "report_a", "portal", datetime(2026, 12, 6, 10)),
        (None, "report_b", "share", datetime(2026, 12, 7, 9)),
        (alice.id, "report_b", "portal", datetime(2026, 12, 8, 9)),
        # 上一等长周期（11-28 ~ 12-05）
        (alice.id, "report_a", "portal", datetime(2026, 12, 1, 9)),
    ]
    for user_id, report_key, source, created_at in events:
        db_session.add(
            ReportEvent(
                user_id=user_id,
                report_key=report_key,
                event_type="open",
                source=source,
                created_at=created_at,
            )
        )
    for user_id, report_key, created_at in [
        (alice.id, "report_a", datetime(2026, 12, 6, 9)),
        (bob.id, "report_b", datetime(2026, 12, 6, 10)),
        (alice.id, "report_a", datetime(2026, 12, 1, 9)),
    ]:
        db_session.add(
            QueryLog(
                user_id=user_id,
                report_id=report_key,
                query_id="q_a",
                sql_text="select 1",
                created_at=created_at,
            )
        )
    rows = [
        ("login.failed", None, "ghost", None, datetime(2026, 12, 6, 8)),
        ("login.failed", None, "ghost2", None, datetime(2026, 12, 6, 8)),
        ("login", alice.id, "alice", None, datetime(2026, 12, 1, 8)),
        ("dev.query", alice.id, "live_sql", "{}", datetime(2026, 12, 7, 11)),
        ("workspace.write_file", alice.id, "report_a", "{}", datetime(2026, 12, 8, 11)),
        ("dashboard.save_version", alice.id, "report_a", "version=2", datetime(2026, 12, 7, 9)),
        ("ai_model.update", admin.id, "local_qwen", "{}", datetime(2026, 12, 7, 12)),
    ]
    for action, user_id, target, detail, created_at in rows:
        db_session.add(
            AuditLog(
                action=action, user_id=user_id, target=target, detail=detail, created_at=created_at
            )
        )
    await db_session.commit()

    start, end = "2026-12-05T00:00:00Z", "2026-12-12T00:00:00Z"
    resp = await client.get(f"/api/admin/audit/stats?start={start}&end={end}", headers=_h(admin))
    assert resp.status_code == 200
    stats = resp.json()

    kpis = stats["kpis"]
    assert kpis["active_reports"] == {"value": 2, "previous": 1}
    assert kpis["report_opens"] == {"value": 4, "previous": 1}
    assert kpis["report_queries"] == {"value": 2, "previous": 1}
    assert kpis["active_users"] == {"value": 3, "previous": 1}
    assert kpis["login_failures"] == {"value": 2, "previous": 0}
    assert kpis["daily_avg_visits"] == {"value": 0.6, "previous": 0.1}
    assert kpis["online_users"]["previous"] is None
    assert isinstance(kpis["online_users"]["value"], int)

    assert stats["usage_by_day"] == [
        {"date": "2026-12-06", "opens": 2, "dev": 0},
        {"date": "2026-12-07", "opens": 1, "dev": 1},
        {"date": "2026-12-08", "opens": 1, "dev": 1},
    ]
    assert {item["action"] for item in stats["top_actions"]} == {
        "dashboard.save_version",
        "ai_model.update",
        "login.failed",
    }
    assert {item["action"] for item in stats["top_dev_actions"]} == {
        "dev.query",
        "workspace.write_file",
    }
    assert {item["report_key"]: (item["name"], item["count"]) for item in stats["top_reports"]} == {
        "report_a": ("示例报表甲", 2),
        "report_b": ("示例报表乙", 2),
    }

    # 全部时间不计算环比
    no_range = await client.get("/api/admin/audit/stats", headers=_h(admin))
    assert no_range.json()["kpis"]["report_opens"] == {"value": 5, "previous": None}

    # 点选类别后，类别分布仍保留其它类别；other 类别可按非已知前缀筛选
    filtered = await client.get(
        f"/api/admin/audit/stats?category=report&start={start}&end={end}", headers=_h(admin)
    )
    assert {item["category"]: item["count"] for item in filtered.json()["by_category"]} == {
        "dev": 2,
        "login": 2,
        "other": 1,
        "report": 1,
    }
    assert filtered.json()["total"] == 1
    other = await client.get("/api/admin/audit?category=other", headers=_h(admin))
    assert other.json()["total"] == 1
    assert other.json()["items"][0]["action"] == "ai_model.update"


async def test_audit_export_csv(client: AsyncClient, make_user, db_session) -> None:
    admin = await make_user("admin_exp", "admin")
    alice = await make_user("alice_exp", "developer")
    bob = await make_user("bob_exp", "viewer")
    await _seed(db_session, admin, alice, bob)

    resp = await client.get("/api/admin/audit/export?category=report", headers=_h(admin))
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    assert 'filename="audit_logs.csv"' in resp.headers["content-disposition"]
    assert resp.content.startswith(b"\xef\xbb\xbf")
    lines = resp.content.decode("utf-8-sig").strip().splitlines()
    assert lines[0] == "时间,操作人ID,动作,对象,详情"
    assert len(lines) == 3
    assert "dashboard.save_version" in lines[1]
    assert "dashboard.update_status" in lines[2]

    viewer = await make_user("viewer_exp", "viewer")
    denied = await client.get("/api/admin/audit/export", headers=_h(viewer))
    assert denied.status_code == 403
