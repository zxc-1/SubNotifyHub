from __future__ import annotations

from collections.abc import Mapping

from domain.netdisk_connections.enums import AuthMethod
from domain.netdisk_connections.models import AuthMethodDescriptor, CredentialFieldDescriptor, HealthResult
from ports.netdisk_connections import ProviderAuthError

from .generic import GenericHttpAuthProvider, secret_field
from .http import maybe_await, response_json, status_error


class ThunderAuthProvider(GenericHttpAuthProvider):
    provider_id = "thunder"
    display_name = "迅雷网盘"
    principal_hint = "迅雷网盘账号"
    auth_method = AuthMethod.REFRESH_TOKEN
    credential_fields = (
        secret_field("refresh_token"),
        CredentialFieldDescriptor("temp_dir_id", required=True, secret=False, max_length=512),
    )
    token_url = "https://xluser-ssl.xunlei.com/v1/auth/token"
    health_url = "https://xluser-ssl.xunlei.com/v1/user/me"
    client_id_default = "ZUBzD9J_XPXfn7f7"
    verified_capabilities = {
        "account_connection": True,
        "source_tree": True,
        "source_content": True,
        "source_cleanup": True,
    }
    method_descriptors = (AuthMethodDescriptor(AuthMethod.REFRESH_TOKEN, "secret_form", credential_fields),)

    async def _health_probe(self, values: Mapping[str, str]) -> tuple[HealthResult, str | None]:
        try:
            client = await self._client()
            if client is None:
                return self._unavailable(), None
            if callable(getattr(client, "health", None)) or callable(getattr(client, "probe", None)):
                return await super()._health_probe(values)
            if not values.get("access_token"):
                return self._unavailable(), None
            response = await maybe_await(client.get(self.health_url, headers=self._headers(values), follow_redirects=False))
            status = getattr(response, "status_code", None)
            if type(status) is not int or status != 200:
                raise ProviderAuthError(status_error(status) or "AUTH_PROVIDER_UNAVAILABLE")
            raw = await response_json(response)
            if not isinstance(raw, Mapping):
                return self._unavailable(), None
            if error_code := self._health_response_error({key: value for key, value in raw.items() if key != "status"}):
                raise ProviderAuthError(error_code)
            if "status" in raw and raw["status"] != "ACTIVE":
                return self._unavailable(), None
            # Only the authenticated user endpoint can establish identity. Do
            # not use token claims, arbitrary aliases or a credential hash.
            candidates = [raw[key] for key in ("sub", "user_id") if key in raw]
            data = raw.get("data")
            if isinstance(data, Mapping):
                candidates.extend(data[key] for key in ("sub", "user_id") if key in data)
            if (
                not candidates
                or any(
                    not isinstance(value, str) or not value or len(value) > 256 or not value.isprintable() or any(char.isspace() for char in value)
                    for value in candidates
                )
                or any(value != candidates[0] for value in candidates[1:])
            ):
                return self._unavailable(), None
            return HealthResult(
                True,
                "OK",
                f"{self.display_name} account is healthy",
                checked_at=self._now(),
                capabilities=self._verified_capabilities(values),
            ), candidates[0]
        except ProviderAuthError as exc:
            return HealthResult(False, exc.code, f"{self.display_name} account health failed", checked_at=self._now()), None
        except Exception:
            return self._unavailable(), None


__all__ = ["ThunderAuthProvider"]
