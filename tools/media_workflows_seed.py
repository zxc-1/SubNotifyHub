"""Build a throwaway native media dataset, offline, for frontend work against the real backend.

The seed drives the real /api/media routes and job handlers over the test suite's in-memory drive and a small
fictional TMDB catalog, so its rows keep the invariants of production data: a 115 account, a scanned and analyzed
library, STRM files, four subscriptions (complete, paused without a source, short of space, still downloading), and
jobs that succeeded, partially succeeded, failed, wait to retry, wait on a download or wait in the queue. It ends with the worker queue
and the scheduler paused, so a backend started on this data runs nothing until you resume them.

Nothing leaves the machine: outbound connections are refused while it runs and any attempt fails the seed. The
account's credential reference is not CLOUD115_COOKIE, so the real backend refuses its drive operations without
reading a cookie or calling 115; manual sources are magnets rather than share links; poster images are generated
into the poster cache, so subscription pages never download them from TMDB. The data directory must be empty. The
tool runs only from the repository checkout because it reuses tests/, which the release image does not ship.

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_seed --data-dir /tmp/media-seed

It prints a JSON summary; start_backend is the command that serves the seeded data.
"""

import argparse
import asyncio
import hashlib
import json
import os
import shlex
import socket
import struct
import sys
import time
import zlib
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from tests.media_workflows_fake_drive import FakeDrive

_ADMIN = "admin"
# 不以 settings:CLOUD115_COOKIE: 开头：真实后端的 AccountDrives 见到它就拒绝网盘操作，不读 Cookie、不连 115
_CREDENTIAL_REF = "seed:media-workflows-demo"
# 任务依赖每 5 秒轮询一次；种子不真等，而是把任务时钟跳到下一次可执行的时间，从 3 分钟前起步，结束时仍早于现在
_CLOCK_LEAD_MS = 180_000
_MAX_STEPS = 400
_PENDING = ("queued", "running", "waiting_retry", "waiting_external", "reconciling", "cancel_requested")

# 虚构的 TMDB 条目；海报路径会在 poster_cache 里生成本地图片
_MOVIES = {
    910001: {
        "id": 910001,
        "title": "星港来信",
        "original_title": "Starlight Harbor",
        "release_date": "2023-06-02",
        "overview": "演示数据：一封寄往星港的信。",
        "poster_path": "/seed-starlight-harbor.png",
        "backdrop_path": "/seed-starlight-harbor-wide.png",
        "vote_average": 7.6,
    },
    910002: {
        "id": 910002,
        "title": "雾中钟声",
        "original_title": "Bells in the Fog",
        "release_date": "2021-11-12",
        "overview": "演示数据：雾里传来的钟声。",
        "poster_path": "/seed-bells-in-the-fog.png",
        "vote_average": 6.9,
    },
}
_SHOWS = {
    920001: {
        "id": 920001,
        "name": "北岸灯塔",
        "original_name": "North Shore Lighthouse",
        "first_air_date": "2024-03-01",
        "overview": "演示数据：北岸灯塔的守塔人。",
        "status": "Returning Series",
        "poster_path": "/seed-north-shore-lighthouse.png",
        "backdrop_path": "/seed-north-shore-lighthouse-wide.png",
        "number_of_episodes": 4,
        "seasons": [{"season_number": 1, "episode_count": 4}],
    },
    920002: {
        "id": 920002,
        "name": "零点列车",
        "original_name": "Midnight Train",
        "first_air_date": "2022-10-07",
        "overview": "演示数据：零点发车的末班列车。",
        "status": "Ended",
        "poster_path": "/seed-midnight-train.png",
        "backdrop_path": "/seed-midnight-train-wide.png",
        "number_of_episodes": 6,
        "seasons": [{"season_number": 1, "episode_count": 6}],
    },
}
_EPISODE_DATES = {
    920001: ("2024-03-01", "2024-03-08", "2024-03-15", "2024-03-22"),
    920002: ("2022-10-07", "2022-10-14", "2022-10-21", "2022-10-28", "2022-11-04", "2022-11-11"),
}

