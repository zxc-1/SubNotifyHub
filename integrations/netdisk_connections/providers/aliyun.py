from __future__ import annotations

from collections.abc import Mapping

from domain.netdisk_connections.enums import AuthMethod
from domain.netdisk_connections.models import AuthMethodDescriptor, HealthResult
from ports.netdisk_connections import ProviderAuthError

from .generic import GenericHttpAuthProvider, secret_field
from .http import maybe_await, response_json, status_error


class AliyunAuthProvider(GenericHttpAuthProvider):
    provider_id = "aliyun"
    display_name = "阿里云盘"
    principal_hint = "阿里云盘账号"
    auth_method = AuthMethod.REFRESH_TOKEN
    credential_fields = (secret_field("refresh_token"),)
    token_url = "https://auth.alipan.com/v2/account/token"
    health_url = "https://api.alipan.com/v2/user/get"
    health_http_method = "post"
    verified_capabilities = {
        "account_connection": True,
        "source_tree": True,
        "source_content": True,
        "source_cleanup": True,
    }
    method_descriptors = (AuthMethodDescriptor(AuthMethod.REFRESH_TOKEN, "secret_form", credential_fields),)

    def _token_response_error(self, raw: Mapping[str, object]) -> str | None:
        return super()._token_response_error(self._response_markers(raw))

    def _health_response_error(self, raw: Mapping[str, object]) -> str | None:
        return super()._health_response_error(self._response_markers(raw))

    @staticmethod
    def _response_markers(raw: Mapping[str, object]) -> dict[str, object]:
        markers = dict(raw)
        # Web responses expose the account status and an empty OAuth state,
        # not a generic success envelope. Keep all other failure markers.
        if markers.get("status") == "enabled":
            markers.pop("status")
            if markers.get("state") == "":
                markers.pop("state")
        return markers

    async def _health_probe(self, values: Mapping[str, str]) -> tuple[HealthResult, str | None]:
        try:
            client = await self._client()
            if client is None:
                return self._unavailable(), None
            probe = getattr(client, "health", None) or getattr(client, "probe", None)
            if callable(probe):
                try:
                    raw = await maybe_await(probe(dict(values)))
                except TypeError:
                    raw = await maybe_await(probe(values))
                return self._parse_health(raw, values)
            if not values.get("access_token"):
                return self._unavailable(), None
            response = await maybe_await(client.post(self.health_url, headers=self._headers(values), json={}, follow_redirects=False))
            status = getattr(response, "status_code", 200)
            if not isinstance(status, int) or isinstance(status, bool):
                return self._unavailable(), None
            if error_code := status_error(status):
                raise ProviderAuthError(error_code)
            if status != 200:
                return self._unavailable(), None
            return self._parse_web_health(await response_json(response), values)
        except ProviderAuthError as exc:
            return HealthResult(False, exc.code, f"{self.display_name} account health failed", checked_at=self._now()), None
        except Exception:
            return self._unavailable(), None

    def _parse_web_health(self, raw: object, values: Mapping[str, str]) -> tuple[HealthResult, str | None]:
        if not isinstance(raw, Mapping):
            return self._unavailable(), None
        if error_code := self._health_response_error(raw):
            raise ProviderAuthError(error_code)
        # The web API returns a top-level user_id without a success envelope.
        # Do not substitute a cached principal, nested alias or credential hash.
        principal = raw.get("user_id")
        if not isinstance(principal, str) or not principal or len(principal) > 256 or not principal.isprintable() or any(char.isspace() for char in principal):
            return self._unavailable(), None
        return HealthResult(
            True,
            "OK",
            f"{self.display_name} account is healthy",
            checked_at=self._now(),
            capabilities=self._verified_capabilities(values),
        ), principal


__all__ = ["AliyunAuthProvider"]
