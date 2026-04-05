from __future__ import annotations

from .models import ForwardSubscribePayload


class PayloadNormalizer:
    """订阅请求轻量归一化。"""

    def normalize(self, payload: ForwardSubscribePayload) -> ForwardSubscribePayload:
        if isinstance(payload, ForwardSubscribePayload):
            return payload
        return ForwardSubscribePayload.model_validate(payload)
