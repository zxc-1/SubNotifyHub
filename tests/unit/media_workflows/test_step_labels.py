"""Chinese names for job steps and progress phases; the step keys themselves stay internal."""

import pytest

from services.media_workflows.jobs.step_labels import maintenance_operation_label, step_label


@pytest.mark.parametrize(
    ("key", "label"),
    [
        ("maintenance_targets", "准备维护目标"),
        ("maintenance:job-1:0123abcd", "维护操作"),
        ("legacy_preview", "生成导入预览"),
        ("search", "搜索资源"),
        ("search.2", "搜索资源（第 2 次尝试）"),
        ("organize.1.review.1", "整理文件（复核后重做）"),
        ("organize.2.review.3", "整理文件（第 2 次尝试，复核后重做）"),
        ("inventory_library.1", "扫描订阅目录"),
        ("select.reconciled", "核对选中的资源"),
        ("source.3", "搜索第 3 个来源"),
        ("source.1.2", "搜索第 1 个来源（第 2 次尝试）"),
        ("write.1", "写入 STRM 文件"),
        ("organize:root-a:plan", "生成整理计划"),
        ("strm:profile_1", "生成 STRM"),
        ("receive_0123456789abcdef01234567", "提交转存"),
        ("receive_0123456789abcdef01234567:old:file-9", "删除被替换的旧版本"),
        ("job-1:replacement:action_0:name", "新版本改成正式文件名"),
        ("action_0", "整理操作 1"),
        ("entry:2", "处理第 3 项"),
        ("job-1:remove:0", "删除第 1 个文件"),
        ("cleanup_claim:1", "登记待清理的第 2 个文件"),
        ("playroot:job-1:0", "创建第 1 级播放目录"),
        ("delete_stage_cid", "删除播放暂存目录"),
        ("stage_cleanup", "删除整理用的暂存目录"),
        ("delete_cid", "删除播放副本"),
        ("subscription:sub-1", "运行订阅"),
        ("send:1", "发送消息"),
        ("something_new", "其他步骤"),
        ("something_new.2", "其他步骤"),
    ],
)
def test_step_keys_get_chinese_names(key, label):
    assert step_label(key) == label


def test_a_handler_can_name_its_own_step_and_the_name_is_redacted():
    assert step_label("maintenance:job-1:0123abcd", {"label": "清空回收站：账号一"}) == "清空回收站：账号一"
    assert step_label("maintenance:job-1:0123abcd", {"label": "打开 https://example.test/a"}) == "打开 [已隐藏]"
    assert step_label("maintenance:job-1:0123abcd", {"label": 7}) == "维护操作"
    assert step_label("maintenance:job-1:0123abcd", {"label": "  "}) == "维护操作"


def test_maintenance_operations_are_named_by_what_they_do_and_their_target():
    assert maintenance_operation_label({"operation": "recycle", "name": "账号一"}) == "清空回收站：账号一"
    assert maintenance_operation_label({"operation": "poster", "name": "Emby / 电影"}) == "刷新海报：Emby / 电影"
    assert maintenance_operation_label({"operation": "unknown", "name": "账号一"}) == "维护操作：账号一"
    assert maintenance_operation_label({"operation": "recycle", "name": "打开 https://example.test/a"}) == "清空回收站：打开 [已隐藏]"
    for unnamed in ({"operation": "recycle"}, {"operation": "recycle", "name": "  "}, {"operation": "recycle", "name": 7}):
        assert maintenance_operation_label(unnamed) is None
