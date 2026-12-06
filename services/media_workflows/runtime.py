"""Compose the native media application and supervise its workers in this process."""

import asyncio
import logging
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.media_workflows.analysis import AnalysisCommands
from application.usecases.media_workflows.automations import AutomationTasks
from application.usecases.media_workflows.bot_organization import BotOrganization
from application.usecases.media_workflows.cloud_accounts import CloudAccounts
from application.usecases.media_workflows.configuration import ConfigurationCommands
from application.usecases.media_workflows.deliveries import DeliveryCommands
from application.usecases.media_workflows.directory_actions import DirectoryActions
from application.usecases.media_workflows.emby_deletions import EmbyDeletions
from application.usecases.media_workflows.emby_servers import EmbyServers
from application.usecases.media_workflows.jobs import JobCommands
from application.usecases.media_workflows.library import LibraryCommands
from application.usecases.media_workflows.manual_resource import ManualResourceCommands
from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
from application.usecases.media_workflows.offline_jobs import OfflineJobs
from application.usecases.media_workflows.organization import OrganizationCommands
from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
from application.usecases.media_workflows.previews import PlanBuilders
from application.usecases.media_workflows.scans import ScanWorkflow
from application.usecases.media_workflows.search import SearchUsecase
from application.usecases.media_workflows.share_playback import SharePlayback
from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
from application.usecases.media_workflows.strm_conversion import StrmConversionCommands
from application.usecases.media_workflows.subscription_lifecycle import SubscriptionLifecycle
from application.usecases.media_workflows.subscription_organizer import SubscriptionOrganizer
from application.usecases.media_workflows.subscription_pipeline import SubscriptionPipeline
from application.usecases.media_workflows.subscriptions import SubscriptionUsecase
from application.usecases.media_workflows.telegram_commands import TelegramCommandTasks
from application.usecases.media_workflows.transfer_jobs import TransferCoordinator
from application.usecases.subscription_entrypoints import clear_native_subscription_backend, set_native_subscription_backend
from core.data_paths import resolve_file_with_data_fallback
from core.task_registry import TaskRegistry
from domain.media_workflows.errors import MediaWorkflowError
from integrations.hdhive.openapi import HDHiveOpenAPI
from integrations.hdhive.urls import parse_hdhive_url
from integrations.media_workflows.credentials import credential_ref, read_cloud115_cookie
from integrations.media_workflows.life_events import Pan115LifeEvents
from integrations.media_workflows.pan115_drive import Pan115Drive
from integrations.media_workflows.pan115_offline import Pan115OfflineAdapter
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
from integrations.media_workflows.playback_http import PlaybackHttp
from integrations.media_workflows.postprocess import EmbyRefreshAdapter, NativeNotificationAdapter
from integrations.media_workflows.rapid_transfer import RapidTransferAdapter
from integrations.media_workflows.re0_search import Re0Source
from integrations.media_workflows.search_expansion import SearchShareExpander
from integrations.media_workflows.search_sites import SearchSites
from integrations.media_workflows.search_sources import BuiltinSearchSources
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.share_sources import ShareSources
from integrations.media_workflows.telegram_http import telegram_http_get
from integrations.media_workflows.tmdb import TmdbAdapter
from integrations.telegram_client import tg_call_json
from notifier.tracked_delivery import TrackedDelivery
from services.media_workflows.accounts import AccountDrives
from services.media_workflows.business_log import MediaBusinessLog
from services.media_workflows.capabilities import binding_dependencies, build_capabilities
from services.media_workflows.config import MediaConfig
from services.media_workflows.db import Db
from services.media_workflows.jobs.delivery import OutboxDispatcher
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.retention import RetentionService, runtime_maintenance_guard
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.jobs.scheduler import Scheduler
from services.media_workflows.jobs.task_center import RapidTaskCenter, TaskCenter
from services.media_workflows.library.analyzer import Analyzer
from services.media_workflows.library.matcher import MediaMatcher
from services.media_workflows.library.organizer import Organizer
from services.media_workflows.library.planner import OrganizationPlanner
from services.media_workflows.library.scanner import Scanner
from services.media_workflows.library.share_analysis import ShareWorkbench
from services.media_workflows.library.share_receive import ShareReceiveJobs
from services.media_workflows.library.staging import StagingService
from services.media_workflows.life_monitor import LifeMonitor
from services.media_workflows.migration_backup import prepare_database
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.policy import SOURCE_IDS
from services.media_workflows.search.re0_account import Re0AccountService
from services.media_workflows.search.resource_access import ResourceAccessService
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.events import EventStore, timestamp, wall_time_ms
from services.media_workflows.stores.external_tasks import ExternalTaskStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.library import LibraryStore
from services.media_workflows.stores.outbox import OutboxStore
from services.media_workflows.stores.plans import PlanStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.schedules import ScheduleStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.stores.strm import StrmStore
from services.media_workflows.stores.subscriptions import SubscriptionStore
from services.media_workflows.strm.cleanup import StrmCleanup
from services.media_workflows.strm.generator import StrmGenerator
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.play_copies import PlaybackCopies
from services.media_workflows.strm.playback import PlaybackService
from services.media_workflows.strm.writer import ArtifactWriter
from services.media_workflows.subscriptions.inventory import InventoryStore

