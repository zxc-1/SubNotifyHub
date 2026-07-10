#!/usr/bin/env python3
"""自包含只读 dry-run：扫描生产 public.db 的 article.number 归一分布，绝不写库。

内联保守归一逻辑（等价于 services.crawler.numbering.canonicalize_number）：
仅对「单段标准番号去前导零保底三位」与「FC2 前缀统一为 FC2-PPV-（保留尾缀）」归一，
多段（ROSELIP-FETISH-…）、带站点前后缀（C0930-KI…、MDSR-0005-3）整串不匹配即原样保留。
"""

import re
import sqlite3
import sys

DB = sys.argv[1] if len(sys.argv) > 1 else "/data/crawler/public.db"
LIMIT_PRINT = 40

_SEP = re.compile(r"[,，、/|;；]+")
_FC2 = re.compile(r"^FC2[\s_-]*(?:PPV[\s_-]*)?(\d{5,9})(.*)$", re.IGNORECASE)
_STD = re.compile(r"^([A-Za-z]{2,8})[\s_-]*(\d{2,6})$")


def _digits(d):
    return str(int(d)).zfill(3)


def canonical(value):
    raw = str(value or "").strip()
    if not raw:
        return ""
    first = _SEP.split(raw)[0].strip()
    if not first:
        return ""
    fc2 = _FC2.match(first)
    if fc2:
        return f"FC2-PPV-{fc2.group(1)}{fc2.group(2)}"
    std = _STD.match(first)
    if std and std.group(1).upper() != "FC":
        return f"{std.group(1).upper()}-{_digits(std.group(2))}"
    return first


def main():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    cur = con.cursor()
    total = cur.execute("SELECT COUNT(*) FROM article").fetchone()[0]
    rows = cur.execute("SELECT id, number FROM article WHERE number IS NOT NULL AND number <> ''").fetchall()
    con.close()

    changes = []
    for _id, num in rows:
        new = canonical(num)
        if new != str(num):
            changes.append((_id, str(num), new))

    print(f"[只读] DB={DB}")
    print(f"article 总行数        : {total}")
    print(f"number 非空行         : {len(rows)}")
    print(f"number 为空/NULL      : {total - len(rows)}")
    print(f"需归一（old != new）  : {len(changes)}")
    print(f"已规范、不变          : {len(rows) - len(changes)}")

    # 分类，重点确认多段/带后缀被排除（other 应为 0）。
    fc2 = zpad = other = 0
    for _id, old, _new in changes:
        up = old.split(",")[0].strip().upper()
        if up.startswith("FC2"):
            fc2 += 1
        elif re.match(r"^[A-Za-z]{2,8}[\s_-]*\d{2,6}$", old.split(",")[0].strip()):
            zpad += 1
        else:
            other += 1
    print("\n变更分类：")
    print(f"  FC2 格式统一        : {fc2}")
    print(f"  单段前导零归一      : {zpad}")
    print(f"  其他（应为 0）      : {other}")

    print("\n样本（old → new）:")
    for _id, old, new in changes[:LIMIT_PRINT]:
        print(f"  #{_id}: {old!r} → {new!r}")
    if len(changes) > LIMIT_PRINT:
        print(f"  … 其余 {len(changes) - LIMIT_PRINT} 行省略")
    print("\n[dry-run] 未写库（只读连接）。")


if __name__ == "__main__":
    main()
