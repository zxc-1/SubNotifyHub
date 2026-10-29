from __future__ import annotations

import base64
import io

from services.netdisk_rapid.errors import NetdiskRapidError


def qr_svg_data_uri(content: str) -> str:
    """Encode ``content`` as a scannable QR SVG data URI (white background)."""

    try:
        import qrcode
        from qrcode.image.svg import SvgPathFillImage
    except ImportError as exc:  # qrcode ships via requirements.lock (p115client)
        raise NetdiskRapidError("LOGIN_QR_RENDER_UNAVAILABLE", "QR renderer is not installed") from exc
    image = qrcode.make(content, image_factory=SvgPathFillImage, box_size=10, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def png_data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


__all__ = ["png_data_uri", "qr_svg_data_uri"]
