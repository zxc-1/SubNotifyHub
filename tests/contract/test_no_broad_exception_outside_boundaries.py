import ast
from pathlib import Path

# 锚定到 repo root，避免依赖进程 CWD：当同进程内其它测试改了工作目录又未还原时，
# 相对路径 Path("services") 会扫错目录树，导致与 baseline 不符的伪失败。
REPO_ROOT = Path(__file__).resolve().parents[2]

BASELINE_PATH = REPO_ROOT / "tools/baselines/broad_exception_paths.txt"

SCAN_ROOTS = (
    Path("services"),
    Path("application/usecases"),
    Path("web_access/executors"),
)
SCAN_FILES = (
    Path("admin/routes_config.py"),
    Path("core/services/dashboard_health.py"),
    Path("crawler/db/sqlite.py"),
    Path("tg_bot/app/parse_urls.py"),
    Path("tg_bot/common/parser_share.py"),
    Path("tg_bot/features/share/callback_commit_stages.py"),
    Path("tg_bot/features/share/callbacks.py"),
)

TRACKED_PATH_REASONS = {}

PATH_REASON_PREFIXES = (
    ("application/usecases/ingest_emby_webhook.py::", "入库 webhook shadow-outbox 容错边界"),
    ("application/usecases/ingest_emby_webhook_support.py::", "入库 webhook shadow-outbox 容错边界"),
    ("application/usecases/share_resolver/", "share resolver 兼容/候选恢复热点"),
    ("services/admin_auth/usecases.py::", "管理员认证 best-effort 边界"),
    ("services/admin_config/usecases.py::", "管理员配置读写边界"),
    ("services/admin_config/hdhive_accounts.py::", "管理员配置 HDHive 账户展示边界"),
    ("admin/routes_config.py::", "管理员配置路由兼容/状态探测边界"),
    ("core/services/dashboard_health.py::", "dashboard health 探活降级边界"),
    ("crawler/db/sqlite.py::", "crawler SQLite adapter fail-fast / cleanup / capability 边界"),
    ("services/cloud115/usecases.py::", "Cloud115 服务边界恢复点"),
    ("services/crawler/", "crawler 编排/查询容错边界"),
    ("services/dashboard/usecases.py::", "dashboard 聚合 fallback 边界"),
    ("services/dedup/api/", "dedup API 展示层兼容边界"),
    ("services/dedup/bootstrap.py::", "dedup 单例/客户端重置边界"),
    ("services/dedup/client_registry.py::", "dedup 客户端注册表重置边界"),
    ("services/dedup/factory.py::", "dedup 外部依赖工厂边界"),
    ("services/dedup/config_provider.py::", "dedup 外部依赖配置边界"),
    ("services/dedup/cloud115_gateway.py::", "dedup Cloud115 网关恢复边界"),
    ("services/dedup/emby_gateway.py::", "dedup Emby 网关恢复边界"),
    ("services/dedup/integrations/", "dedup 集成适配边界"),
    ("services/dedup/services/", "dedup 服务恢复/适配边界"),
    ("services/dedup/stores/", "dedup 存储兼容边界"),
    ("services/dedup/utils/", "dedup 重试/工具边界"),
    ("services/forward/usecases.py::", "forward 状态探测边界"),
    ("services/hdhive/checkin_runner.py::", "HDHive 签到执行边界"),
    ("services/hotlist/usecases.py::", "热榜 usecase fallback 边界"),
    ("services/mediahelp/usecases.py::", "mediahelp usecase fallback 边界"),
    ("services/media_workflows/db.py::", "原生媒体事务提交后的投影回调隔离边界：回调失败不影响已提交事件"),
    ("services/media_workflows/jobs/delivery.py::", "原生媒体通知投递结果不确定时落 unknown，防止自动重发"),
    ("services/media_workflows/jobs/runner.py::", "原生媒体任务处理器顶层失败落库边界"),
    ("services/media_workflows/jobs/scheduler.py::", "原生媒体定时调度逐计划隔离边界：一个计划处理出错只跳过这一轮，不挡其他计划"),
    ("services/media_workflows/jobs/task_center.py::", "任务中心外部执行器动作结果不确定边界"),
    ("services/media_workflows/runtime.py::", "原生媒体后台循环兜底边界：Emby 同步失败记入同步状态，定时调度出错记日志后下一轮再跑"),
    ("services/media_workflows/search/coordinator.py::", "订阅搜索逐来源隔离边界：单个来源失败不影响其他来源"),
    ("services/media_workflows/search/resource_access.py::", "资源解锁派发后结果不确定时落 unknown，避免重复解锁"),
    ("services/media_workflows/search/telegram_sessions.py::", "Telegram 用户会话 SDK 异常归类为稳定错误码并落状态"),
    ("services/netdisk_rapid/dynamic_storage.py::", "PowerList 临时 storage 初始化回滚失败记录边界"),
    ("services/netdisk_rapid/ingest_executor.py::", "115 入库成功后的受管中转清理边界"),
    ("services/netdisk_rapid/media_enrichment.py::", "秒传媒体信息装饰展示层降级边界"),
    ("services/netdisk_rapid/managed_source_cleaner.py::", "受管中转 release 与清理失败记录边界"),
    ("services/netdisk_rapid/runtime_factory.py::", "秒传运行时工厂 WebSocket 推送回调边界"),
    ("services/netdisk_rapid/task_runner.py::", "秒传任务执行失败落库边界"),
    ("services/netdisk_rapid/worker.py::", "秒传后台任务消费兜底边界"),
    ("services/netdisk_rapid/batch_coordinator.py::", "秒传批量展开后台消费兜底边界"),
    ("services/pages/dashboard/", "dashboard provider/assembler 降级边界"),
    ("services/pages/dashboard_discovery_loader.py::", "dashboard discovery 降级边界"),
    ("services/pages/dashboard_recent_loader.py::", "dashboard recent 降级边界"),
    ("services/pages/dashboard_service_loader.py::", "dashboard service 聚合降级边界"),
    ("services/pages/dashboard_watch_loader.py::", "dashboard watch 降级边界"),
    ("services/pages/usecases.py::", "页面 usecase 展示层降级边界"),
    ("services/pages/view_models.py::", "页面 view-model best-effort 边界"),
    ("services/runtime/usecases.py::", "runtime 配置恢复边界"),
    ("services/settings/usecases.py::", "settings 读取/写入边界"),
    ("services/tgbot/usecases.py::", "TG Bot 服务编排边界"),
    ("tg_bot/app/parse_urls.py::", "URL 解析入口降级边界"),
    ("tg_bot/common/parser_share.py::", "分享链接解析兼容/降级边界"),
    ("tg_bot/features/share/callback_commit_stages.py::", "TG 分享回调提交阶段 best-effort / 降级 / 后台任务边界"),
    ("tg_bot/features/share/callbacks.py::", "TG 分享回调 best-effort / 降级 / 后台任务边界"),
    ("services/ui_prefs/usecases.py::", "UI 偏好 fallback 边界"),
    ("web_access/executors/http_executor.py::", "web-access HTTP executor 边界"),
    ("web_access/executors/stealth_backends/", "stealth backend 容错边界"),
    ("web_access/executors/stealth_executor.py::", "stealth executor 编排边界"),
)


