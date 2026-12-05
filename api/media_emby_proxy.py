"""Explicit ASGI factory for one configured Emby proxy listener."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket

from api.media_playback import play
from application.usecases.media_workflows.emby_proxy import EmbyProxy


def create_emby_proxy_app(runtime, server_id, *, http=None, websocket_connect=None, listen_host="127.0.0.1", listen_port=None, manage_runtime=False):
    proxy = EmbyProxy(runtime, server_id, play=play, http=http, websocket_connect=websocket_connect, listen_host=listen_host, listen_port=listen_port)

    @asynccontextmanager
    async def lifespan(app):
        if manage_runtime:
            await runtime.start()
        try:
            await proxy.start()
            yield
        finally:
            await proxy.stop()
            if manage_runtime:
                await runtime.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.media_workflows = runtime
    app.state.emby_proxy = proxy

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
    async def forward(request: Request, path: str):
        return await proxy.handle(request, path)

    @app.websocket("/{path:path}")
    async def websocket(socket: WebSocket, path: str):
        await proxy.websocket(socket, path)

    return app
