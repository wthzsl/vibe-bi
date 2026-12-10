"""报表配置读取：生产库已上线版本优先，本地文件兜底（开发/预览）。

查询网关只认这个抽象，SQL 永远不来自浏览器。
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Dashboard, DashboardVersion


class DashboardNotFoundError(Exception):
    pass


class DashboardStore:
    """报表配置读取接口：返回 DashboardConfig 字典。

    viewer_id / viewer_roles 只用于「已下线报表」的预览判定；已上线版本与分享链接忽略。
    """

    async def load(
        self,
        report_id: str,
        *,
        viewer_id: int | None = None,
        viewer_roles: set[str] | frozenset[str] = frozenset(),
    ) -> dict:  # pragma: no cover - 抽象方法
        raise NotImplementedError

    def list_ids(self) -> list[str]:  # pragma: no cover - 抽象方法
        raise NotImplementedError


class FileDashboardStore(DashboardStore):
    """本地文件：reports/<report_id>/asset.json（回退旧 dashboard.json），供离线开发与预览使用。"""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, report_id: str) -> Path:
        if not report_id or "/" in report_id or "\\" in report_id or ".." in report_id:
            raise DashboardNotFoundError(report_id)
        directory = self.root / report_id
        asset = directory / "asset.json"
        if asset.exists():
            return asset
        return directory / "dashboard.json"

    def read(self, report_id: str) -> dict:
        path = self._path(report_id)
        if not path.exists():
            raise DashboardNotFoundError(report_id)
        return json.loads(path.read_text(encoding="utf-8"))

    async def load(
        self,
        report_id: str,
        *,
        viewer_id: int | None = None,
        viewer_roles: set[str] | frozenset[str] = frozenset(),
    ) -> dict:
        return self.read(report_id)

    def list_ids(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(
            p.name
            for p in self.root.iterdir()
            if (p / "asset.json").exists() or (p / "dashboard.json").exists()
        )


class PublishedDashboardStore(DashboardStore):
    """数据库：读 dashboards.current_version_id 指向的配置快照。

    已上线对所有人可取数；已下线只允许作者/管理员在平台内预览；归档一律不取。
    """

    def __init__(self, db: AsyncSession, fallback: DashboardStore | None = None) -> None:
        self.db = db
        self.fallback = fallback

    async def load(
        self,
        report_id: str,
        *,
        viewer_id: int | None = None,
        viewer_roles: set[str] | frozenset[str] = frozenset(),
    ) -> dict:
        dashboard = await self.db.scalar(select(Dashboard).where(Dashboard.report_key == report_id))
        if dashboard is not None:
            # 下线后业务用户按“不存在”处理，作者/管理员保留平台内预览
            preview = viewer_id is not None and (
                dashboard.owner_id == viewer_id or "admin" in viewer_roles
            )
            if dashboard.status != "active" and not (dashboard.status == "offline" and preview):
                raise DashboardNotFoundError(report_id)
            version = None
            if dashboard.current_version_id:
                version = await self.db.get(DashboardVersion, dashboard.current_version_id)
            elif preview:
                # 历史数据兜底：没有指针时取最新快照
                version = await self.db.scalar(
                    select(DashboardVersion)
                    .where(DashboardVersion.dashboard_id == dashboard.id)
                    .order_by(DashboardVersion.version.desc())
                    .limit(1)
                )
            if version is not None:
                config = json.loads(version.config_json)
                config["id"] = report_id
                return config
        if self.fallback is not None:
            return await self.fallback.load(report_id)
        raise DashboardNotFoundError(report_id)

    def list_ids(self) -> list[str]:
        return self.fallback.list_ids() if self.fallback is not None else []
