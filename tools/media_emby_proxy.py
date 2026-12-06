"""Run one configured Emby proxy on its explicitly assigned port."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import uvicorn

from domain.media_workflows.errors import MediaWorkflowError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-id", required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)
    try:
        path = args.db.resolve(strict=True)
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
            row = connection.execute("SELECT enabled,policy_json FROM mw_emby_servers WHERE server_id=? AND retired=0", (args.server_id,)).fetchone()
        port = json.loads(row[1]).get("proxy_port") if row else None
        if row is None or not row[0] or type(port) is not int or not 1024 <= port <= 65535:
            raise MediaWorkflowError("INVALID_STATE", "指定服务器尚未启用代理端口")
        from api.media_emby_proxy import create_emby_proxy_app
        from services.media_workflows.runtime import MediaWorkflowsRuntime
        from settings.runtime import get_settings

        settings = get_settings()

        class ProxySettings:
            MEDIA_WORKFLOWS_ENABLED = True
            MEDIA_WORKFLOWS_DB_PATH = str(path)

            def __getattr__(self, key):
                return getattr(settings, key)

        # The service owns creating and upgrading the database; this process only opens it.
        runtime = MediaWorkflowsRuntime(ProxySettings(), background=False, prepare_storage=False)
        app = create_emby_proxy_app(runtime, args.server_id, listen_host=args.host, listen_port=port, manage_runtime=True)
        uvicorn.run(app, host=args.host, port=port, access_log=False)
    except (MediaWorkflowError, OSError, sqlite3.Error, ValueError) as exc:
        code = exc.code if isinstance(exc, MediaWorkflowError) else "EMBY_PROXY_CONFIGURATION_INVALID"
        print(code + ": 无法启动指定的 Emby 代理，请检查数据库、服务器及端口配置", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
