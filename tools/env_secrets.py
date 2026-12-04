"""查看和处理 .env 里加密保存的账号密码（core/env_secrets.py）。

在容器里以应用用户运行，读写的是服务用的同一份 .env：
  docker exec -u appuser subnotifyhub python -m tools.env_secrets status
  # 降级到不认识密文的旧镜像之前：把密文写回明文
  docker exec -u appuser subnotifyhub python -m tools.env_secrets decrypt --apply
  # 密钥文件真丢了：删掉解不开的值，之后在配置页重新填
  docker exec -u appuser subnotifyhub python -m tools.env_secrets drop-unreadable --apply

Notes:
  - 默认只预览，加 --apply 才写；只列键名，不打印值。
  - --apply 要求当前用户是 .env 的属主：root 改写的文件服务读不了。
  - decrypt 之后新镜像下次启动会重新加密，所以只在换旧镜像之前跑。
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Optional

from core.env_secrets import describe_env_values, key_path_for, open_env_values
from core.runtime_env import get_env_path
from core.storage import load_env_file, update_env_file

_STATE_TEXT = {"sealed": "已加密", "plaintext": "明文（下次启动时加密）"}


def _status(env_file: Path, key_file: Path) -> int:
    values = load_env_file(env_file)
    print(f".env：{env_file}{'' if env_file.exists() else '（不存在）'}")
    print(f"密钥：{key_file}{'' if key_file.exists() else '（不存在）'}")
    states = describe_env_values(values, key_file=key_file)
    if not states:
        print("没有设置任何加密范围内的账号密码。")
    for env_key, state in states.items():
        reason = state.partition(":")[2]
        print(f"  {env_key}：{_STATE_TEXT.get(state) or f'解不开（{reason}）'}")
    return 0


def _owner_mismatch(env_file: Path) -> str:
    try:
        owner = env_file.stat().st_uid
    except OSError:
        return ""
    if owner == os.geteuid():
        return ""
    return f"当前用户（uid {os.geteuid()}）不是 {env_file} 的属主（uid {owner}），写出的文件服务可能读不了。容器里请加 -u appuser 重新运行。"


def _decrypt(env_file: Path, key_file: Path, *, apply: bool) -> int:
    values = load_env_file(env_file)
    states = describe_env_values(values, key_file=key_file)
    unreadable = [key for key, state in states.items() if state.startswith("unreadable:")]
    if unreadable:
        print(f"有解不开的值：{'、'.join(unreadable)}。先从备份恢复密钥文件，或运行 drop-unreadable 删掉它们。")
        return 2
    sealed = [key for key, state in states.items() if state == "sealed"]
    if not sealed:
        print("没有加密的值，不用解密。")
        return 0
    if not apply:
        print(f"将写回明文：{'、'.join(sealed)}。确认后加 --apply。")
        return 0
    opened = open_env_values(values, keep_unreadable=True, key_file=key_file)
    if not update_env_file({key: opened[key] for key in sealed}, verify=True, seal_secrets=False):
        print("写入 .env 失败，未改动。")
        return 2
    print(f"已写回明文：{'、'.join(sealed)}。")
    return 0


def _drop_unreadable(env_file: Path, key_file: Path, *, apply: bool) -> int:
    states = describe_env_values(load_env_file(env_file), key_file=key_file)
    unreadable = [key for key, state in states.items() if state.startswith("unreadable:")]
    if not unreadable:
        print("没有解不开的值。")
        return 0
    if not apply:
        print(f"将删除：{'、'.join(unreadable)}。删除后要在配置页重新填写。确认后加 --apply。")
        return 0
    if not update_env_file({key: None for key in unreadable}, verify=True, seal_secrets=False):
        print("写入 .env 失败，未改动。")
        return 2
    print(f"已删除：{'、'.join(unreadable)}。请在配置页重新填写。")
    return 0


def _parse_args(argv: Optional[list[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="查看和处理 .env 里加密保存的账号密码")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="列出每个键的状态（不打印值）")
    for name, help_text in (("decrypt", "把密文写回明文（降级到旧镜像前用）"), ("drop-unreadable", "删掉解不开的值（密钥丢了时用）")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--apply", action="store_true", help="真正写入（默认只预览）")
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    env_file = Path(get_env_path())
    key_file = key_path_for(env_file)
    if args.command == "status":
        return _status(env_file, key_file)
    if args.apply:
        mismatch = _owner_mismatch(env_file)
        if mismatch:
            print(mismatch)
            return 2
    if args.command == "decrypt":
        return _decrypt(env_file, key_file, apply=args.apply)
    return _drop_unreadable(env_file, key_file, apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