# (file_id, parent_id, name, is_dir, size); names parse like real releases
_LIBRARY = (
    ("1001", "0", "电影", True, 0),
    ("1002", "0", "剧集", True, 0),
    ("1003", "0", "待整理", True, 0),
    ("1006", "1002", "北岸灯塔", True, 0),
    ("1007", "1002", "零点列车", True, 0),
    ("2001", "1001", "Starlight.Harbor.2023.2160p.WEB-DL.H265.mkv", False, 18_253_611_008),
    ("2002", "1001", "Bells.in.the.Fog.2021.1080p.BluRay.x264.mkv", False, 9_126_805_504),
    ("2003", "1006", "North.Shore.Lighthouse.S01E01.2160p.WEB-DL.mkv", False, 4_563_402_752),
    ("2004", "1006", "North.Shore.Lighthouse.S01E02.2160p.WEB-DL.mkv", False, 4_617_089_843),
    ("2005", "1007", "Midnight.Train.S01E01.1080p.WEB-DL.mkv", False, 2_147_483_648),
    ("2006", "1007", "Midnight.Train.S01E02.1080p.WEB-DL.mkv", False, 2_201_170_739),
    ("2007", "1007", "Midnight.Train.S01E03.1080p.WEB-DL.mkv", False, 2_093_796_556),
    ("2008", "1003", "家庭录像.2019.mp4", False, 1_288_490_188),
)
# 这一包离线下载被网盘以空间不足拒绝：订阅这一轮部分成功
_REJECTED_DOWNLOAD = "Midnight.Train.S01E04-E06.1080p.WEB-DL.mkv"
_POSTER_SIZE, _BACKDROP_SIZE = (300, 450), (640, 360)
_PALETTE = ((52, 73, 94), (88, 54, 112), (24, 98, 104), (122, 62, 48), (40, 84, 140), (96, 104, 44))


class SeedError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@contextmanager
def network_blocked():
    """Refuse every outbound connection and name lookup while active; yields the refused attempts."""
    attempts: list[str] = []
    saved = (socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo)

    def refuse(*args, **kwargs):
        attempts.append(repr(args)[:200])
        raise OSError("media seed: network access is disabled")

    socket.socket.connect = socket.socket.connect_ex = refuse
    socket.create_connection = socket.getaddrinfo = refuse
    try:
        yield attempts
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo = saved


def _titles(row: dict) -> str:
    return " ".join(str(row.get(key) or "") for key in ("title", "name", "original_title", "original_name")).casefold()


class SeedTmdb:
    """The TMDB gateway calls the seed reaches, answered from the fictional catalog above."""

    async def search(self, media_type, *, query, year=None):
        table = _MOVIES if media_type == "movie" else _SHOWS
        return {"results": [dict(row) for row in table.values() if query.casefold() in _titles(row)]}

    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response=None):
        row = (_MOVIES if media_type == "movie" else _SHOWS).get(tmdb_id)
        return dict(row) if row else {"success": False, "status_code": 34}

    async def get_json(self, path, *, params=None):
        parts = path.strip("/").split("/")
        if len(parts) == 4 and parts[0] == "tv" and parts[2] == "season" and parts[3] == "1" and parts[1].isdigit() and int(parts[1]) in _EPISODE_DATES:
            dates = _EPISODE_DATES[int(parts[1])]
            episodes = [{"episode_number": number, "name": f"第 {number} 集", "air_date": day} for number, day in enumerate(dates, 1)]
            return {"season_number": 1, "name": "第 1 季", "air_date": dates[0], "episodes": episodes}
        return {"success": False, "status_code": 34}

    async def configuration_list(self, name):
        return []


