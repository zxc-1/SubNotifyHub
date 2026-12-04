"""查看和处理 .env 里加密保存的密钥（core/env_secrets.py）。

在容器里以应用用户运行，读写的是服务用的同一份 .env：
  docker exec -u appuser subnotifyhub python -m tools.env_secrets status
  # 降级到不认识密文的旧镜像之前：把密文写回明文
  docker exec -u appuser subnotifyhub python -m tools.env_secrets decrypt --apply
  # 密钥文件真丢了：删掉解不开的值，之后在配置页重新填
  docker exec -u appuser subnotifyhub python -m tools.env_secrets drop-unreadable --apply
  # 想在 compose 的 environment: 里放密文：输入明文（不回显），把输出的一行填进去
  docker exec -it -u appuser subnotifyhub python -m tools.env_secrets seal-value TG_BOT_TOKEN

Notes:
  - decrypt / drop-unreadable 默认只预览，加 --apply 才写；只列键名，不打印值。
  - 会写文件的命令要求当前用户是属主：root 写出的文件服务读不了。
  - decrypt 之后新镜像下次启动会重新加密，所以只在换旧镜像之前跑。
  - 密钥文件（默认是 .env 旁边的 .env.key）要和 .env 一起备份：丢了密文就解不开。
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path
from typing import Callable, Optional

from core.env_secrets import (
    SEALED_ENV_KEYS,
    EnvSecretError,
    describe_env_values,
    env_seal_blocked_reason,
    is_sealed,
    key_path_for,
    open_env_values,
    seal_value,
)
from core.env_utils import env_str
from core.runtime_env import get_env_path
from core.storage import load_env_file, transform_env_file

Plan = Callable[[dict[str, str], Path], Optional[dict[str, Optional[str]]]]


class _Refused(Exception):
    """不能执行（比如有解不开的值）；消息直接给用户看。"""


def _process_env_values() -> dict[str, str]:
    """容器 environment: 里直接给的密钥。它们比 .env 优先，这个工具改不了。"""
    return {key: env_str(key, "") for key in SEALED_ENV_KEYS if env_str(key, "").strip()}


def _status(env_file: Path, key_file: Path) -> int:
    print(f".env：{env_file}{'' if env_file.exists() else '（不存在）'}")
    origin = "（由 ENV_SECRETS_KEY_FILE 指定）" if env_str("ENV_SECRETS_KEY_FILE", "").strip() else ""
    print(f"密钥：{key_file}{origin}{'' if key_file.exists() else '（不存在）'}")
    blocked = env_seal_blocked_reason(env_file)
    if blocked:
        print(f"不会加密：{blocked}。把整个目录挂成卷，或用 ENV_SECRETS_KEY_FILE 把密钥放到持久位置。")
    plain_text = "明文（不会加密）" if blocked else "明文（下次启动时加密）"
    states = describe_env_values(load_env_file(env_file), key_file=key_file)
    if not states:
        print(".env 里没有加密范围内的密钥。")
    for env_key, state in states.items():
        print(f"  {env_key}：{_state_text(state, plain_text)}")
    process_states = describe_env_values(_process_env_values(), key_file=key_file)
    if process_states:
        print("容器环境变量（优先于 .env；这个工具改不了，要改 compose 后重建容器）：")
    for env_key, state in process_states.items():
        print(f"  {env_key}：{_state_text(state, '明文（可以用 seal-value 换成密文）')}")
    return 0


def _state_text(state: str, plain_text: str) -> str:
    if state == "sealed":
        return "已加密"
    if state == "plaintext":
        return plain_text
    return f"解不开（{state.partition(':')[2]}）"


def _unreadable(states: dict[str, str]) -> list[str]:
    return [key for key, state in states.items() if state.startswith("unreadable:")]


def _decrypt_plan(cur: dict[str, str], key_file: Path) -> Optional[dict[str, Optional[str]]]:
    states = describe_env_values(cur, key_file=key_file)
    unreadable = _unreadable(states)
    if unreadable:
        raise _Refused(f"有解不开的值：{'、'.join(unreadable)}。先从备份恢复密钥文件，或运行 drop-unreadable 删掉它们。")
    sealed = [key for key, state in states.items() if state == "sealed"]
    if not sealed:
        return None
    opened = open_env_values(cur, keep_unreadable=True, key_file=key_file)
    return {key: opened[key] for key in sealed}


def _drop_plan(cur: dict[str, str], key_file: Path) -> Optional[dict[str, Optional[str]]]:
    unreadable = _unreadable(describe_env_values(cur, key_file=key_file))
    return {key: None for key in unreadable} or None


def _run(plan: Plan, env_file: Path, key_file: Path, *, apply: bool) -> tuple[str, list[str]]:
    """返回 (none|preview|done|failed|unread, 涉及的键)。

    --apply 时在 .env 的锁里重新读、重新算：预览和写入之间别人改过的值不会被这次的旧数据覆盖。
    """
    if not apply:
        changes = plan(load_env_file(env_file), key_file)
        return ("preview", list(changes)) if changes else ("none", [])
    read = False
    applied: dict[str, Optional[str]] = {}

    def _compute(cur: dict[str, str]) -> Optional[dict[str, Optional[str]]]:
        nonlocal read
        read = True
        changes = plan(cur, key_file)
        applied.update(changes or {})
        return changes

    ok = transform_env_file(_compute, verify=True, seal_secrets=False)
    if ok:
        return "done", list(applied)
    if not read:
        return "unread", []
    return ("failed", list(applied)) if applied else ("none", [])


def _report(result: tuple[str, list[str]], texts: dict[str, str]) -> int:
    outcome, keys = result
    names = "、".join(keys)
    if outcome == "unread":
        print("读不了 .env（或拿不到文件锁），未改动。")
        return 2
    if outcome == "failed":
        print(f"写入 .env 失败，已回滚，未改动：{names}。")
        return 2
    print(texts[outcome].format(names=names))
    return 0


_DECRYPT_TEXT = {
    "none": ".env 里没有加密的值，不用解密。",
    "preview": "将写回明文：{names}。确认后加 --apply。",
    "done": "已写回明文：{names}。",
}
_DROP_TEXT = {
    "none": ".env 里没有解不开的值。",
    "preview": "将删除：{names}。删除后要在配置页重新填写。确认后加 --apply。",
    "done": "已删除：{names}。请在配置页重新填写。",
}


def _decrypt(env_file: Path, key_file: Path, *, apply: bool) -> int:
    in_process_env = [key for key, value in _process_env_values().items() if is_sealed(value)]
    if in_process_env:
        print(f"注意：容器环境变量里还有密文：{'、'.join(in_process_env)}。这个工具改不了它们；换旧镜像前要在 compose 里换回明文。")
    try:
        result = _run(_decrypt_plan, env_file, key_file, apply=apply)
    except _Refused as exc:
        print(exc)
        return 2
    return _report(result, _DECRYPT_TEXT)


def _drop_unreadable(env_file: Path, key_file: Path, *, apply: bool) -> int:
    in_process_env = _unreadable(describe_env_values(_process_env_values(), key_file=key_file))
    if in_process_env:
        print(f"注意：容器环境变量里的 {'、'.join(in_process_env)} 也解不开。这个工具改不了它们；在 compose 里换成明文（或重新 seal-value）后重建容器。")
    return _report(_run(_drop_plan, env_file, key_file, apply=apply), _DROP_TEXT)


def _read_secret(env_key: str) -> str:
    if sys.stdin.isatty():
        return getpass.getpass(f"输入 {env_key} 的值（不回显）：")
    # 管道输入：只去掉末尾换行，值里的空格原样保留
    return sys.stdin.read().rstrip("\r\n")


def _seal_value(env_key: str, env_file: Path, key_file: Path) -> int:
    blocked = env_seal_blocked_reason(env_file)
    if blocked:
        print(f"不加密：{blocked}，生成的密文以后会解不开。先把整个目录挂成卷，或用 ENV_SECRETS_KEY_FILE 把密钥放到持久位置。", file=sys.stderr)
        return 2
    plaintext = _read_secret(env_key)
    token = ""

    def _compute(cur: dict[str, str]) -> None:
        # 借 .env 的锁：第一次用时要新建密钥，不能和服务保存配置时新建密钥撞在一起
        nonlocal token
        token = seal_value(env_key, plaintext, current=cur, key_file=key_file)

    try:
        transform_env_file(_compute)
    except EnvSecretError as exc:
        print(f"加密失败：{exc}", file=sys.stderr)
        return 2
    if not token:
        print("读不了 .env（或拿不到文件锁），没有生成密文。", file=sys.stderr)
        return 2
    print(f"把下面这一行填到 compose 的 environment: 里作为 {env_key} 的值，重建容器后生效。", file=sys.stderr)
    print(f"密钥文件 {key_file} 要和 .env 一起备份：丢了这个值就解不开。", file=sys.stderr)
    print(token)
    return 0


def _exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def _paths_to_write(command: str, env_file: Path, key_file: Path) -> list[Path]:
    lock_file = env_file.parent / (env_file.name + ".lock")
    if command == "seal-value":
        # 密钥已有就只读它；没有才会新建
        return [lock_file] + ([] if _exists(key_file) else [key_file])
    return [env_file, lock_file]


def _owner_mismatch(paths: list[Path]) -> str:
    """写出的文件归当前用户。和服务用户不一致时服务读不了（docker exec 默认是 root）。"""
    for path in paths:
        target = path if _exists(path) else path.parent
        try:
            owner = target.stat().st_uid
        except OSError:
            continue
        if owner != os.geteuid():
            return f"当前用户（uid {os.geteuid()}）不是 {target} 的属主（uid {owner}），写出的文件服务可能读不了。容器里请加 -u appuser 重新运行。"
    return ""


def _parse_args(argv: Optional[list[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="查看和处理 .env 里加密保存的密钥")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="列出每个键的状态（不打印值）")
    for name, help_text in (("decrypt", "把密文写回明文（降级到旧镜像前用）"), ("drop-unreadable", "删掉解不开的值（密钥丢了时用）")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--apply", action="store_true", help="真正写入（默认只预览）")
    seal = sub.add_parser("seal-value", help="加密一个值，填到 compose 的 environment: 里用；从标准输入读明文")
    seal.add_argument("env_key", choices=SEALED_ENV_KEYS, metavar="KEY", help="要加密的键，如 TG_BOT_TOKEN")
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    env_file = Path(get_env_path())
    key_file = key_path_for(env_file)
    if args.command == "status":
        return _status(env_file, key_file)
    writes = args.command == "seal-value" or args.apply
    mismatch = _owner_mismatch(_paths_to_write(args.command, env_file, key_file)) if writes else ""
    if mismatch:
        print(mismatch, file=sys.stderr)
        return 2
    if args.command == "seal-value":
        return _seal_value(args.env_key, env_file, key_file)
    if args.command == "decrypt":
        return _decrypt(env_file, key_file, apply=args.apply)
    return _drop_unreadable(env_file, key_file, apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
