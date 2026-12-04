from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from core.logging import get_biz_logger

from .routes import register_error_handlers, router
from .service import RexService


def build_rex_app(*, service: RexService | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            await app.state.rex_service.start()
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            get_biz_logger("rex_bridge").warn("⚠️ Rex 会话存储暂不可用：启动时初始化失败，处理请求时将自动重试。")
        yield

    app = FastAPI(title="Rex Subscription Bridge", redirect_slashes=False, lifespan=lifespan)
    app.state.rex_service = service if service is not None else RexService()
    register_error_handlers(app)
    app.include_router(router)
    return app