class SeedDrive(FakeDrive):
    """The test suite's in-memory drive plus the account probe and the offline-download calls the seed reaches."""

    def __init__(self) -> None:
        super().__init__()
        self.offline: list[dict] = []

    async def probe(self, provider_id, *, root_id=None):
        return hashlib.sha256(f"seed:{provider_id}:demo-account".encode()).hexdigest()

    async def source(self, provider_id):
        return {}, _CREDENTIAL_REF

    async def offline_submit(self, binding_id, magnet, parent_id):
        infohash = magnet.split("btih:", 1)[1][:40].lower()
        if infohash == _infohash(_REJECTED_DOWNLOAD):
            raise MediaWorkflowError("TARGET_SPACE_LOW", "115 剩余空间不足，离线下载被拒绝")
        # 离线下载停在 37.5%：任务中心「进行中」一栏有一条在下载的任务
        self.offline.append({"info_hash": infohash, "url": magnet, "status": 1, "percentDone": 37.5, "wp_path_id": parent_id})

    async def offline_page(self, binding_id, page):
        return {"data": {"tasks": list(self.offline) if page == 1 else [], "page": page, "page_count": 1}}


def _infohash(name: str) -> str:
    return hashlib.sha1(name.encode()).hexdigest()


def _magnet(name: str) -> str:
    return f"magnet:?xt=urn:btih:{_infohash(name)}&dn={name}"


