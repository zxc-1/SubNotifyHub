from __future__ import annotations

from fastapi import FastAPI

from .routes import register_error_handlers, router
from .service import RexService


def build_rex_app(*, service: RexService | None = None) -> FastAPI:
    app = FastAPI(title="Rex Subscription Bridge", redirect_slashes=False)
    app.state.rex_service = service if service is not None else RexService()
    register_error_handlers(app)
    app.include_router(router)
    return app
