import httpx
import pytest

from domain.media_workflows.search import ResourceProvenance, SearchQuery
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore


@pytest.mark.asyncio
async def test_share_expansion_uses_real_leaf_identity_and_reports_truncation(tmp_path):
    from integrations.media_workflows.search_expansion import SearchShareExpander

    path = tmp_path / "search.db"
    await apply_migrations(path)
    db = await Db.open(path)
    secrets = SecretsStore(db, MediaSecretVault.initialize(path))
    query = SearchQuery("tv", 9, "Example", None, 2025, (1,), (), (), (), ("pan115",), ("share",), False)

    class Share:
        async def page(self, credential, parent, cursor):
            assert credential["share_code"] == "abc" and credential["receive_code"] == "test"
            if parent == "0" and cursor is None:
                return [{"id": "7", "name": "Season 1", "is_dir": True}], "1", False
            if parent == "0":
                return [{"id": "30", "name": "Other movie 2025.mkv", "is_dir": False, "size": 20}], None, True
            return [{"id": "9", "name": "Example S01E03-E04 1080p.mkv", "is_dir": False, "size": 12, "sha1": "f" * 40}], None, True

    try:
        hit = await ResourceNormalizer(secrets, owner_ref="library:default").normalize(
            "https://115.com/s/abc?pwd=test",
            "Example S01E03",
            None,
            query,
            ResourceProvenance("manual", None, None, "1", None, None),
        )
        expander = SearchShareExpander(secrets, Share())
        result = await expander.expand(hit, wall_time_ms() + 10_000, 9, query=query)
        assert result.complete and {item.source_ref["file_id"] for item in result.candidates} == {"9", "30"}
        verified = next(item for item in result.candidates if item.source_ref["file_id"] == "9")
        assert {key.episode for key in verified.evidence.episodes} == {3, 4}
        assert verified.expected_sha1 == "f" * 40
        assert not next(item for item in result.candidates if item.source_ref["file_id"] == "30").evidence.episodes
        partial = await expander.expand(hit, wall_time_ms() + 10_000, 1, query=query)
        assert not partial.complete and partial.error_code == "SEARCH_FILE_BUDGET_EXCEEDED"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_aliyun_folder_links_keep_sibling_hits_distinct_and_expand_only_the_selected_pages(tmp_path):
    import json
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from domain.netdisk_connections.models import CredentialPayload
    from integrations.media_workflows.search_expansion import SearchShareExpander
    from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
    from services.netdisk_rapid.native.registry import NativeProviderRegistry
    from services.netdisk_rapid.provider_detector import ShareProviderDetector
    from services.netdisk_rapid.share_lister import RapidShareLister

    calls = []

    def respond(request):
        payload = json.loads(request.content)
        if request.url.path == "/v2/share_link/get_share_token":
            assert payload["share_id"] == "fixture"
            return httpx.Response(200, json={"share_token": "synthetic"})
        assert request.url.path == "/adrive/v3/file/list"
        parent, cursor = payload["parent_file_id"], payload["marker"]
        calls.append((payload["share_id"], parent, cursor))
        if (parent, cursor) == ("alpha", ""):
            items, next_marker = [], "alpha-next"
        else:
            items, next_marker = [{"file_id": "fixture-" + parent, "parent_file_id": parent, "name": "Film.2024.mkv", "type": "file", "size": 100}], ""
        return httpx.Response(200, json={"items": items, "next_marker": next_marker})

    @asynccontextmanager
    async def lease(provider, *, capability):
        assert (provider, capability) == ("aliyun", "share_read")
        yield CredentialPayload(values={"access_token": "fixture"}, principal_key="fixture")

    path = tmp_path / "aliyun-test.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        secrets = SecretsStore(db, MediaSecretVault.initialize(path))
        query = SearchQuery("movie", 9, "Film", None, 2024, (), (), (), (), ("aliyun",), ("share",), True)
        normalizer = ResourceNormalizer(secrets, owner_ref="library:default")
        provenance = ResourceProvenance("manual", None, None, None, None, None)
        alpha, beta, alias, whole = [
            await normalizer.normalize(url, "Film", None, query, provenance)
            for url in (
                "https://www.alipan.com/s/fixture/folder/alpha",
                "https://www.alipan.com/s/fixture/folder/beta",
                "https://www.aliyundrive.com/s/fixture/folder/alpha",
                "https://www.aliyundrive.com/s/fixture",
            )
        ]
        assert alpha.hit_id == alias.hit_id and len({alpha.hit_id, beta.hit_id, whole.hit_id}) == 3
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = AliyunNativeSourceProvider(http_client=client, credential_resolver=SimpleNamespace(get_default_credential=lease))
            registry = NativeProviderRegistry((provider,))
            lister = RapidShareLister(detector=ShareProviderDetector(), provider_bridges={}, dynamic_manager=None, native_registry=registry)
            expander = SearchShareExpander(secrets, None, SimpleNamespace(share_lister=lister))
            for directory, hit in (("alpha", alpha), ("beta", beta)):
                result = await expander.expand(hit, wall_time_ms() + 5_000, 10, query=query)
                assert result.complete, result
                (leaf,) = result.candidates
                assert leaf.source_ref["file_id"] == "fixture-" + directory
                secret = await secrets.get(leaf.secret_ref, purpose="share_access", owner_ref=leaf.candidate_id, now_ms=wall_time_ms())
                assert secret["scope_root_ref"] == directory
            assert calls == [("fixture", "alpha", ""), ("fixture", "alpha", "alpha-next"), ("fixture", "beta", "")]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_native_share_expansion_stops_provider_pagination_at_the_file_budget(tmp_path):
    from integrations.media_workflows.search_expansion import SearchShareExpander
    from services.netdisk_rapid.facade import NetdiskRapidFacade
    from services.netdisk_rapid.native.providers.pan123 import Pan123NativeSourceProvider
    from services.netdisk_rapid.native.registry import NativeProviderRegistry
    from services.netdisk_rapid.provider_detector import ShareProviderDetector
    from services.netdisk_rapid.share_lister import RapidShareLister

    pages = []

    def response(request):
        assert request.url.params["SharePwd"] == "test"
        page = int(request.url.params["Page"])
        pages.append(page)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "InfoList": [{"FileId": page, "FileName": f"Example.S01E{page:02}.1080p.mkv", "Type": 0, "Size": 1024}],
                    "Next": 0 if page < 8 else -1,
                    "Total": 8,
                },
            },
        )

    path = tmp_path / "native-search.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        secrets = SecretsStore(db, MediaSecretVault.initialize(path))
        query = SearchQuery("tv", 9, "Example", None, 2025, (1,), (), (), (), ("pan123",), ("share",), True)
        hit = await ResourceNormalizer(secrets, owner_ref="library:default").normalize(
            "https://www.123pan.com/s/fixture", "Example.S01E01", "test", query, ResourceProvenance("manual", None, None, None, None, None)
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
            registry = NativeProviderRegistry((Pan123NativeSourceProvider(http_client=client),))
            lister = RapidShareLister(detector=ShareProviderDetector(), provider_bridges={}, dynamic_manager=None, native_registry=registry)
            facade = NetdiskRapidFacade(None, None, share_lister=lister, legacy_openlist_frozen=True)
            expander = SearchShareExpander(secrets, None, facade)
            result = await expander.expand(hit, wall_time_ms() + 5_000, 1, query=query)
            assert pages == [1]
            assert (result.complete, result.next_cursor, result.error_code) == (False, "2", "SEARCH_FILE_BUDGET_EXCEEDED")
            (candidate,) = result.candidates
            assert candidate.source_ref["entry_path"] == "/Example.S01E01.1080p.mkv"
            assert candidate.source_ref["entry_ref"] == "1"
            assert candidate.evidence.episodes[0].episode == 1
            assert (await secrets.get(candidate.secret_ref, purpose="share_access", owner_ref=candidate.candidate_id, now_ms=wall_time_ms()))[
                "password"
            ] == "test"

            pages.clear()
            complete = await expander.expand(hit, wall_time_ms() + 5_000, 8, query=query)
            assert (complete.complete, complete.next_cursor, complete.error_code, len(complete.candidates)) == (True, None, None, 8)
            assert pages == list(range(1, 9))

            pages.clear()
            listing = await facade.probe_share(raw_url="https://www.123pan.com/s/fixture", password="test")
            assert listing.total == len(listing.entries) == 8 and pages == list(range(1, 9))
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_id", "url"),
    [
        ("quark", "https://pan.quark.cn/s/fixture"),
        ("uc", "https://drive.uc.cn/s/fixture"),
    ],
)
async def test_quark_and_uc_expand_nested_native_pages_under_one_directory_session(tmp_path, provider_id, url):
    from integrations.media_workflows.search_expansion import SearchShareExpander
    from services.netdisk_rapid.facade import NetdiskRapidFacade
    from services.netdisk_rapid.native.providers.quark_uc import QuarkNativeSourceProvider, UcNativeSourceProvider
    from services.netdisk_rapid.native.registry import NativeProviderRegistry
    from services.netdisk_rapid.provider_detector import ShareProviderDetector
    from services.netdisk_rapid.share_lister import RapidShareLister

    requests = []

    def response(request):
        assert request.headers["cookie"] == "fixture-auth"
        if request.url.path.endswith("/token"):
            requests.append(("session",))
            return httpx.Response(200, json={"status": 200, "code": 0, "data": {"stoken": "fixture-session"}})
        assert request.url.path.endswith("/detail") and request.url.params["stoken"] == "fixture-session"
        parent, page = request.url.params["pdir_fid"], int(request.url.params["_page"])
        requests.append((parent, page))
        files = (
            [("season1", "Season 1", True)]
            if parent == "0"
            else [(str(number), f"Example.S01E{number:02}.1080p.mkv", False) for number in (range(1, 51) if page == 1 else range(51, 52))]
        )
        rows = [
            {"fid": ref, "file_name": name, "pdir_fid": parent, "dir": directory, "size": 1024, "share_fid_token": "fixture-file"}
            for ref, name, directory in files
        ]
        return httpx.Response(200, json={"status": 200, "code": 0, "data": {"list": rows}})

    path = tmp_path / "native-search.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        secrets = SecretsStore(db, MediaSecretVault.initialize(path))
        query = SearchQuery("tv", 9, "Example", None, 2025, (1,), (), (), (), (provider_id,), ("share",), True)
        hit = await ResourceNormalizer(secrets, owner_ref="library:default").normalize(
            url, "Example.S01E01", None, query, ResourceProvenance("manual", None, None, None, None, None)
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
            provider = QuarkNativeSourceProvider if provider_id == "quark" else UcNativeSourceProvider
            registry = NativeProviderRegistry((provider(http_client=client, cookie="fixture-auth"),))
            lister = RapidShareLister(detector=ShareProviderDetector(), provider_bridges={}, dynamic_manager=None, native_registry=registry)
            facade = NetdiskRapidFacade(None, None, share_lister=lister, legacy_openlist_frozen=True)
            expander = SearchShareExpander(secrets, None, facade)
            result = await expander.expand(hit, wall_time_ms() + 5_000, 51, query=query)
            assert (result.complete, len(result.candidates)) == (True, 51)
            assert requests == [("session",), ("0", 1), ("session",), ("season1", 1), ("season1", 2)]
            last = result.candidates[-1]
            assert last.source_ref["entry_path"] == "/Season 1/Example.S01E51.1080p.mkv"
            assert last.source_ref["entry_ref"] == "51" and last.evidence.episodes[0].episode == 51

            requests.clear()
            partial = await expander.expand(hit, wall_time_ms() + 5_000, 50, query=query)
            assert (partial.complete, partial.next_cursor, partial.error_code, len(partial.candidates)) == (False, "2", "SEARCH_FILE_BUDGET_EXCEEDED", 50)
            assert requests == [("session",), ("0", 1), ("session",), ("season1", 1)]
    finally:
        await db.close()
