#!/usr/bin/env python3
# ruff: noqa: E402
"""存量 article.number 前导零归一回填。

把历史落库的 number（逗号双写法 DASS-914,DASS-00914 / 过量前导零 DASS-00914）
统一到 numbering.extract_number 归一后的规范主番号（DASS-914），与新写入路径一致。

默认 dry-run：只读扫描并打印将变更的分布，不写库。确认后加 --apply 才执行 UPDATE。
番号归一逻辑复用 services.crawler.numbering.extract_number（单一事实源，不在此重造）。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crawler.config import load_crawler_config
from crawler.db.sqlite import create_sqlite_pool
from services.crawler.numbering import canonicalize_number


def _canonical(number: str) -> str:
    # 存量归一：仅前导零 + FC2 格式统一；多段/带后缀番号原样保留，绝不丢段换前缀。
    return canonicalize_number(number)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Backfill article.number to canonical normalized form")
    p.add_argument("--db-path", type=str, default="", help="SQLite path override (default: CRAWLER_DB_PATH)")
    p.add_argument("--apply", action="store_true", help="Execute UPDATE (default: dry-run, read-only)")
    p.add_argument("--limit-print", type=int, default=40, help="Max sample rows to print in dry-run")
    return p


async def _run(args: argparse.Namespace) -> int:
    db_path = args.db_path.strip() or load_crawler_config().db_path
    pool = await create_sqlite_pool(db_path)
    async with pool.pool.acquire() as conn:
        rows = await conn.fetch("SELECT id, number FROM public.article WHERE number IS NOT NULL AND number <> ''")
        changes: list[tuple[int, str, str]] = []
        for row in rows:
            old = str(row["number"])
            new = _canonical(old)
            if new != old:
                changes.append((int(row["id"]), old, new))

        total = len(rows)
        print(f"扫描 article.number 非空行：{total}")
        print(f"需归一（old != new）：{len(changes)}")
        if not changes:
            print("无需回填。")
            return 0

        print("\n样本（old → new）:")
        for _id, old, new in changes[: args.limit_print]:
            print(f"  #{_id}: {old!r} → {new!r}")
        if len(changes) > args.limit_print:
            print(f"  … 其余 {len(changes) - args.limit_print} 行省略")

        if not args.apply:
            print("\n[dry-run] 未写库。确认无误后加 --apply 执行 UPDATE。")
            return 0

        async with conn.transaction():
            for _id, _old, new in changes:
                await conn.execute("UPDATE public.article SET number=$1, updated_at=now() WHERE id=$2", new, _id)
        print(f"\n[applied] 已更新 {len(changes)} 行。")
        return 0


def main() -> int:
    args = build_parser().parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
