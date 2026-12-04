"""Name subscription checkpoints within an attempt and an explicit inventory review."""


def subscription_step_key(name: str, attempt_no: int, payload: dict) -> str:
    review = payload.get("inventory_review") or {}
    if name != "search" and review.get("attempt_no") == attempt_no:
        return f"{name}.{attempt_no}.review.{review['revision']}"
    return f"{name}.{attempt_no}" if attempt_no > 1 or name in {"inventory_library", "delivery_library"} else name