def _owner_name(parents: dict[ast.AST, ast.AST], node: ast.AST) -> str:
    current = node
    while current in parents:
        current = parents[current]
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current.name
    return "<module>"


def _scan_broad_exception_blocks() -> list[str]:
    offenders: list[str] = []
    paths: list[Path] = []
    for root in SCAN_ROOTS:
        paths.extend((REPO_ROOT / root).rglob("*.py"))
    paths.extend(REPO_ROOT / path for path in SCAN_FILES if (REPO_ROOT / path).exists())

    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is not None and getattr(node.type, "id", "") == "Exception":
                offenders.append(f"{path.relative_to(REPO_ROOT).as_posix()}::{_owner_name(parents, node)}")
    return sorted(set(offenders))


def _load_baseline() -> list[str]:
    if not BASELINE_PATH.exists():
        return []
    return [line.strip() for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def _reason_for_path(path: str) -> str | None:
    if path in TRACKED_PATH_REASONS:
        return TRACKED_PATH_REASONS[path]
    for prefix, reason in PATH_REASON_PREFIXES:
        if path.startswith(prefix):
            return reason
    return None


def test_broad_exception_scan_matches_committed_baseline() -> None:
    assert _scan_broad_exception_blocks() == _load_baseline()


def test_tracked_broad_exception_paths_have_human_reason() -> None:
    assert all(reason.strip() for reason in TRACKED_PATH_REASONS.values())
    assert all(reason.strip() for _, reason in PATH_REASON_PREFIXES)


def test_tracked_broad_exception_paths_keep_exact_reason_mapping() -> None:
    baseline = set(_load_baseline())
    assert "web_access/executors/stealth_backends/cloak_backend.py::run" not in baseline
    assert TRACKED_PATH_REASONS == {}


def test_crawler_usecases_is_not_boundary_allowlist_target() -> None:
    assert "services/crawler/usecases.py::query_cd2_health" not in _load_baseline()


def test_cloak_backend_is_not_boundary_allowlist_target() -> None:
    assert "web_access/executors/stealth_backends/cloak_backend.py::run" not in _load_baseline()


def test_parse_urls_is_scanned_by_broad_exception_contract() -> None:
    assert Path("tg_bot/app/parse_urls.py") in SCAN_FILES


def test_parse_urls_boundary_reason_has_human_mapping() -> None:
    assert _reason_for_path("tg_bot/app/parse_urls.py::_process_one") == "URL 解析入口降级边界"


def test_share_callbacks_is_scanned_by_broad_exception_contract() -> None:
    assert Path("tg_bot/features/share/callbacks.py") in SCAN_FILES


def test_share_callbacks_boundary_reason_has_human_mapping() -> None:
    assert _reason_for_path("tg_bot/features/share/callbacks.py::_share_pick_commit_job") == "TG 分享回调 best-effort / 降级 / 后台任务边界"


def test_share_callback_commit_stages_is_scanned_by_broad_exception_contract() -> None:
    assert Path("tg_bot/features/share/callback_commit_stages.py") in SCAN_FILES


def test_share_callback_commit_stages_boundary_reason_has_human_mapping() -> None:
    assert (
        _reason_for_path("tg_bot/features/share/callback_commit_stages.py::scan_share_best_candidate")
        == "TG 分享回调提交阶段 best-effort / 降级 / 后台任务边界"
    )


def test_dashboard_health_is_scanned_by_broad_exception_contract() -> None:
    assert Path("core/services/dashboard_health.py") in SCAN_FILES


def test_dashboard_health_boundary_reason_has_human_mapping() -> None:
    assert _reason_for_path("core/services/dashboard_health.py::_check_emby") == "dashboard health 探活降级边界"


def test_crawler_sqlite_is_scanned_by_broad_exception_contract() -> None:
    assert Path("crawler/db/sqlite.py") in SCAN_FILES


def test_crawler_sqlite_boundary_reason_has_human_mapping() -> None:
    assert _reason_for_path("crawler/db/sqlite.py::_ensure_sqlite_capabilities") == "crawler SQLite adapter fail-fast / cleanup / capability 边界"


def test_broad_exception_baseline_entries_have_reason_coverage() -> None:
    missing = [path for path in _load_baseline() if not _reason_for_path(path)]
    assert missing == []


def test_ci_contract_step_runs_broad_exception_baseline() -> None:
    content = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "python -m tools.guardrail_targets pr-gate-contract" in content
