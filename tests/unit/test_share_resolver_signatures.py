from application.usecases.share_resolver.signatures import compute_share_file_sig_v1, compute_share_file_sig_v2


def test_share_file_signatures_tolerate_malformed_numeric_fields():
    best = {
        "filename": "Demo.mkv",
        "best_file_id": "fid-1",
        "best_size": "not-a-size",
        "video_count": "many",
        "share_title": "Demo",
        "hint_name": "Demo",
    }

    sig_v1 = compute_share_file_sig_v1(share_code="sc", receive_code="rc", best=best)
    sig_v2 = compute_share_file_sig_v2(share_code="sc", receive_code="rc", best=best)

    assert len(sig_v1) == 40
    assert sig_v2.startswith("v2:")