class _Seeder:
    def __init__(self, client, runtime, drive) -> None:
        self.client, self.runtime, self.drive = client, runtime, drive
        self.clock = time.time_ns() // 1_000_000 - _CLOCK_LEAD_MS
        self.keys = 0
        # 任务和依赖轮询读的是同一个时钟
        runtime.jobs.clock = runtime.runner._clock = lambda: self.clock

    async def call(self, method: str, path: str, body: dict | None = None, *, status: int = 200):
        self.keys += 1
        headers = {} if method == "GET" else {"Idempotency-Key": f"seed-{self.keys}"}
        response = await self.client.request(method, "/api/media/" + path, json=body, headers=headers)
        if response.status_code != status:
            raise SeedError("SEED_STEP_FAILED", f"{method} /api/media/{path} returned {response.status_code}: {response.text[:500]}")
        return response.json()["data"]

    async def step(self) -> bool:
        """Run one job, or move the job clock to the next pending job; False when nothing is left to run."""
        if await self.runtime.run_once(self.clock):
            return True
        placeholders = ",".join("?" * len(_PENDING))
        row = await self.runtime.db.fetchone(f"SELECT min(available_at_ms) FROM mw_jobs WHERE state IN ({placeholders})", _PENDING)
        if row[0] is None:
            return False
        self.clock = max(self.clock + 1, row[0])
        return True

    async def settle(self) -> None:
        for _ in range(_MAX_STEPS):
            if not await self.step():
                return
        raise SeedError("SEED_JOBS_STUCK", "seeded jobs did not finish")

    async def until(self, ready) -> None:
        for _ in range(_MAX_STEPS):
            if await ready():
                return
            await self.step()
        raise SeedError("SEED_JOBS_STUCK", "seeded jobs did not reach the expected state")

    async def job(self, job_id: str) -> dict:
        return await self.call("GET", f"jobs/{job_id}")

    async def account(self) -> str:
        account = await self.call("POST", "cloud-accounts", {"name": "演示 115 账号", "provider_id": "pan115"}, status=201)
        binding = account["binding_id"]
        for file_id, parent_id, name, is_dir, size in _LIBRARY:
            self._add(binding, file_id, parent_id, name, is_dir, size)
        config = await self.call("GET", "config")
        await self.call("PATCH", "config", {"expected_revision": config["revision"], "patch": {"search": {"sources": [{"id": "manual", "enabled": True}]}}})
        return binding

    def _add(self, binding: str, file_id: str, parent_id: str, name: str, is_dir: bool, size: int) -> None:
        sha1 = None if is_dir else hashlib.sha1(name.encode()).hexdigest()
        self.drive.add(CloudEntry(binding, file_id, parent_id, name, is_dir, size, sha1, None, None))

    async def library(self, binding: str, strm: Path, base_url: str) -> None:
        scan = await self.call("POST", "scans", {"binding_id": binding, "root_id": "0"}, status=202)
        await self.settle()
        snapshot = (await self.job(scan["job_id"]))["result"]["snapshot_id"]
        await self.call("POST", "analyses", {"snapshot_id": snapshot, "mode": "tmdb"}, status=202)
        await self.settle()
        body = {"name": "演示 STRM", "binding_id": binding, "cloud_root_id": "0", "output_root": str(strm), "base_url": base_url, "play_mode": "proxy"}
        profile = await self.call("POST", "strm-profiles", body, status=201)
        await self.call("POST", f"strm-profiles/{profile['profile_id']}/runs", {"expected_revision": profile["revision"], "mode": "full"}, status=202)
        await self.settle()

    async def subscription(self, body: dict, magnet: str | None) -> None:
        """Create a paused subscription; with a magnet source it is resumed and run once."""
        item = (await self.call("POST", "subscriptions", {**body, "lifecycle": "paused"}, status=201))["subscription"]
        if magnet is None:
            return
        key = item["subscription_id"]
        change = await self.call("POST", f"subscriptions/{key}/sources", {"expected_revision": item["revision"], "url": magnet, "resource_kind": "magnet"})
        resumed = await self.call("POST", f"subscriptions/{key}/resume", {"expected_revision": change["revision"]})
        await self.call("POST", f"subscriptions/{key}/run", {"expected_revision": resumed["revision"]}, status=202)

    async def subscriptions(self, binding: str) -> None:
        def target(root_id: str) -> dict:
            return {"binding_id": binding, "root_id": root_id}

        # 电影目录里已有这部：跑一轮就齐了
        film = {"media_type": "movie", "tmdb_id": 910001, "title": "星港来信", "target": target("1001")}
        await self.subscription(film, _magnet("Starlight.Harbor.2023.2160p.WEB-DL.H265.mkv"))
        await self.settle()
        # 没有来源、从没跑过：保持暂停，也没有海报
        await self.subscription({"media_type": "movie", "tmdb_id": 910002, "title": "雾中钟声", "target": target("1001")}, None)
        season = {"mode": "explicit", "seasons": [1]}
        # 有三集、缺三集：补集的离线下载因空间不足被拒，这一轮部分成功
        short = {"media_type": "tv", "tmdb_id": 920002, "title": "零点列车", "target": target("1007"), "selection": season}
        await self.subscription(short, _magnet(_REJECTED_DOWNLOAD))
        await self.settle()
        await self._failed_scan(binding)
        # 有两集、缺两集：第 3 集的离线下载停在进行中；之后不再整轮跑任务，它就停在这里
        show = {"media_type": "tv", "tmdb_id": 920001, "title": "北岸灯塔", "target": target("1006"), "selection": season}
        await self.subscription(show, _magnet("North.Shore.Lighthouse.S01E03.2160p.WEB-DL.mkv"))

        async def downloading() -> bool:
            row = await self.runtime.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='acquisition.offline' AND state='waiting_external'")
            return bool(row[0]) and bool(self.drive.offline)

        await self.until(downloading)

    async def _failed_scan(self, binding: str) -> None:
        self._add(binding, "1004", "0", "已删除的目录", True, 0)
        self.drive.pages[binding, "1004", None] = MediaWorkflowError("NOT_FOUND", "目录已在网盘里删除")
        await self.call("POST", "scans", {"binding_id": binding, "root_id": "1004"}, status=202)
        await self.settle()

    async def paused_queue(self, binding: str) -> dict:
        self._add(binding, "1005", "0", "限流中的目录", True, 0)
        self.drive.pages[binding, "1005", None] = MediaWorkflowError("PROVIDER_RATE_LIMITED", "115 请求过于频繁", retryable=True)
        delayed = (await self.call("POST", "scans", {"binding_id": binding, "root_id": "1005"}, status=202))["job_id"]

        async def retrying() -> bool:
            return (await self.job(delayed))["state"] == "waiting_retry"

        await self.until(retrying)
        health = await self.call("GET", "health")
        queue = await self.call("PATCH", "queue", {"expected_revision": health["queue_revision"], "paused": True, "scheduler_paused": True})
        # 暂停领取以后提交的扫描：一直排队，恢复领取才会开始
        await self.call("POST", "scans", {"binding_id": binding, "root_id": "1003"}, status=202)
        return queue

    async def run(self, strm: Path, base_url: str) -> dict:
        binding = await self.account()
        await self.library(binding, strm, base_url)
        await self.subscriptions(binding)
        queue = await self.paused_queue(binding)
        db = self.runtime.db
        return {
            "binding_id": binding,
            "queue_paused": queue["queue_paused"],
            "scheduler_paused": queue["scheduler_paused"],
            "subscriptions": (await db.fetchone("SELECT count(*) FROM mw_subscriptions"))[0],
            "artifacts": (await db.fetchone("SELECT count(*) FROM mw_artifacts WHERE state='committed'"))[0],
            "jobs": {row[0]: row[1] for row in await db.fetchall("SELECT state,count(*) FROM mw_jobs GROUP BY state ORDER BY state")},
            "artwork": [dict(row) for row in await db.fetchall("SELECT poster_path,backdrop_path FROM mw_subscriptions")],
        }


