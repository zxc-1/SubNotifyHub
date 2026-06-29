from __future__ import annotations


def test_hdhive_signed_api_matches_wasm_signature_sample() -> None:
    from tg_bot.features.hdhive.signed_api import derive_hdhive_signing_key, sign_hdhive_request

    private_key = bytes(range(1, 33))
    server_pub = bytes.fromhex("0909090909090909090909090909090909090909090909090909090909090940")
    cid = "cid-test"

    key = derive_hdhive_signing_key(private_key=private_key, server_pub=server_pub, cid=cid)
    assert key.hex() == "dbcac4ba662992e3683581d805499ee235c3d2a32ce575386e69310d518f5b5c"

    sig = sign_hdhive_request(
        signing_key=key,
        method="POST",
        path="/api/customer/user/checkin",
        ts="1234567890",
        nonce="00112233445566778899aabbccddeeff",
        body=b"{}",
        cid=cid,
        user_id="42",
    )

    assert sig == "aef4b2e8e747dcdefd92dd3cd031d027dd7b5311ef12c3b61efd98c7bee951f9"


def test_checkin_normalize_treats_signed_api_already_response_as_already() -> None:
    from tg_bot.features.hdhive.checkin import _normalize_checkin_payload

    result = _normalize_checkin_payload(
        {
            "success": False,
            "message": "签到失败",
            "description": "你已经签到过了，明天再来吧",
            "code": "400",
        }
    )

    assert result["ok"] is True
    assert result["kind"] == "already"
