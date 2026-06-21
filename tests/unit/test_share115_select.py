from integrations.share115.share115_models import ShareFile
from integrations.share115.share115_select import is_bad_video_name, pick_best_video_file


def test_pick_best_video_file_does_not_treat_sp_inside_title_as_special() -> None:
    main = ShareFile(file_id="main", name="Spider.Man.2024.mkv", size=1_000)
    extra = ShareFile(file_id="extra", name="Behind.the.Scenes.mp4", size=2_000)

    assert is_bad_video_name(main.name) is False
    assert pick_best_video_file([main, extra]) is main