def _png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A solid placeholder PNG with a lighter band, written locally so the poster cache never downloads."""

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)

    band = bytes(min(255, value + 48) for value in rgb)
    plain = bytes(rgb)
    rows = b"".join(b"\x00" + (band if height * 3 // 5 <= y < height * 7 // 10 else plain) * width for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")


def _warm_posters(cache_dir: Path, artwork: list[dict]) -> int:
    """Write each stored poster / backdrop under the poster cache key the subscription views request."""
    from admin.media_artwork import ARTWORK_IMAGES
    from core.cache.poster_cache_keys import normalize_url_for_key, sha1_text
    from settings.urls import get_tmdb_image_url

    cache_dir.mkdir(exist_ok=True)
    written = 0
    for stored in artwork:
        for column, field, size in ARTWORK_IMAGES:
            path = stored[column]
            if path is None:
                continue
            key = sha1_text(normalize_url_for_key(get_tmdb_image_url(path, size))[0])
            color = _PALETTE[int(hashlib.sha1(path.encode()).hexdigest(), 16) % len(_PALETTE)]
            dimensions = _POSTER_SIZE if field == "poster_url" else _BACKDROP_SIZE
            (cache_dir / f"{key}.png").write_bytes(_png(*dimensions, color))
            written += 1
    return written


def _app(runtime):
    from fastapi import FastAPI

    from admin.routes import router as admin_router
    from admin.routes_base import get_admin_user
    from core.middleware.response_envelope import add_response_envelope_middleware

    @asynccontextmanager
    async def lifespan(app):
        await runtime.start()
        try:
            yield
        finally:
            await runtime.stop()

    app = FastAPI(lifespan=lifespan)
    app.state.media_workflows = runtime
    app.dependency_overrides[get_admin_user] = lambda: _ADMIN
    app.include_router(admin_router)
    add_response_envelope_middleware(app)
    return app


async def _seed(data: Path, base_url: str) -> dict:
    # 运行时和设置在这里才导入：main 先把 DATA_FALLBACK_ROOT 指到种子目录，设置第一次加载时就读不到开发数据
    import httpx

    from integrations.media_workflows.secret_vault import MediaSecretVault
    from ports.app_context import bind_ctx, reset_ctx
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.runtime import MediaWorkflowsRuntime

    db, strm = data / "media_workflows" / "runtime.db", data / "strm"
    strm.mkdir(parents=True)
    await apply_migrations(db)
    MediaSecretVault.initialize(db)
    drive = SeedDrive()
    # mediahelp：种子进程不必注册进程级的 native 订阅后端；入库的数据和 native 一样
    settings = SimpleNamespace(
        MEDIA_WORKFLOWS_ENABLED=True,
        MEDIA_SUBSCRIPTION_BACKEND="mediahelp",
        MEDIA_WORKFLOWS_DB_PATH=str(db),
        MEDIA_STRM_ALLOWED_ROOTS=[str(strm)],
        NOTIFIER_DRY_RUN=True,
    )
    runtime = MediaWorkflowsRuntime(settings, background=False, drive_factory=lambda _library: drive)
    app = _app(runtime)
    token = bind_ctx(SimpleNamespace(tmdb_gateway=SeedTmdb()))
    try:
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://seed.invalid") as client:
            summary = await _Seeder(client, runtime, drive).run(strm, base_url)
    finally:
        reset_ctx(token)
    posters = data / "poster_cache"
    summary["posters"] = _warm_posters(posters, summary.pop("artwork"))
    return {"data_dir": str(data), "database": str(db), "strm_root": str(strm), "poster_cache": str(posters), **summary}


def _start_command(summary: dict, base_url: str) -> str:
    address = urlsplit(base_url)
    port = address.port or (443 if address.scheme == "https" else 80)
    env = {
        "DATA_FALLBACK_ROOT": summary["data_dir"],
        "MEDIA_WORKFLOWS_ENABLED": "true",
        "MEDIA_SUBSCRIPTION_BACKEND": "native",
        "MEDIA_WORKFLOWS_DB_PATH": summary["database"],
        "MEDIA_STRM_ALLOWED_ROOTS": json.dumps([summary["strm_root"]]),
        "POSTER_CACHE_DIR": summary["poster_cache"],
        "NOTIFIER_DRY_RUN": "true",
        "TG_BOT_INBOUND_ENABLED": "false",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": ".",
    }
    assignments = " ".join(f"{name}={shlex.quote(value)}" for name, value in env.items())
    return f"{assignments} .venv/bin/python3.12 -m uvicorn app:app --host 127.0.0.1 --port {port}"


def _data_dir(raw: str) -> Path:
    path = Path(raw).expanduser()
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise SeedError("DATA_DIR_NOT_EMPTY", f"{path} 不是空目录；种子只写进新的空目录")
    try:
        path.mkdir(exist_ok=True)
    except OSError as exc:
        raise SeedError("DATA_DIR_UNAVAILABLE", f"{path} 无法创建：{exc}") from None
    # macOS 的 /tmp 是符号链接，STRM 输出路径不允许经过符号链接
    return path.resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", required=True, help="New or empty directory that receives the database, keyring, STRM files and poster cache")
    parser.add_argument("--base-url", default="http://127.0.0.1:18051", help="Backend address written into the STRM files")
    args = parser.parse_args(argv)
    try:
        data = _data_dir(args.data_dir)
    except SeedError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    previous = os.environ.get("DATA_FALLBACK_ROOT")
    # 种子进程只读写这个目录，不碰 ~/.subnotifyhub/dev-data 里的 .env 和数据
    os.environ["DATA_FALLBACK_ROOT"] = str(data)
    try:
        with network_blocked() as attempts:
            summary = asyncio.run(_seed(data, args.base_url))
        if attempts:
            raise SeedError("NETWORK_ATTEMPTED", f"种子运行时有 {len(attempts)} 次联网尝试被拦下：{attempts[0]}")
    except SeedError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        print(f"{data} 里的数据不完整，不要拿它起后端；删掉这个目录后重新运行。", file=sys.stderr)
        return 1
    finally:
        if previous is None:
            os.environ.pop("DATA_FALLBACK_ROOT", None)
        else:
            os.environ["DATA_FALLBACK_ROOT"] = previous
    summary["start_backend"] = _start_command(summary, args.base_url)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