_LOG = logging.getLogger(__name__)
# A tick that failed for a reason other than a busy database waits this long before the next one, so the log is not flooded.
_SCHEDULER_ERROR_BACKOFF_SECONDS = 30


class MediaWorkflowsRuntime:
    def __init__(
        self,
        settings,
        *,
        tasks: TaskRegistry | None = None,
        background: bool = True,
        prepare_storage: bool = True,
        drive_factory=Pan115Drive,
        rapid=None,
        crawler_pool=None,
        dedup_tasks=None,
        notification_settings=None,
    ):
        self.drive_factory = drive_factory
        self.drive = self.playback = None
        self.settings = settings
        self.rapid = rapid
        self.crawler_pool = crawler_pool
        self.dedup_tasks = dedup_tasks
        self.notification_settings = notification_settings or (lambda: self.settings)
        # Size-bounded GET through the saved Telegram proxy; configuration probes reach Telegram and Pansou with it.
        self.http_get = telegram_http_get
        self.native_backend = None
        self.delivery_task: asyncio.Task | None = None
        self.emby_sync_task: asyncio.Task | None = None
        self.life_monitor_task: asyncio.Task | None = None
        self.emby_sync_status = {"last_tick_at": None, "error_code": None, "results": []}
        self._maintenance_lock = ExitStack()
        self.enabled = bool(getattr(settings, "MEDIA_WORKFLOWS_ENABLED", False))
        self.backend = getattr(settings, "MEDIA_SUBSCRIPTION_BACKEND", "mediahelp")
        self.background = background
        # The service creates and upgrades the database and keyring at start; a helper process (the Emby proxy) only opens them.
        self.prepare_storage = prepare_storage
        self.tasks = tasks if tasks is not None else TaskRegistry()
        self.db: Db | None = None
        self.vault: MediaSecretVault | None = None
        self.backend_instance_id: str | None = None
        self.reason = "MEDIA_RUNTIME_UNAVAILABLE" if self.enabled else "MEDIA_WORKFLOWS_DISABLED"
        self.workers: dict[int, asyncio.Task] = {}
        self._worker_target = 0
        self._config_lock = asyncio.Lock()
        self.registry = JobRegistry()
        self.runner: JobRunner | None = None
        self.telegram = None
        self.last_worker_tick: int | None = None
        self.scheduler_last_tick: int | None = None
        self.scheduler_task: asyncio.Task | None = None
        self._shutdown = asyncio.Event()
        self._started = False

    @property
    def ready(self) -> bool:
        return self.db is not None and self.reason is None

    def require_ready(self) -> None:
        if not self.ready:
            raise MediaWorkflowError(self.reason or "MEDIA_RUNTIME_UNAVAILABLE", "媒体工作流当前不可用")

    async def start(self) -> None:
        if self._started or not self.enabled:
            return
        self._started = True
        if not await self._open_storage():
            return
        try:
            log = MediaBusinessLog()
            await self._install_core(log)
            cfg = MediaConfig.model_validate((await self.config.get())["values"])
            roots = self._install_library(cfg)
            writer, generator, cleanup, matcher, planner, organizer = self._install_strm_and_analysis(roots)
            receive = self._install_share_and_lifecycle(roots, writer, matcher)
            strm_handlers = self._install_strm_tasks(generator, cleanup)
            self._install_plans(strm_handlers, planner, organizer, receive)
            self._install_serving(cfg, log)
            await self._go_live(cfg)
        except BaseException:
            await self.stop()
            raise

    async def _open_storage(self) -> bool:
        path, _ = resolve_file_with_data_fallback(self.settings.MEDIA_WORKFLOWS_DB_PATH, fallback_name="media_workflows/runtime.db")
        try:
            if self.prepare_storage:
                prepared = await asyncio.to_thread(prepare_database, Path(path))
                if prepared is not None:
                    MediaBusinessLog().storage_prepared(prepared)
            if Path(path).is_file():
                self._maintenance_lock.enter_context(runtime_maintenance_guard(path))
            self.db = await Db.open(Path(path))
            self.config = ConfigStore(self.db)
            self.backend_instance_id = await self.config.backend_identity()
            # initialize creates the keyring only while the database holds no ciphertext; otherwise it opens like open does.
            open_vault = MediaSecretVault.initialize if self.prepare_storage else MediaSecretVault.open
            self.vault = await asyncio.to_thread(open_vault, path)
        except MediaWorkflowError as exc:
            self._maintenance_lock.close()
            self.reason = exc.code
            return False
        except BaseException:
            await self.stop()
            raise
        return True

    async def _install_core(self, log: MediaBusinessLog) -> None:
        self.events = EventStore(self.db, on_committed=log.emit_committed)
        self.notification_delivery = TrackedDelivery(self.notification_settings, call=tg_call_json)
        delivery = NativeNotificationAdapter(self.notification_delivery, EmbyRefreshAdapter(self.notification_settings))
        self.outbox = OutboxStore(self.db, events=self.events, prepare=delivery.prepare, prepare_in=delivery.prepare_in)
        self.delivery = OutboxDispatcher(self.outbox, delivery.send_part)
        self.jobs = JobStore(self.db, events=self.events, outbox=self.outbox)
        self.requests = IdempotencyStore(self.db, self.vault)
        self.secrets = SecretsStore(self.db, self.vault)
        self.receipts = ReceiptStore(self.db, self.jobs, self.events)
        self.job_commands = JobCommands(self.jobs, self.requests)
        from services.media_workflows.search.telegram_sessions import TelegramSessionService

        self.telegram = TelegramSessionService(self.db, self.vault, self.telegram_config, tasks=self.tasks)
        await self.telegram.start()

    def _install_library(self, cfg: MediaConfig) -> tuple[Path, ...]:
        self.registry = JobRegistry()
        self.library = LibraryStore(self.db, self.jobs)
        self.drive = self.drive_factory(self.library)
        if isinstance(self.drive, Pan115Drive):
            self.drive = AccountDrives(self.library, self.drive, credentials=self.rapid.credentials if self.rapid else None)
            self.drive.configure_pacing(cfg.pan115)
        self.cloud_accounts = CloudAccounts(self.library, self.requests, self.drive)
        self.library_commands = LibraryCommands(self.library, self.drive, self.jobs, self.requests)
        self.directory_actions = DirectoryActions(self.library, self.jobs, self.receipts, self.requests, self.drive)
        self.registry.register("directory.action", self.directory_actions.handle, control=self.directory_actions.control)
        self.config_commands = ConfigurationCommands(
            self.config, self.events, self.requests, library_commands=self.library_commands, telegram_status_in=self.telegram.status_in
        )
        self.scanner = Scanner(self.library, self.drive)
        self.strm_store = StrmStore(self.db, current_credential_ref=lambda: credential_ref(read_cloud115_cookie()))
        self.plans = PlanStore(self.db)
        self.schedules = ScheduleStore(self.db)
        self.telegram_commands = TelegramCommandTasks(self.db, self.requests, self.schedules, self.jobs, self.receipts, self.telegram)
        self.registry.register("telegram.command", self.telegram_commands.execute)
        self.analysis = AnalysisStore(self.db, self.jobs)
        self.grants = GrantService(self.db, self.secrets)
        roots = tuple(Path(root) for root in self.settings.MEDIA_STRM_ALLOWED_ROOTS)
        self.strm_conversion = StrmConversionCommands(self.db, self.jobs, self.requests, self.receipts, roots)
        self.registry.register("strm.convert", self.strm_conversion.handle, control=self.strm_conversion.control)
        return roots

    def _install_strm_and_analysis(self, roots: tuple[Path, ...]):
        writer = ArtifactWriter(self.db, self.jobs, roots, self.grants)
        generator = StrmGenerator(self.db, self.strm_store, writer, self.grants, self.drive, analyses=self.analysis)
        cleanup = StrmCleanup(self.db, writer, self.grants, self.drive)
        self.strm_commands = StrmCommands(self.db, self.strm_store, self.jobs, self.requests, self.plans, self.schedules, self.drive, roots, grants=self.grants)
        self.catalog = TmdbAdapter()
        self.analysis_commands = AnalysisCommands(self.analysis, self.catalog, self.jobs, self.requests, self.events)
        matcher = MediaMatcher(self.catalog)
        analyzer = Analyzer(self.analysis, matcher)
        self.registry.register("library.analyze", analyzer.handle)
        self.organization_commands = OrganizationCommands(self.analysis, self.jobs, self.requests)
        planner = OrganizationPlanner(self.analysis, self.plans, self.drive, self.jobs)
        organizer = Organizer(self.analysis, self.plans, self.drive, self.jobs, self.receipts, writer=writer, grants=self.grants)
        scans = ScanWorkflow(self.scanner, self.strm_commands)
        self.registry.register("library.scan", scans.handle, control=self.scanner.control)
        return writer, generator, cleanup, matcher, planner, organizer

    def _install_share_and_lifecycle(self, roots: tuple[Path, ...], writer: ArtifactWriter, matcher: MediaMatcher):
        receive = self._install_subscription_workflows(writer, matcher)
        self.playback_copies = PlaybackCopies(
            self.db, self.jobs, self.receipts, self.secrets, self.drive, self.share_workbench.sources, background=self.background
        )
        self.share_playback = SharePlayback(self.share_workbench, self.library, self.drive, self.playback_copies, roots)
        self.registry.register("share.strm", self.share_playback.execute_strm, control=self.share_playback.control_strm)
        self.registry.register("playback.materialize", self.playback_copies.materialize, control=self.playback_copies.control)
        self.registry.register("playback.cleanup", self.playback_copies.cleanup, control=self.playback_copies.control)
        self.subscription_lifecycle = SubscriptionLifecycle(self.subscription_commands, self.directory_actions, writer, self.grants)
        self.emby_servers = EmbyServers(self.db, self.requests, self.notification_settings)
        self.emby_deletions = EmbyDeletions(self.emby_servers, self.jobs, self.receipts, writer, self.drive)
        self.registry.register("emby.delete", self.emby_deletions.execute, control=self.emby_deletions.control)
        from application.usecases.media_workflows.maintenance import MaintenanceTasks
        from integrations.media_workflows.maintenance import MaintenanceAdapter

        self.maintenance = MaintenanceTasks(
            self.db, self.jobs, self.requests, self.schedules, self.receipts, self.secrets, MaintenanceAdapter(self.db, self.drive, self.emby_servers)
        )
        self.registry.register("maintenance.run", self.maintenance.execute, control=self.maintenance.control)
        self.registry.register("subscription.cleanup", self.subscription_lifecycle.handle, control=self.subscription_lifecycle.control)
        return receive

    def _install_strm_tasks(self, generator: StrmGenerator, cleanup: StrmCleanup) -> StrmHandlers:
        strm_handlers = StrmHandlers(generator, cleanup, self.plans, self.outbox)
        strm_handlers.register(self.registry, register_plan_build=False)
        from application.usecases.media_workflows.strm_tasks import StrmTasks

        self.strm_tasks = StrmTasks(self.strm_commands, strm_handlers)
        self.registry.register("strm.task", self.strm_tasks.execute, control=self.strm_tasks.control)
        self.life_monitor = LifeMonitor(
            self.db,
            self.requests,
            self.drive,
            self.strm_tasks,
            Pan115LifeEvents(getattr(self.drive, "life_list", None), getattr(self.drive, "life_behavior_detail", None)),
            instance_id=self.backend_instance_id,
        )
        return strm_handlers

    def _install_plans(self, strm_handlers: StrmHandlers, planner: OrganizationPlanner, organizer: Organizer, receive) -> None:
        builders = PlanBuilders(
            {
                "strm": strm_handlers.preview,
                "organize": planner.handle,
                "share_receive": self.share_workbench.build_receive_plan,
            }
        )
        self.registry.register("plan.build", builders.handle)
        dispatcher = PlanDispatcher(
            self.plans,
            strm=strm_handlers.execute_plan,
            strm_control=strm_handlers.control_plan,
            organize=organizer.execute_plan,
            organize_control=organizer.reconcile_plan,
            share_receive=receive.execute_plan,
            share_receive_control=receive.reconcile_plan,
        )
        self.plan_commands = PlanCommands(self.plans, self.jobs, self.requests, dispatcher)
        self.automations = AutomationTasks(self.db, self.jobs, self.requests, self.schedules, self.plans, self.analysis, self.secrets, self.drive)
        self.registry.register("automation.run", self.automations.execute, control=self.automations.control)
        self.bot_organization = BotOrganization(self)
        self.registry.register("bot.organization", self.bot_organization.execute, control=self.bot_organization.control)
        self.pipeline.organize = SubscriptionOrganizer(self.analysis, self.plans, self.plan_commands, self.jobs)
        self.registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)

    def _install_serving(self, cfg: MediaConfig, log: MediaBusinessLog) -> None:
        self.scheduler = Scheduler(
            self.schedules,
            {
                "strm_profile": self.strm_commands.schedule_in,
                "strm_task": self.strm_tasks.schedule_in,
                "maintenance_task": self.maintenance.schedule_in,
                "subscription": self.subscription_commands.schedule_in,
                "telegram_command": self.telegram_commands.schedule_in,
                "automation": self.automations.schedule_in,
                "playback_cleanup": self._playback_cleanup_due,
            },
            events=self.events,
        )
        self.playback = PlaybackService(
            self.grants,
            self.strm_store,
            self.drive,
            PlaybackHttp(timeout=cfg.network_timeout_seconds),
            max_streams=cfg.playback.max_streams,
            max_total_bytes_per_second=cfg.playback.max_total_bytes_per_second,
            copies=self.playback_copies,
        )
        self.runner = JobRunner(
            self.jobs,
            self.registry,
            worker_id=uuid4().hex,
            lease_ms=cfg.lease_seconds * 1000,
            heartbeat_ms=cfg.heartbeat_seconds * 1000,
            max_execution=cfg.worker_concurrency,
            bind=log.bind,
        )

    async def _go_live(self, cfg: MediaConfig) -> None:
        self.reason = None
        if self.backend == "native":
            self.native_backend = NativeSubscriptionBackend(self)
            set_native_subscription_backend(self.native_backend)
        self._shutdown.clear()
        if self.background:
            self.scheduler_task = await self.tasks.create_task(self._schedule(), name="native-media-scheduler")
            self.delivery_task = await self.tasks.create_task(self._deliver(), name="native-media-deliveries")
            self.emby_sync_task = await self.tasks.create_task(self._sync_emby(), name="native-media-emby-sync")
            self.life_monitor_task = await self.tasks.create_task(self._monitor_life(), name="native-media-life-monitor")
            await self._resize_workers(cfg.worker_concurrency)

    async def telegram_config(self):
        return MediaConfig.model_validate((await self.config.get())["values"]).search.tg_private

    async def re0_config(self):
        return MediaConfig.model_validate((await self.config.get())["values"]).search.re0

    def _install_subscription_workflows(self, writer, matcher):
        sources = ShareSources(account_drive=self.drive)
        self.share_workbench = ShareWorkbench(sources, self.plans, self.secrets, self.jobs, self.requests, matcher=matcher, drive=self.drive)
        staging = StagingService(self.drive, self.jobs, self.receipts)
        receive = ShareReceiveJobs(self.share_workbench, self.drive, self.jobs, self.receipts, staging, writer=writer, grants=self.grants)
        self.registry.register("share.analyze", self.share_workbench.handle)
        self.delivery_commands = DeliveryCommands(self.outbox, self.requests)
        self.subscriptions = SubscriptionStore(self.db)
        self.subscription_commands = SubscriptionUsecase(
            self.db,
            self.subscriptions,
            self.jobs,
            self.requests,
            self.schedules,
            self.secrets,
            self.drive,
            outbox=self.outbox,
            job_available=lambda kind: kind in self.registry.kinds,
        )
        self.subscription_commands.register(self.registry)
        self.retention = RetentionService(self.db)
        facade = self.rapid.facade if self.rapid else None
        rapid_center = RapidTaskCenter(facade) if facade else None
        self.task_center = TaskCenter(self.jobs, self.job_commands, rapid=rapid_center, dedup=self.dedup_tasks)
        self.re0_account = Re0AccountService(self.db, self.vault, self.re0_config, HDHiveOpenAPI())
        self.search_sites = SearchSites(self.secrets, self.re0_account, telegram=self.telegram)
        self.rapid_providers = self.rapid.source_registry.provider_ids() if self.rapid and self.rapid.source_registry else ()
        self.search = SearchUsecase(
            self.config,
            self.jobs,
            self.requests,
            self.secrets,
            builtin_sources=BuiltinSearchSources(self.secrets),
            telegram=self.telegram,
            extra_source_factory=self.search_sites.sources,
            extra_source_status=self.search_sites.reasons,
            extra_source_status_in=self.search_sites.status_in,
            expand_share=SearchShareExpander(self.secrets, sources, facade).expand,
            crawler_pool=self.crawler_pool,
            rapid_providers=self.rapid_providers,
            re0_account=self.re0_account,
            catalog=self.catalog,
        )
        self.search.register(self.registry)
        self.subscription_commands.source_snapshot_in = self.search.source_snapshot_in
        external = ExternalTaskStore(self.db)
        offline = OfflineJobs(self.drive, self.jobs, self.receipts, self.secrets, external, staging, adapter_factory=Pan115OfflineAdapter)
        self.registry.register("acquisition.offline", offline.handle, control=offline.control)
        rapid_transfer = RapidTransferAdapter(facade, external, self.secrets, self.drive) if facade else None
        self.transfers = TransferCoordinator(
            self.jobs,
            self.receipts,
            self.drive,
            self.secrets,
            staging,
            receive_factory=Pan115ReceiveAdapter,
            rapid=rapid_transfer,
            capacity=self.subscription_commands.check_capacity,
        )
        self.transfers.register(self.registry)
        self.resource_access = ResourceAccessService(self.jobs, self.receipts, self.secrets)
        self.manual_resources = ManualResourceCommands(
            self.jobs,
            self.requests,
            self.secrets,
            self.resource_access,
            self.re0_account,
            self.config,
            parse_link=parse_hdhive_url,
            source_factory=Re0Source,
            rapid_providers=self.rapid_providers,
        )
        self.registry.register("resource.unlock", self.manual_resources.handle, control=self.manual_resources.control)
        self.pipeline = SubscriptionPipeline(
            self.jobs,
            self.subscriptions,
            InventoryStore(self.db),
            self.catalog,
            self.search,
            self.transfers,
            offline,
            self.drive,
            self.outbox,
            space_guard=self.subscription_commands.check_capacity,
            unlock=self._unlock,
            reconcile_unlock=self._reconcile_unlock,
        )
        self.pipeline.register(self.registry)
        return receive

    async def _unlock(self, execution, hit, config, query, *, reconcile: bool = False):
        owner = execution.job["owner_key"]
        source = hit.provenance[0].source_id if hit.provenance else None
        if source not in {"re0", "dian115"} or config.search.site_access_mode(source) != "api":
            raise MediaWorkflowError("UNLOCK_NOT_SUPPORTED", "来源不支持资源解锁")
        re0_generation = execution.job["input"].get("re0_generation")
        if reconcile and source == "re0" and re0_generation is None and hit.source_ref.get("source_account_key"):
            # Legacy receipts can be read back only after reconciliation verifies the saved account and resource.
            re0_generation = await self.re0_account.generation()
        adapters = await self.search_sites.sources(
            config.search,
            ResourceNormalizer(self.secrets, owner_ref=owner),
            re0_generation=re0_generation,
        )
        options = {
            "adapter": adapters[source],
            "owner_ref": owner,
            "enable_rapid": query.enable_rapid,
            "allowed_providers": query.source_providers,
            "target_provider": query.target_provider,
        }
        if reconcile:
            return await self.resource_access.reconcile(execution.claim, hit, **options)
        return await self.resource_access.resolve(execution.claim, hit, budget=getattr(config.search, source).unlock, **options)

    async def _reconcile_unlock(self, execution, hit, config, query):
        return await self._unlock(execution, hit, config, query, reconcile=True)

    async def _deliver(self):
        while not self._shutdown.is_set():
            try:
                if await self.delivery.run_once(wall_time_ms()):
                    continue
            except MediaWorkflowError as exc:
                if exc.code != "MEDIA_DB_BUSY":
                    raise
            await self._wait_for_shutdown(0.5)

    async def sync_emby_once(self):
        self.require_ready()
        try:
            results = await self.emby_servers.sync_enabled_items()
        except MediaWorkflowError as exc:
            self.emby_sync_status = {"last_tick_at": timestamp(wall_time_ms()), "error_code": exc.code, "results": []}
        except Exception:
            self.emby_sync_status = {"last_tick_at": timestamp(wall_time_ms()), "error_code": "EMBY_SYNC_FAILED", "results": []}
        else:
            self.emby_sync_status = {"last_tick_at": timestamp(wall_time_ms()), "error_code": None, "results": results}

    async def _sync_emby(self):
        while not self._shutdown.is_set():
            await self.sync_emby_once()
            await self._wait_for_shutdown(300)

    async def _monitor_life(self):
        while not self._shutdown.is_set():
            try:
                await self.life_monitor.tick(wall_time_ms())
            except MediaWorkflowError as exc:
                if exc.code != "MEDIA_DB_BUSY":
                    raise
            await self._wait_for_shutdown(1)

    async def _wait_for_shutdown(self, seconds: float):
        try:
            await asyncio.wait_for(self._shutdown.wait(), timeout=seconds)
        except TimeoutError:
            pass

    async def _playback_cleanup_due(self, tx, occurrence):
        receipt = await self.playback_copies.queue_cleanup(tx, f"scheduled:{occurrence.schedule_id}:{occurrence.due_at_ms}")
        return receipt["job_id"]

    async def scheduled_tick(self, now_ms: int) -> int:
        self.require_ready()
        cfg = MediaConfig.model_validate((await self.config.get())["values"])
        if cfg.playback.cleanup_enabled or await self.db.fetchone("SELECT 1 FROM mw_schedules WHERE subject_type='playback_cleanup' AND enabled=1"):
            async with self.db.transaction() as tx:
                cfg = MediaConfig.model_validate((await self.config.get(tx=tx))["values"])
                await self.schedules.upsert_in(
                    tx, "playback_cleanup", "managed_copies", cfg.playback.cleanup_cron, cfg.timezone, cfg.playback.cleanup_enabled, now_ms=now_ms
                )
        count = await self.scheduler.tick(now_ms)
        if cfg.subscription_defaults.cleanup.inactive_days is not None:
            await self.subscription_lifecycle.expire_inactive(now_ms)
        self.scheduler_last_tick = now_ms
        return count

    async def _schedule(self):
        # Only shutdown ends this loop: a failed tick is logged and the next one runs after a pause.
        while not self._shutdown.is_set():
            try:
                await self.scheduled_tick(wall_time_ms())
                interval = (await self.config.get())["values"]["scheduler_tick_seconds"]
            except MediaWorkflowError as exc:
                if exc.code == "MEDIA_DB_BUSY":
                    interval = 0.5
                else:
                    _LOG.warning("原生媒体定时调度这一轮出错，%s 秒后再试：%s", _SCHEDULER_ERROR_BACKOFF_SECONDS, exc.code)
                    interval = _SCHEDULER_ERROR_BACKOFF_SECONDS
            except Exception:
                _LOG.exception("原生媒体定时调度这一轮出错，%s 秒后再试", _SCHEDULER_ERROR_BACKOFF_SECONDS)
                interval = _SCHEDULER_ERROR_BACKOFF_SECONDS
            await self._wait_for_shutdown(interval)

    async def refresh_limits(self):
        async with self._config_lock:
            if not self.ready or self._shutdown.is_set():
                return
            cfg = MediaConfig.model_validate((await self.config.get())["values"])
            self.runner.configure(max_execution=cfg.worker_concurrency, lease_ms=cfg.lease_seconds * 1000, heartbeat_ms=cfg.heartbeat_seconds * 1000)
            self.playback.configure(cfg.playback.max_streams, cfg.playback.max_total_bytes_per_second)
            self.playback.http.timeout = cfg.network_timeout_seconds
            if isinstance(self.drive, (Pan115Drive, AccountDrives)):
                self.drive.configure_pacing(cfg.pan115)
            if self.background:
                await self._resize_workers(cfg.worker_concurrency)

    async def _resize_workers(self, limit: int):
        self._worker_target = limit + 1
        for index in range(self._worker_target):
            task = self.workers.get(index)
            if task is None or task.done():
                self.workers[index] = await self.tasks.create_task(self._work(index), name=f"native-media-worker-{index}")

    async def _work(self, index: int):
        while not self._shutdown.is_set() and index < self._worker_target:
            if not await self.run_once(wall_time_ms()):
                await self._wait_for_shutdown(0.5)

    async def run_once(self, now_ms: int) -> bool:
        if not self.ready or self.runner is None:
            return False
        self.last_worker_tick = now_ms
        return await self.runner.run_once(now_ms)

    async def stop(self) -> None:
        self._shutdown.set()
        await self._stop_background()
        await self._close_resources()
        self._maintenance_lock.close()
        self.db = self.runner = self.vault = None
        self.backend_instance_id = self.last_worker_tick = None
        self._started = False
        self.reason = "MEDIA_RUNTIME_UNAVAILABLE" if self.enabled else "MEDIA_WORKFLOWS_DISABLED"

    async def _stop_background(self) -> None:
        if self.life_monitor_task is not None:
            self.life_monitor_task.cancel()
            await asyncio.gather(self.life_monitor_task, return_exceptions=True)
            self.life_monitor_task = None
        if self.emby_sync_task is not None:
            self.emby_sync_task.cancel()
            await asyncio.gather(self.emby_sync_task, return_exceptions=True)
            self.emby_sync_task = None
        if self.native_backend is not None:
            clear_native_subscription_backend(self.native_backend)
            self.native_backend = None
        if self.runner:
            self.runner.stop_claiming()
        if self.scheduler_task is not None:
            await asyncio.gather(self.scheduler_task, return_exceptions=True)
            self.scheduler_task = None
        if self.delivery_task is not None:
            await asyncio.gather(self.delivery_task, return_exceptions=True)
            self.delivery_task = None
        self.scheduler_last_tick = None
        for task in self.workers.values():
            task.cancel()
        await asyncio.gather(*self.workers.values(), return_exceptions=True)
        self.workers.clear()
        if self.runner:
            await self.runner.wait_idle()

    async def _close_resources(self) -> None:
        if self.playback:
            await self.playback.http.close()
            self.playback = None
        if self.drive is not None:
            if close := getattr(self.drive, "close", None):
                await close()
            self.drive = None
        if self.telegram is not None:
            await self.telegram.close()
            self.telegram = None
        if self.db:
            await self.db.close()

    async def capabilities(self) -> dict:
        bindings = await self.library_commands.list_bindings() if self.ready else []
        kinds = set(self.registry.kinds) if self.ready else set()
        dependencies = {"runtime": self.reason}
        sources = {name: {"available": False, "reason": self.reason, "actions": []} for name in SOURCE_IDS}
        providers, channels = [], ()
        if self.ready:
            kinds.update(("jobs", "playback", "pan115_receive", "native_receive", "life_monitor"))
            if self.rapid:
                kinds.add("rapid")
            else:
                dependencies["rapid"] = "RAPID_DISABLED"
            telegram = await self.telegram.status()
            if telegram["state"] != "ready" or telegram["retry_at_ms"] is not None:
                dependencies["telegram.command"] = telegram["reason"] or "SEARCH_AUTH_REQUIRED"
            for item in (await self.search.sources())["items"]:
                sources[item["id"]] = {key: item[key] for key in ("available", "reason", "actions")}
            for kind, reason in (await self._binding_dependencies(bindings)).items():
                dependencies.setdefault(kind, reason)
            native = sorted({b["provider_id"] for b in bindings if b["state"] == "verified"} & {"quark", "uc", "cloud189"})
            providers = list(dict.fromkeys(["pan115", *self.rapid_providers, *native]))
            channels = self.notification_delivery.snapshot()
        features = build_capabilities(self.enabled, self.db is not None, frozenset(kinds), dependencies, channels)
        return {
            "enabled": self.enabled,
            "subscription_backend": self.backend,
            "contract_version": "1",
            "backend_instance_id": self.backend_instance_id,
            "owner_key": LIBRARY_OWNER,
            "features": features,
            "target_bindings": bindings,
            "source_providers": providers,
            "search_sources": sources,
            "limits": {"max_page_size": 200},
        }

    async def _binding_dependencies(self, bindings: list[dict]) -> dict[str, str]:
        roots = bool(self.strm_commands.allowed_roots)
        verified = any(binding["state"] == "verified" for binding in bindings)
        confirmed = await self.analysis.has_confirmed_video() if verified and roots else None
        return binding_dependencies(bindings, allowed_roots=roots, confirmed_video=confirmed)

    async def health(self) -> dict:
        if not self.ready:
            raise MediaWorkflowError(
                self.reason or "MEDIA_RUNTIME_UNAVAILABLE",
                "媒体工作流当前不可用",
                details={
                    "backend_instance_id": self.backend_instance_id,
                    "subscription_backend": self.backend,
                    "backend_ready": False,
                    "backend_reason": self.reason,
                    "db": "ready" if self.db else "unavailable",
                    "worker": {"active": 0},
                    "scheduler": {"active": False},
                },
            )
        event_cursor = await self.events.latest_id()
        now = wall_time_ms()
        data = await self.config.health(now)
        return {
            **data,
            **await self.jobs.queue_health(owner_key=LIBRARY_OWNER),
            "event_cursor": event_cursor,
            "subscription_backend": self.backend,
            "backend_instance_id": self.backend_instance_id,
            "backend_ready": self.ready,
            "backend_reason": self.reason,
            "db": "ready",
            "worker": {
                "active": sum(not t.done() for t in self.workers.values()),
                "capacity": self.runner.max_execution,
                "last_tick_at": timestamp(self.last_worker_tick),
            },
            "scheduler": {"active": self.scheduler_task is not None and not self.scheduler_task.done()},
            "emby_sync": {"active": self.emby_sync_task is not None and not self.emby_sync_task.done(), **self.emby_sync_status},
            "scheduler_last_tick_at": timestamp(self.scheduler_last_tick),
            "scheduler_idle_seconds": (now - self.scheduler_last_tick) / 1000 if self.scheduler_last_tick is not None else None,
        }
