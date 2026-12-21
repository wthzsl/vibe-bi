"""收藏接口：每人一份常用清单，按可见性过滤，幂等增删。"""

from httpx import AsyncClient

from app.core.security import create_access_token

CONFIG = {
    "name": "销售报表",
    "models": ["ads.ads_sales"],
    "queries": {"q_sales": {"sql": "SELECT dept_id FROM ads.ads_sales", "params": []}},
}


def _h(user) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def _publish(client: AsyncClient, owner, key: str = "sales") -> None:
    created = await client.post(
        "/api/dashboards",
        json={"report_key": key, "name": "销售报表", "config": CONFIG},
        headers=_h(owner),
    )
    assert created.status_code == 201
    await client.patch(
        f"/api/dashboards/{key}/status", json={"status": "active"}, headers=_h(owner)
    )
    granted = await client.put(
        f"/api/dashboards/{key}/visibility",
        json={"scope": "all", "targets": []},
        headers=_h(owner),
    )
    assert granted.status_code == 200


async def _listed(client: AsyncClient, user) -> list[dict]:
    resp = await client.get("/api/dashboards", headers=_h(user))
    assert resp.status_code == 200
    return resp.json()


async def test_favorite_roundtrip_is_idempotent(client: AsyncClient, make_user) -> None:
    owner = await make_user("author_fav", "developer")
    viewer = await make_user("viewer_fav", "viewer")
    await _publish(client, owner)

    listed = await _listed(client, viewer)
    assert [item["is_favorite"] for item in listed] == [False]

    assert (
        await client.put("/api/dashboards/sales/favorite", headers=_h(viewer))
    ).status_code == 204
    assert (
        await client.put("/api/dashboards/sales/favorite", headers=_h(viewer))
    ).status_code == 204
    assert [item["is_favorite"] for item in await _listed(client, viewer)] == [True]

    assert (
        await client.delete("/api/dashboards/sales/favorite", headers=_h(viewer))
    ).status_code == 204
    assert (
        await client.delete("/api/dashboards/sales/favorite", headers=_h(viewer))
    ).status_code == 204
    assert [item["is_favorite"] for item in await _listed(client, viewer)] == [False]


async def test_favorites_are_per_user(client: AsyncClient, make_user) -> None:
    owner = await make_user("author_fav2", "developer")
    first = await make_user("viewer_fav2a", "viewer")
    second = await make_user("viewer_fav2b", "viewer")
    await _publish(client, owner, key="sales2")

    await client.put("/api/dashboards/sales2/favorite", headers=_h(first))

    assert [item["is_favorite"] for item in await _listed(client, first)] == [True]
    assert [item["is_favorite"] for item in await _listed(client, second)] == [False]


async def test_cannot_favorite_invisible_report(client: AsyncClient, make_user) -> None:
    owner = await make_user("author_fav3", "developer")
    viewer = await make_user("viewer_fav3", "viewer")
    await _publish(client, owner, key="sales3")
    denied = await client.put(
        "/api/dashboards/sales3/visibility",
        json={"scope": "restricted", "targets": []},
        headers=_h(owner),
    )
    assert denied.status_code == 200

    resp = await client.put("/api/dashboards/sales3/favorite", headers=_h(viewer))
    assert resp.status_code == 403
    assert await _listed(client, viewer) == []


async def test_favorite_unknown_report_returns_404(client: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer_fav4", "viewer")
    resp = await client.put("/api/dashboards/no_such_report/favorite", headers=_h(viewer))
    assert resp.status_code == 404


async def test_offline_report_drops_out_of_catalog_but_favorite_can_be_removed(
    client: AsyncClient, make_user
) -> None:
    owner = await make_user("author_fav5", "developer")
    viewer = await make_user("viewer_fav5", "viewer")
    await _publish(client, owner, key="sales5")
    await client.put("/api/dashboards/sales5/favorite", headers=_h(viewer))
    assert len(await _listed(client, viewer)) == 1

    await client.patch(
        "/api/dashboards/sales5/status", json={"status": "offline"}, headers=_h(owner)
    )
    assert await _listed(client, viewer) == []
    removed = await client.delete("/api/dashboards/sales5/favorite", headers=_h(viewer))
    assert removed.status_code == 204
