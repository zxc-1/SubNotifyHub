import pytest

from domain.media_workflows.errors import MediaWorkflowError


def test_hdhive_re0_url_classification_does_not_match_lookalike_domains():
    from integrations.hdhive.urls import parse_hdhive_url

    assert parse_hdhive_url("https://re0.me/tv/example").slug == "example"
    assert parse_hdhive_url("https://hdhive.com/resource/test").kind == "resource"
    for url in (
        "https://hdhive.com.evil.invalid/movie/a",
        "https://evil.invalid/https://re0.me/movie/a",
        "https://re0.me:9000/movie/a",
        "https://re0.me/movie/a/b",
        "https://admin@re0.me/movie/a",
    ):
        assert parse_hdhive_url(url) is None


@pytest.mark.asyncio
async def test_unverified_re0_host_cannot_receive_access_tokens():
    from integrations.hdhive.openapi import HDHiveApplication, HDHiveOpenAPI

    async def request(*args, **kwargs):
        pytest.fail("unverified origin must not receive a request")

    app = HDHiveApplication("https://re0.me", "client", "test-app-secret", "https://app.invalid/redirect")
    api = HDHiveOpenAPI(request=request)
    with pytest.raises(MediaWorkflowError) as exc:
        await api.resources(app, "test-access-token", "tv", 99)
    assert exc.value.code == "SEARCH_PROTOCOL_UNVERIFIED"


@pytest.mark.asyncio
async def test_parked_hdhive_domain_never_receives_app_secret_or_tokens():
    """hdhive.com 已是在售的停放页：旧链接照样认，但即使被列进已核实的地址，也不能把应用密钥和令牌发过去。"""
    from integrations.hdhive.openapi import HDHiveApplication, HDHiveOpenAPI

    async def request(*args, **kwargs):
        pytest.fail("the parked legacy domain must not receive a request")

    api = HDHiveOpenAPI(verified_base_urls=("https://hdhive.com", "https://www.hdhive.com", "https://re0.me"), request=request)
    assert api.verified("https://re0.me")
    for base_url in ("https://hdhive.com", "https://www.hdhive.com", "https://hdhive.com/"):
        assert not api.verified(base_url)
        app = HDHiveApplication(base_url, "client", "test-app-secret", "https://app.invalid/redirect")
        with pytest.raises(MediaWorkflowError) as exc:
            await api.resources(app, "test-access-token", "tv", 99)
        assert exc.value.code == "SEARCH_PROTOCOL_UNVERIFIED"
        with pytest.raises(MediaWorkflowError) as exc:
            api.authorization_url(app, "state")
        assert exc.value.code == "SEARCH_PROTOCOL_UNVERIFIED"


@pytest.mark.asyncio
async def test_re0_refuses_to_unlock_an_already_owned_resource_without_readable_link():
    from types import SimpleNamespace

    from domain.media_workflows.library import MediaEvidence
    from domain.media_workflows.search import ResourceHit, ResourceProvenance
    from integrations.media_workflows.re0_search import Re0Source
    from services.media_workflows.config import SearchConfig

    class API:
        async def detail(self, *args):
            return {"slug": "a", "is_unlocked": True, "unlock_points": 0}

        async def unlock(self, *args):
            pytest.fail("Already owned resource must never trigger an unlock POST")

    class Account:
        api = API()

        async def credentials(self, **kwargs):
            return SimpleNamespace(app=None, access_token="fixture", account_key="same", scopes=("unlock",))

    hit = ResourceHit(
        "test",
        "share",
        "locked",
        "pan115",
        {"resource_id": "a", "source_account_key": "same", "estimated_unlock_cost": 0},
        None,
        MediaEvidence("Test", None, (), {}, 0, ()),
        9,
        "movie",
        (ResourceProvenance("re0", None, None, None, 1, None),),
    )
    with pytest.raises(MediaWorkflowError) as exc:
        await Re0Source(SearchConfig(), Account(), None, generation=0).resolve(hit, "once", 0)
    assert exc.value.code == "SEARCH_ACCESS_LOOKUP_UNVERIFIED"
