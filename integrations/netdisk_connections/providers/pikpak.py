from __future__ import annotations

from collections.abc import Mapping

from domain.netdisk_connections.enums import AuthMethod
from domain.netdisk_connections.models import AuthMethodDescriptor, HealthResult
from ports.netdisk_connections import ProviderAuthError

from .generic import GenericHttpAuthProvider, secret_field
from .http import maybe_await, response_json, status_error


class PikPakAuthProvider(GenericHttpAuthProvider):
    provider_id = "pikpak"
    display_name = "PikPak"
    principal_hint = "PikPak 账号"
    auth_method = AuthMethod.REFRESH_TOKEN
    credential_fields = (secret_field("refresh_token"),)
    token_url = "https://user.mypikpak.net/v1/auth/token"
    health_url = "https://user.mypikpak.net/v1/user/me"
    client_id_default = "YUMx5nI8ZU8Ap8pm"
    verified_capabilities = {
        "account_connection": True,
        "source_tree": True,
        "source_content": True,
    }
    method_descriptors = (AuthMethodDescriptor(AuthMethod.REFRESH_TOKEN, "secret_form", credential_fields),)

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
            response = await maybe_await(client.get(self.health_url, headers=self._headers(values), follow_redirects=False))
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
        # User.status is an account state (ACTIVE), not a generic API status.
        if error_code := self._health_response_error({key: value for key, value in raw.items() if key != "status"}):
            if error_code == "AUTH_PROVIDER_UNAVAILABLE" and raw.get("error_code") in (16, "16"):
                error_code = "AUTH_PROVIDER_UNAUTHORIZED"
            raise ProviderAuthError(error_code)
        if "status" in raw and raw["status"] != "ACTIVE":
            return self._unavailable(), None
        # Identity comes only from /user/me, not token claims or nested aliases.
        principal = raw.get("sub")
        if not isinstance(principal, str) or not principal or len(principal) > 256 or not principal.isprintable() or any(char.isspace() for char in principal):
            return self._unavailable(), None
        return HealthResult(
            True,
            "OK",
            f"{self.display_name} account is healthy",
            checked_at=self._now(),
            capabilities=self._verified_capabilities(values),
        ), principal


__all__ = ["PikPakAuthProvider"]
