from __future__ import annotations

from typing import Any, Awaitable, Callable


async def run_cancel_action(
    ctx: Any,
    *,
    with_pending_choice: Callable[..., Awaitable[Any]],
    delete_pending_choice: Callable[[str], Awaitable[None]],
    clear_keyboard: Callable[[int, int], Awaitable[Any]],
    edit_message: Callable[[int, int, str, dict[str, Any] | None], Awaitable[Any]],
) -> None:
    async def _delete_pending(_item: dict[str, Any]) -> bool:
        await delete_pending_choice(ctx.token)
        return True

    deleted = await with_pending_choice(
        ctx,
        action_name="cancel",
        guard_ttl_sec=30.0,
        worker=_delete_pending,
    )
    if not deleted:
        return

    await clear_keyboard(ctx.chat_id, ctx.message_id)
    await edit_message(
        ctx.chat_id,
        ctx.message_id,
        "❌ 已取消",
        {"inline_keyboard": []},
    )


async def run_correction_action(
    ctx: Any,
    *,
    with_pending_choice: Callable[..., Awaitable[Any]],
    render_correction_choices: Callable[..., Awaitable[Any]],
    build_text: Callable[[list[Any]], str],
    build_keyboard: Callable[[str, list[Any]], dict[str, Any]],
    edit_message: Callable[[int, int, str, dict[str, Any] | None], Awaitable[Any]],
    send_message: Callable[[int, str, dict[str, Any] | None], Awaitable[Any]],
) -> None:
    async def _render(item: dict[str, Any]) -> None:
        await render_correction_choices(
            ctx,
            item,
            build_text=build_text,
            build_keyboard=build_keyboard,
            edit_message=edit_message,
            send_message=send_message,
        )
        return None

    await with_pending_choice(
        ctx,
        action_name="correction",
        guard_ttl_sec=None,
        worker=_render,
    )


async def run_commit_action(
    ctx: Any,
    *,
    with_pending_choice: Callable[..., Awaitable[Any]],
    prepare_commit_context: Callable[[Any, int, dict[str, Any]], Awaitable[Any]],
    spawn_commit_job: Callable[[Any], Awaitable[None]],
    handle_invalid_index: Callable[[Any, str, Exception], Awaitable[None]],
) -> None:
    try:
        index = int(ctx.action)
    except Exception as exc:
        await handle_invalid_index(ctx, str(ctx.action or ""), exc)
        return

    async def _build(item: dict[str, Any]) -> Any:
        return await prepare_commit_context(ctx, index, item)

    commit_ctx = await with_pending_choice(
        ctx,
        action_name="commit",
        guard_ttl_sec=60.0,
        worker=_build,
    )
    if commit_ctx is None:
        return

    await spawn_commit_job(commit_ctx)


__all__ = [
    "run_cancel_action",
    "run_commit_action",
    "run_correction_action",
]
