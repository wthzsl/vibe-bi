"""dbt_connector 命令行入口。

用法：
    python -m dbt_connector index --dbt-path <dbt项目目录> --tags ads,dws --out <输出目录>

产物：models.json / whitelist.json / diff.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dbt_connector.indexer import build_models_index, build_whitelist, diff_whitelists
from dbt_connector.parser import parse_manifest


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run_index(dbt_path: Path, tags: list[str], out_dir: Path) -> dict:
    manifest_path = dbt_path / "target" / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"未找到 {manifest_path}：请先在 dbt 项目执行 dbt parse（无需连接数仓）或 dbt run"
        )

    models = parse_manifest(
        manifest_path,
        allowed_tags=tags,
        catalog_path=dbt_path / "target" / "catalog.json",
    )
    source = f"{dbt_path.name}/target/manifest.json"

    models_index = build_models_index(models, source=source)
    whitelist = build_whitelist(models)

    whitelist_path = out_dir / "whitelist.json"
    old_whitelist = None
    if whitelist_path.exists():
        old_whitelist = json.loads(whitelist_path.read_text(encoding="utf-8"))
    diff = diff_whitelists(old_whitelist, whitelist)

    _write_json(out_dir / "models.json", models_index)
    _write_json(whitelist_path, whitelist)
    _write_json(out_dir / "diff.json", diff)

    return {
        "models": len(models),
        "tables": whitelist["table_count"],
        "version": whitelist["version"],
        "has_changes": diff["has_changes"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dbt_connector", description="dbt 连接器")
    sub = parser.add_subparsers(dest="command", required=True)

    index_cmd = sub.add_parser("index", help="解析 dbt manifest 并生成元数据索引/白名单/diff")
    index_cmd.add_argument("--dbt-path", required=True, help="dbt 项目目录")
    index_cmd.add_argument(
        "--tags", default="ads,dws", help="允许的模型标签，逗号分隔（默认 ads,dws）"
    )
    index_cmd.add_argument("--out", default="reports/metadata", help="输出目录")

    args = parser.parse_args(argv)

    if args.command == "index":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]
        try:
            summary = run_index(Path(args.dbt_path), tags, Path(args.out))
        except FileNotFoundError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 1
        print(json.dumps(summary, ensure_ascii=False))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
