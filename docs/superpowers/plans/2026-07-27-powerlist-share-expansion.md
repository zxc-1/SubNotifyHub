# PowerList 九盘分享来源扩展 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不改变现有 OpenList v4 内部协议标识和 115 目标合同的前提下，让 SubNotifyHub 通过 PowerList 支持夸克、UC、百度、123 云盘、天翼、迅雷、PikPak、阿里云盘和光鸭九种分享来源。

**Architecture:** 继续使用统一的 `ShareProviderDetector -> DynamicOpenListStorageManager -> OpenListIngestExecutor -> 115` 主链路。百度、天翼、迅雷和光鸭只增加 PowerList 分享 storage 驱动映射，不在 SubNotifyHub 保存账号凭据；选择任务和批任务显式携带来源 provider 与临时资源租约。光鸭在统一 ingest 外层使用容量为 1 的进程内 gate，覆盖解析、copy、校验和受管资源释放。

**Tech Stack:** Python 3.12, asyncio, dataclasses, httpx, FastAPI/Pydantic, SQLite JSON KV, pytest/pytest-asyncio, Vue 3, TypeScript, Vitest, Playwright.

## Global Constraints

- 实现必须逐任务取得 RED -> GREEN 证据；不得先改生产代码再补测试。
- 支持范围固定为九个 provider：`quark_share`、`uc_share`、`baidu_share`、`123_share`、`189_share`、`thunder_share`、`pikpak_share`、`aliyun_share`、`guangya_share`。
- 目标类型仍只允许 `115_normal` 和 `115_open`。
- 百度、天翼、迅雷和光鸭均为 `temporary_readonly_mount`，115 秒传未命中后只能使用 `openlist_copy`，不得 move 或直接删除 provider 账号文件。
- SubNotifyHub 不新增百度、天翼、迅雷或光鸭账号密钥字段，不读取账号 storage 的 addition。
- API、环境变量、数据库字段、Python 类型和 transfer mode 中既有 `openlist_*` 标识保持不变。
- 用户可见产品名使用“PowerList”或“文件列表服务”；内部错误码继续使用 `OPENLIST_*`。
- `guangya_share` 只在单个 SubNotifyHub 进程内限制为并发 1，其他 provider 不受影响。
- 日志、异常、API、Telegram、前端和持久化数据不得泄露分享密码、Token、Cookie、addition JSON、下载链接或未哈希临时路径。
- 不新增生产依赖，不 fork PowerList，不修改 115 目标选择和目标目录语义。
- PowerList 生产镜像固定为 `haroldli/alist@sha256:d3933b7155b6bc679f559eda7ae163dc7c09067fd7443206361b871840589ba8`；本计划不执行容器迁移，迁移见配套计划。

---

### Task 1: 固化九盘 registry 与 URL 解析合同

**Files:**
- Modify: `services/netdisk_rapid/provider_registry.py`
- Modify: `services/netdisk_rapid/provider_detector.py`
- Test: `tests/unit/netdisk_rapid/test_provider_registry.py`
- Test: `tests/unit/netdisk_rapid/test_provider_detector.py`

**Interfaces:**
- Produces: `SUPPORTED_SHARE_PROVIDERS` 按九盘固定顺序返回。
- Produces: `provider_for_host("guangyapan.com") -> "guangya_share"`，并允许受信任子域名。
- Produces: `ShareProviderDetector.detect(ShareInput) -> DetectedShare`，显式密码优先于 URL query 中的 `pwd/password/pass/access_code`。
- Produces: 百度、迅雷和光鸭只接受 `/s/{share_id}`；天翼只接受非空 `code` query。

- [ ] **Step 1: 写 registry RED 测试**

```python
EXPECTED_PROVIDERS = [
    "quark_share", "uc_share", "baidu_share", "123_share", "189_share",
    "thunder_share", "pikpak_share", "aliyun_share", "guangya_share",
]

def test_dynamic_provider_specs_are_the_fixed_nine_provider_contract() -> None:
    assert [item.name for item in dynamic_openlist_provider_specs()] == EXPECTED_PROVIDERS

@pytest.mark.parametrize("host", ["guangyapan.com", "www.guangyapan.com", "share.guangyapan.com"])
def test_guangya_hosts_use_one_fixed_provider(host: str) -> None:
    assert provider_for_host(host) == "guangya_share"

def test_powerlist_account_backed_provider_driver_contract() -> None:
    expected = {
        "baidu_share": ("BaiduNetdisk", "account_backed_share_driver"),
        "189_share": ("189CloudPC", "account_backed_share_driver"),
        "thunder_share": ("ThunderBrowser", "account_backed_share_driver"),
        "guangya_share": ("GuangYaPan", "account_backed_share_driver"),
    }
    actual = {
        name: (require_supported_provider(name).openlist_account_driver,
               require_supported_provider(name).stock_share_kind)
        for name in expected
    }
    assert actual == expected
```

- [ ] **Step 2: 写 detector RED 测试**

```python
@pytest.mark.parametrize(
    ("url", "provider", "share_id", "password"),
    [
        ("https://pan.baidu.com/s/1AbCd?pwd=9527", "baidu_share", "1AbCd", "9527"),
        ("https://cloud.189.cn/t/share?code=CODE123&access_code=7788", "189_share", "CODE123", "7788"),
        ("https://pan.xunlei.com/s/XL_123?password=abcd", "thunder_share", "XL_123", "abcd"),
        ("https://www.guangyapan.com/s/abc_DEF-123?pwd=gy88", "guangya_share", "abc_DEF-123", "gy88"),
    ],
)
def test_detects_powerlist_share_urls(url, provider, share_id, password) -> None:
    detected = ShareProviderDetector().detect(ShareInput(url, None))
    assert (detected.provider, detected.share_id, detected.password) == (provider, share_id, password)

@pytest.mark.parametrize(
    "url",
    [
        "https://pan.baidu.com/not-share/1AbCd",
        "https://cloud.189.cn/t/share",
        "https://pan.xunlei.com/not-share/XL_123",
        "https://www.guangyapan.com/s/",
    ],
)
def test_rejects_malformed_powerlist_share_urls(url: str) -> None:
    with pytest.raises(NetdiskRapidError) as exc:
        ShareProviderDetector().detect(ShareInput(url, None))
    assert exc.value.code == "SOURCE_SHARE_PARSE_FAILED"
```

- [ ] **Step 3: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_provider_registry.py tests/unit/netdisk_rapid/test_provider_detector.py
```

Expected: FAIL；当前 registry 只有八项、三个旧 provider 仍为 `unsupported`，且 detector 不识别光鸭或 query 密码。

- [ ] **Step 4: 实现 registry 与严格提取器**

在 `SUPPORTED_SHARE_PROVIDERS` 中使用以下最终条目，不保留旧 `unsupported_reason`：

```python
ShareProviderSpec("baidu_share", "百度", ("pan.baidu.com",), True, "BaiduNetdisk", "account_backed_share_driver"),
ShareProviderSpec("189_share", "天翼云盘", ("cloud.189.cn",), True, "189CloudPC", "account_backed_share_driver"),
ShareProviderSpec("thunder_share", "迅雷", ("pan.xunlei.com",), True, "ThunderBrowser", "account_backed_share_driver"),
ShareProviderSpec("guangya_share", "光鸭网盘", ("guangyapan.com",), True, "GuangYaPan", "account_backed_share_driver"),
```

detector 使用结构化 query 解析：

```python
_QUERY_PASSWORD_KEYS = ("pwd", "password", "pass", "access_code")
_STRICT_S_PATH_PROVIDERS = {"baidu_share", "thunder_share", "guangya_share"}

def _password_from_query(query: str) -> str | None:
    values = parse_qs(query)
    for key in _QUERY_PASSWORD_KEYS:
        value = values.get(key, [""])[0].strip()
        if value:
            return value
    return None

def _share_id_after_s(path: str) -> str:
    parts = [part for part in path.split("/") if part]
    if len(parts) != 2 or parts[0] != "s" or not parts[1].strip():
        raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "cannot extract share id")
    return parts[1].strip()
```

`detect()` 返回的密码为显式 `share.password`（非 `None`）或 query 密码；天翼缺 `code` 时直接抛 `SOURCE_SHARE_PARSE_FAILED`。

- [ ] **Step 5: 运行 GREEN 与回归验证**

Run Step 3 command. Expected: PASS。

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_rapid_submit_service.py tests/unit/netdisk_rapid/test_share_lister.py
```

Expected: PASS；既有八盘 URL 行为不回归。

- [ ] **Step 6: 提交 Task 1**

```bash
git add services/netdisk_rapid/provider_registry.py services/netdisk_rapid/provider_detector.py tests/unit/netdisk_rapid/test_provider_registry.py tests/unit/netdisk_rapid/test_provider_detector.py
git commit -m "feat(rapid): register nine PowerList share sources"
```

### Task 2: 增加四个 PowerList 临时分享 storage 构造器

**Files:**
- Modify: `services/netdisk_rapid/openlist_stock_share.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_stock_share.py`

**Interfaces:**
- Produces: `stock_share_driver_specs()` 包含 `BaiduShare2`、`189Share`、`ThunderShare`、`GuangYaPanShare`。
- Produces: `_addition_for(provider, share_id, password) -> compact JSON str`，字段与确认设计完全一致。
- Preserves: mount path、source identity 和 remark 不含原始分享 ID、密码或账号凭据。

- [ ] **Step 1: 写四驱动 addition RED 测试**

```python
@pytest.mark.parametrize(
    ("provider", "driver", "expected"),
    [
        ("baidu_share", "BaiduShare2", {"root_folder_path": "/", "surl": "sid", "pwd": "pw"}),
        ("189_share", "189Share", {"root_folder_id": "", "share_id": "sid", "share_pwd": "pw"}),
        ("thunder_share", "ThunderShare", {"root_folder_id": "", "share_id": "sid", "share_pwd": "pw"}),
        ("guangya_share", "GuangYaPanShare", {
            "root_folder_id": "", "share_id": "sid", "share_pwd": "pw",
            "device_id": "", "page_size": 200, "order_by": 0, "sort_type": 0,
        }),
    ],
)
async def test_powerlist_share_driver_additions(provider, driver, expected) -> None:
    api = StockApi()
    result = await StockOpenListShareStorageGateway(api).create_temporary_storage(
        DetectedShare(provider, "sid", "pw", "https://fixture.invalid/s/sid", "high")
    )
    assert api.created[0]["driver"] == driver
    assert json.loads(str(api.created[0]["addition"])) == expected
    assert "sid" not in result.mount_path
    assert "sid" not in result.source_identity
    assert "pw" not in repr(result)
```

为四项各补 `password=None`，断言 addition 中对应密码字段为空字符串。

- [ ] **Step 2: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_stock_share.py
```

Expected: FAIL；四个 provider 尚未出现在 `_STOCK_SHARE_DRIVERS`。

- [ ] **Step 3: 实现受控 driver 与 addition 映射**

```python
_STOCK_SHARE_DRIVERS = (
    StockShareDriverSpec("baidu_share", "BaiduShare2", "Baidu", "百度"),
    StockShareDriverSpec("123_share", "123PanShare", "123", "123云盘"),
    StockShareDriverSpec("189_share", "189Share", "189", "天翼云盘"),
    StockShareDriverSpec("thunder_share", "ThunderShare", "Thunder", "迅雷"),
    StockShareDriverSpec("pikpak_share", "PikPakShare", "PikPak", "PikPak"),
    StockShareDriverSpec("aliyun_share", "AliyundriveShare", "Aliyun", "阿里云盘"),
    StockShareDriverSpec("guangya_share", "GuangYaPanShare", "GuangYa", "光鸭网盘"),
)
```

在 `_addition_for` 中只创建 Python dict，最后统一 `json.dumps(..., separators=(",", ":"))`。四个新增分支返回 spec 中的固定字段；不得调用 `OpenListStorageCredentialGateway` 或读取账号 addition。阿里现有 refresh token 注入逻辑保持不变。

- [ ] **Step 4: 运行 GREEN 与敏感边界验证**

Run Step 2 command. Expected: PASS。

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_dynamic_storage_contract.py tests/unit/netdisk_rapid/test_options_and_sanitization.py
```

Expected: PASS。

- [ ] **Step 5: 提交 Task 2**

```bash
git add services/netdisk_rapid/openlist_stock_share.py tests/unit/netdisk_rapid/test_openlist_stock_share.py
git commit -m "feat(rapid): mount PowerList share drivers"
```

### Task 3: 修正 capability 矩阵并实现迅雷 `.cas` 条件预检

**Files:**
- Modify: `services/netdisk_rapid/openlist_capabilities.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_capabilities.py`

**Interfaces:**
- Produces: 分享 driver 缺失 -> `temporary_storage=False`；账号缺失/非 `work` -> `configured=False, temporary_storage=True`；两者齐全 -> `ready=True`。
- Produces: 123/PikPak 仅依赖分享 driver，不要求账号 storage。
- Produces: `OpenListCapabilityGateway.require_source_ready(provider: str, source_path: str)`。
- Produces: 只有 `thunder_share` 且文件扩展名大小写无关为 `.cas` 时额外要求 `189CloudPC status=work`。

- [ ] **Step 1: 写 legacy 推导矩阵 RED 测试**

```python
@pytest.mark.parametrize(
    ("share_driver", "account_driver", "expected"),
    [(False, False, (False, False)), (True, False, (False, True)), (True, True, (True, True))],
)
async def test_baidu_account_backed_capability_matrix(share_driver, account_driver, expected) -> None:
    client = LegacyClient(
        driver_names=("BaiduShare2",) if share_driver else (),
        storages=(storage("BaiduNetdisk", "work"),) if account_driver else (),
    )
    item = (await OpenListCapabilityGateway(client).get_capabilities()).for_provider("baidu_share")
    assert item is not None
    assert (item.configured, item.temporary_storage) == expected

async def test_missing_123_share_driver_is_unsupported_not_unconfigured() -> None:
    item = (await OpenListCapabilityGateway(LegacyClient(driver_names=())).get_capabilities()).for_provider("123_share")
    assert item is not None
    assert item.temporary_storage is False
```

- [ ] **Step 2: 写迅雷 `.cas` RED 测试**

```python
async def test_thunder_cas_requires_working_189cloudpc() -> None:
    gateway = OpenListCapabilityGateway(
        ready_powerlist_client(storages=(storage("ThunderBrowser", "work"),))
    )
    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.require_source_ready("thunder_share", "/share/Movie.CAS")
    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"
    assert "189CloudPC" in exc.value.message

async def test_normal_thunder_file_does_not_require_189cloudpc() -> None:
    gateway = OpenListCapabilityGateway(
        ready_powerlist_client(storages=(storage("ThunderBrowser", "work"),))
    )
    await gateway.require_source_ready("thunder_share", "/share/Movie.mkv")
```

- [ ] **Step 3: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_capabilities.py
```

Expected: FAIL；旧分支仍把三个 provider 恒定标为 unsupported，且不存在来源文件预检入口。

- [ ] **Step 4: 实现统一 capability 推导**

```python
if spec.stock_share_kind == "account":
    configured = spec.openlist_account_driver in working_drivers
    message = None if configured else (
        f"请在 PowerList 添加并启用 {spec.openlist_account_driver} 账号存储"
    )
    capabilities.append(
        OpenListProviderCapability(spec.name, configured, True, message)
    )
    continue

share_driver = share_drivers.get(spec.name)
if share_driver is None or share_driver not in driver_names:
    capabilities.append(OpenListProviderCapability(
        spec.name, False, False,
        f"PowerList 未注册 {share_driver or spec.name} 分享驱动",
    ))
    continue

configured = True
if spec.stock_share_kind == "account_backed_share_driver":
    configured = spec.openlist_account_driver in working_drivers
message = None if configured else (
    f"请在 PowerList 添加并启用 {spec.openlist_account_driver} 账号存储"
)
capabilities.append(OpenListProviderCapability(spec.name, configured, True, message))
```

该分支必须保留夸克/UC 的 `account` 判定：它们不经过 stock 分享 driver，不能落入 `share_drivers` 缺失分支。123/PikPak 在分享 driver 存在时直接 ready；阿里和四个新增来源继续同时检查分享 driver 与账号 driver。

`require_source_ready` 先调用 `require_temporary_storage`，再对 `.cas` 查询 `list_storages()`；缺 `189CloudPC status=work` 时抛 `OPENLIST_PROVIDER_NOT_CONFIGURED`。普通迅雷文件和所有其他 provider 不执行额外查询。

- [ ] **Step 5: 运行 GREEN 与 API 状态回归**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_openlist_capabilities.py tests/unit/netdisk_rapid/test_openlist_capability_client.py tests/unit/netdisk_rapid/test_capability_probe.py tests/contract/test_netdisk_rapid_admin_api_contract.py
```

Expected: PASS。

- [ ] **Step 6: 提交 Task 3**

```bash
git add services/netdisk_rapid/openlist_capabilities.py tests/unit/netdisk_rapid/test_openlist_capabilities.py
git commit -m "feat(rapid): derive PowerList account capabilities"
```

### Task 4: 为选择任务保留来源 provider 并接入文件级预检

**Files:**
- Modify: `services/netdisk_rapid/task_service.py`
- Modify: `services/netdisk_rapid/facade.py`
- Modify: `services/netdisk_rapid/openlist_source_resolver.py`
- Modify: `services/netdisk_rapid/runtime_factory.py`
- Test: `tests/unit/netdisk_rapid/test_task_service_lifecycle.py`
- Test: `tests/unit/netdisk_rapid/test_share_lister.py`
- Test: `tests/unit/netdisk_rapid/test_openlist_source_resolver.py`
- Test: `tests/unit/netdisk_rapid/test_runtime_factory.py`

**Interfaces:**
- Produces: `submit_managed_openlist_path(..., provider, source_share_id, source_password)`。
- Produces: `OpenListSourceResolver.provider_for(record, *, detected=None, resource=None) -> str`；这是同步纯判定方法，raw URL 用 detector，受管路径用任务或资源记录，普通路径保持 `openlist`。
- Consumes: `OpenListCapabilityGateway.require_source_ready(provider, source_path)`。
- Preserves: `RapidTaskView` 不增加内部资源字段；密码只保存在进程内，持久化仍只写 `source_password_required`。

- [ ] **Step 1: 写 provider 保留与泄密 RED 测试**

```python
receipt = await service.submit_managed_openlist_path(
    path="/SubNotifyHub-Rapid-GuangYa-hash/Movie.mkv",
    target_cid="0",
    target_type="115_normal",
    source_temp_resource_id=resource.resource_id,
    provider="guangya_share",
    source_share_id="raw-share-id",
    source_password="secret-password",
)
record = await store.get_task(receipt.task_id)
assert record.provider == "guangya_share"
assert record.source_share_id == "raw-share-id"
assert record.source_password == "secret-password"
assert "secret-password" not in repr(record)
assert not hasattr(task_view(record), "source_temp_resource_id")
```

同时更新 `test_facade_submit_selection_submits_each_dynamic_path_and_holds_mount`，断言 facade 向每个任务传入 `detected.provider/share_id/password`。

- [ ] **Step 2: 写来源预检 RED 测试**

```python
class SourcePreflight:
    def __init__(self) -> None:
        self.calls = []

    async def require_source_ready(self, provider: str, path: str):
        self.calls.append((provider, path))

resolved = await resolver.resolve(managed_thunder_task("/mount/Movie.cas"))
assert resolved.source.path == "/mount/Movie.cas"
assert preflight.calls == [("thunder_share", "/mount/Movie.cas")]
```

另测 raw `share_url` 在创建 storage 前由 `provider_for(record)` 返回 `guangya_share`，以及普通 `openlist_path` 不误做 provider 账号预检。

- [ ] **Step 3: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_task_service_lifecycle.py tests/unit/netdisk_rapid/test_share_lister.py tests/unit/netdisk_rapid/test_openlist_source_resolver.py tests/unit/netdisk_rapid/test_runtime_factory.py
```

Expected: FAIL；当前 managed task 固定写 `provider="openlist"`，resolver 也没有来源预检依赖。

- [ ] **Step 4: 扩展 managed task 内部合同**

```python
async def submit_managed_openlist_path(
    self,
    *,
    path: str,
    target_cid: str,
    target_type: TargetType,
    source_temp_resource_id: str,
    provider: str,
    source_share_id: str | None = None,
    source_password: str | None = None,
) -> RapidSubmitReceipt:
    spec = require_dynamic_openlist_provider(provider)
    return await self._create_task(
        source_type="openlist_path",
        provider=spec.name,
        source_identity=_identity("openlist:path", path),
        source_path=path,
        target_cid=target_cid,
        target_type=target_type,
        source_share_id=source_share_id,
        source_password=source_password,
        source_temp_resource_id=source_temp_resource_id,
        source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
    )
```

facade 从已解析 `DetectedShare` 传入三个来源字段。不得把 raw URL 写入资源 ID、mount path 或 source identity。

- [ ] **Step 5: 在 resolver 中调用文件级预检**

为 resolver 注入 `capability_gateway`。每条 `resolve()` 分支在得到绝对文件路径后执行：

```python
provider = self.provider_for(record, detected=detected, resource=resource)
if provider != "openlist":
    await maybe_await(
        self._capability_gateway.require_source_ready(provider, resolved.source.path)
    )
await self._persist(record, resolved, provider=provider)
```

`provider_for` 优先使用已传入的 `DetectedShare.provider`，其次使用任务中已持久化的稳定 provider；raw `share_url` 且 provider 仍为 `unknown` 时调用 detector；只有受管旧记录需要使用 `TemporaryResourceRecord.provider`。它不得读取 storage addition，也不得执行异步 I/O。runtime factory 传入同一个已缓存 `capability_gateway`。

- [ ] **Step 6: 运行 GREEN 验证**

Run Step 3 command. Expected: PASS。

- [ ] **Step 7: 提交 Task 4**

```bash
git add services/netdisk_rapid/task_service.py services/netdisk_rapid/facade.py services/netdisk_rapid/openlist_source_resolver.py services/netdisk_rapid/runtime_factory.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py tests/unit/netdisk_rapid/test_share_lister.py tests/unit/netdisk_rapid/test_openlist_source_resolver.py tests/unit/netdisk_rapid/test_runtime_factory.py
git commit -m "fix(rapid): preserve managed share provider identity"
```

### Task 5: 让动态整目录批任务持有并传递临时挂载租约

**Files:**
- Modify: `services/netdisk_rapid/models.py`
- Modify: `services/netdisk_rapid/task_store.py`
- Modify: `services/netdisk_rapid/persistent_store.py`
- Modify: `services/netdisk_rapid/task_service.py`
- Modify: `services/netdisk_rapid/batch_coordinator.py`
- Modify: `services/netdisk_rapid/facade.py`
- Modify: `tg_bot/features/rapid/service.py`
- Test: `tests/unit/netdisk_rapid/test_models.py`
- Test: `tests/unit/netdisk_rapid/test_persistent_store_contract.py`
- Test: `tests/unit/netdisk_rapid/test_batch_coordinator.py`
- Test: `tests/unit/netdisk_rapid/test_share_lister.py`
- Test: `tests/unit/test_tg_rapid_picker_callbacks.py`

**Interfaces:**
- Produces: `BatchTaskRecord.provider`、`source_disposition`、`source_temp_resource_id`；这些字段只供内部恢复和 child 创建，不进 API view。
- Produces: `NetdiskRapidTaskService.submit_managed_openlist_directory(...)`。
- Produces: `NetdiskRapidFacade.submit_dynamic_directory(raw_url, password, path, ...)`。
- Consumes: batch owner ID 固定为 `batch_id`；每个 child owner 固定为 child `task_id`。

- [ ] **Step 1: 写批任务持久化与 owner RED 测试**

```python
batch = BatchTaskRecord(
    batch_id="batch-1",
    status=BatchStatus.PENDING,
    expansion_status=BatchExpansionStatus.PENDING,
    target_type="115_normal",
    target_cid="0",
    source_path="/mount/Season",
    created_at=now,
    updated_at=now,
    provider="guangya_share",
    source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
    source_temp_resource_id="openlist-dynamic:guangya_share:hash",
)
await persistent.create_batch(batch)
assert await persistent.get_batch("batch-1") == batch
```

`test_batch_coordinator.py` 增加断言：批任务创建时 batch owner active；child 继承 provider/resource/disposition 并取得 task owner；扩展完成或失败后 batch owner 被释放。

- [ ] **Step 2: 写 Telegram 动态整目录路由 RED 测试**

```python
await service._submit_dynamic_directory_and_watch(
    facade, job, "/mount/Season", target
)
assert facade.calls == [{
    "raw_url": job.url,
    "password": job.password,
    "path": "/mount/Season",
    "target_cid": "0",
    "target_type": "115_normal",
}]
```

光鸭、百度、天翼、迅雷均走该 generic dynamic 分支；夸克/UC bridge 分支保持不变。

- [ ] **Step 3: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_models.py tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_batch_coordinator.py tests/unit/netdisk_rapid/test_share_lister.py tests/unit/test_tg_rapid_picker_callbacks.py
```

Expected: FAIL；`BatchTaskRecord` 尚无 managed source 字段，dynamic 目录仍调用普通 `submit_openlist_directory`。

- [ ] **Step 4: 扩展批任务模型和 child 合同**

```python
@dataclass(frozen=True)
class BatchTaskRecord:
    # existing required fields remain first
    provider: str = "openlist"
    source_disposition: SourceDisposition | None = None
    source_temp_resource_id: str | None = None
    # existing optional fields continue here
```

`submit_managed_openlist_directory` 校验资源类型、mount path 前缀和 TTL。生成 `batch_id` 后先取得 batch owner，再创建 batch；任一步失败都释放刚取得的 owner，避免留下无 batch 的 owner 或无 owner 的可运行 batch：

```python
await self.store.acquire_temp_resource(
    resource.resource_id, batch_id, resource.expires_at
)
try:
    await self.store.create_batch(batch)
    await self.batch_worker.enqueue_batch(batch_id)
except BaseException:
    await self.store.release_temp_resource_owner(resource.resource_id, batch_id)
    raise
```

`BatchTransferCoordinator._create_child` 把 batch 的 provider、disposition 和 resource ID 传给 `create_batch_child_task`。coordinator 的 `start()` 用 `finally` 释放 batch owner；child owner 由现有 `_create_task` 获取。

- [ ] **Step 5: 接线 facade 与 Telegram**

`submit_dynamic_directory` 的顺序固定为 detect -> `hold_mount` -> 建 managed batch -> 释放 selection owner。Telegram 的 dynamic 整目录确认路径调用该方法，并继续挂现有 batch watcher。

- [ ] **Step 6: 运行 GREEN 验证**

Run Step 3 command. Expected: PASS。

- [ ] **Step 7: 提交 Task 5**

```bash
git add services/netdisk_rapid/models.py services/netdisk_rapid/task_store.py services/netdisk_rapid/persistent_store.py services/netdisk_rapid/task_service.py services/netdisk_rapid/batch_coordinator.py services/netdisk_rapid/facade.py tg_bot/features/rapid/service.py tests/unit/netdisk_rapid/test_models.py tests/unit/netdisk_rapid/test_persistent_store_contract.py tests/unit/netdisk_rapid/test_batch_coordinator.py tests/unit/netdisk_rapid/test_share_lister.py tests/unit/test_tg_rapid_picker_callbacks.py
git commit -m "fix(rapid): retain dynamic directory mount leases"
```

### Task 6: 关闭临时 storage 初始化、失败和取消路径的资源泄漏

**Files:**
- Modify: `services/netdisk_rapid/dynamic_storage.py`
- Modify: `services/netdisk_rapid/managed_source_cleaner.py`
- Modify: `services/netdisk_rapid/ingest_executor.py`
- Modify: `services/netdisk_rapid/task_runner.py`
- Modify: `services/netdisk_rapid/task_service.py`
- Test: `tests/unit/netdisk_rapid/test_dynamic_storage.py`
- Test: `tests/unit/netdisk_rapid/test_managed_source_cleaner.py`
- Test: `tests/unit/netdisk_rapid/test_ingest_executor.py`
- Test: `tests/unit/netdisk_rapid/test_task_runner.py`
- Test: `tests/unit/netdisk_rapid/test_task_service_lifecycle.py`

**Interfaces:**
- Produces: 新建 storage 首次 `list/get` 初始化失败时立即删除已取得的数字 storage ID。
- Produces: `ManagedSourceCleaner.release(resolved, task_id)` 只释放 owner；`cleanup(...)` 在交付成功后释放并尝试立即删除。
- Produces: 失败/取消释放 owner，资源保留到 TTL 供短期重试；后台 cleanup 最终删除且失败可重试。
- Produces: retry 在资源仍 pending 且未过期时重新取得 task owner。

- [ ] **Step 1: 写初始化事务 RED 测试**

```python
async def test_new_storage_is_rolled_back_when_first_item_initialization_fails() -> None:
    manager, store, adapter = build_manager(adapter=FailFirstListAdapter())
    with pytest.raises(NetdiskRapidError) as exc:
        await manager.acquire(detected_guangya(), owner_id="task-1")
    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert adapter.deleted_storage_ids == [17]
    resource = await store.get_temp_resource(dynamic_resource_id_for(detected_guangya()))
    assert resource is not None and resource.cleanup_status == "done"

async def test_reused_storage_failure_does_not_delete_another_owners_storage() -> None:
    # first owner creates; second owner hits an upstream failure
    assert adapter.deleted_storage_ids == []
```

`list_level` 和 `preview_directory` 也各覆盖一次新建后首个 list 失败回滚。

- [ ] **Step 2: 写失败/取消/retry owner RED 测试**

```python
result = await ingest.execute(
    record, progress_sink=None, cancel_requested=lambda: False
)
assert result.success is False
assert await store.has_active_temp_resource_owner(
    resource_id, record.task_id, now
) is False
assert (await store.get_temp_resource(resource_id)).cleanup_status == "pending"

await service.retry_task(record.task_id)
assert await store.has_active_temp_resource_owner(
    resource_id, record.task_id, now
) is True
```

另测 pending task 在进入 ingest 前取消也会释放 owner；成功且最后一个 owner 时立即删除；删除失败只标 `failed`，不改写成功结果。

- [ ] **Step 3: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_dynamic_storage.py tests/unit/netdisk_rapid/test_managed_source_cleaner.py tests/unit/netdisk_rapid/test_ingest_executor.py tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py
```

Expected: FAIL；当前首次初始化失败只等待 TTL，且失败/预执行取消路径不会主动释放 task owner。

- [ ] **Step 4: 实现 created/reused 区分与 rollback**

`_ensure_storage` 返回 `(TemporaryResourceRecord, created: bool)`。只有 `created=True` 且首次读取失败时执行：

```python
await self.store.release_temp_resource_owner(current.resource_id, owner_id)
try:
    await maybe_await(self.adapter.delete_temporary_storage(current))
except NetdiskRapidError as cleanup_exc:
    await self.store.mark_temp_cleanup_failed(current.resource_id, str(cleanup_exc))
    raise NetdiskRapidError(
        "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED",
        "PowerList failed temporary storage rollback requires retry",
    ) from cleanup_exc
else:
    await self.store.mark_temp_cleanup_done(current.resource_id)
```

复用记录失败时只释放当前 owner，不删除其他 owner 正在使用的 storage。

- [ ] **Step 5: 实现终态 owner 生命周期**

`OpenListIngestExecutor.execute` 在 `finally` 中对未成功清理的已解析 source 调用 `cleaner.release`。`NetdiskRapidTaskRunner._cancel/_fail` 对尚未 resolve 的记录调用 `ingest_executor.release_task(record)`；该方法只按精确 `source_temp_resource_id/task_id` 释放，不扫描路径。

`retry_task/retry_batch` 在 enqueue 前重新取得仍有效资源的 owner；资源已过期或 `done` 时返回 `OPENLIST_TRANSFER_SOURCE_NOT_OWNED`，要求重新发送分享，不伪造成功。

- [ ] **Step 6: 运行 GREEN 验证**

Run Step 3 command. Expected: PASS。

- [ ] **Step 7: 提交 Task 6**

```bash
git add services/netdisk_rapid/dynamic_storage.py services/netdisk_rapid/managed_source_cleaner.py services/netdisk_rapid/ingest_executor.py services/netdisk_rapid/task_runner.py services/netdisk_rapid/task_service.py tests/unit/netdisk_rapid/test_dynamic_storage.py tests/unit/netdisk_rapid/test_managed_source_cleaner.py tests/unit/netdisk_rapid/test_ingest_executor.py tests/unit/netdisk_rapid/test_task_runner.py tests/unit/netdisk_rapid/test_task_service_lifecycle.py
git commit -m "fix(rapid): close temporary storage lifecycle gaps"
```

### Task 7: 为光鸭来源增加进程内单并发 execution gate

**Files:**
- Create: `services/netdisk_rapid/provider_execution_gate.py`
- Modify: `services/netdisk_rapid/ingest_executor.py`
- Modify: `services/netdisk_rapid/runtime_factory.py`
- Create: `tests/unit/netdisk_rapid/test_provider_execution_gate.py`
- Modify: `tests/unit/netdisk_rapid/test_ingest_executor.py`
- Modify: `tests/unit/netdisk_rapid/test_runtime_factory.py`

**Interfaces:**
- Produces: `ProviderExecutionGate(capacities: Mapping[str, int])`。
- Produces: `async with gate.hold(provider)`；未配置 provider 为 passthrough。
- Consumes: `OpenListSourceResolver.provider_for(record)` 在实际 source resolve 前确定 gate key。
- Invariant: gate 覆盖 source resolve、rapid、PowerList copy、115 校验和 managed source release。

- [ ] **Step 1: 写并发 RED 测试**

```python
async def test_guangya_capacity_one_serializes_full_execution() -> None:
    gate = ProviderExecutionGate({"guangya_share": 1})
    entered = 0
    max_entered = 0

    async def run() -> None:
        nonlocal entered, max_entered
        async with gate.hold("guangya_share"):
            entered += 1
            max_entered = max(max_entered, entered)
            await asyncio.sleep(0)
            entered -= 1

    await asyncio.gather(run(), run())
    assert max_entered == 1
```

另测两个 123 任务都能同时到达 barrier；异常和 `CancelledError` 都释放 permit；恢复任务重新执行时重新获取 gate。

- [ ] **Step 2: 写 ingest 边界 RED 测试**

使用 recording gate 断言：

```python
assert events == [
    "gate-enter:guangya_share",
    "resolve",
    "rapid",
    "copy",
    "verify",
    "cleanup",
    "gate-exit:guangya_share",
]
```

transfer 失败和取消路径的 owner release 必须仍发生在 `gate-exit` 前。

- [ ] **Step 3: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_provider_execution_gate.py tests/unit/netdisk_rapid/test_ingest_executor.py tests/unit/netdisk_rapid/test_runtime_factory.py
```

Expected: FAIL；模块尚不存在且 runtime 未接线。

- [ ] **Step 4: 实现 gate 并包裹统一 ingest**

```python
class ProviderExecutionGate:
    def __init__(self, capacities: Mapping[str, int] | None = None) -> None:
        self._semaphores = {
            provider: asyncio.Semaphore(max(1, int(capacity)))
            for provider, capacity in (capacities or {}).items()
        }

    @asynccontextmanager
    async def hold(self, provider: str):
        semaphore = self._semaphores.get(str(provider or "").strip())
        if semaphore is None:
            yield
            return
        async with semaphore:
            yield
```

runtime 每次构建创建 `ProviderExecutionGate({"guangya_share": 1})`，不得使用模块级 asyncio primitive。ingest 先 `provider_for(record)`，随后在 `hold` 内运行现有完整线性流程。

- [ ] **Step 5: 运行 GREEN 与 asyncio guard 验证**

Run Step 3 command. Expected: PASS。

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/netdisk_rapid/test_async_contracts.py tests/contract/test_backend_hardening_guardrails.py
```

Expected: PASS。

- [ ] **Step 6: 提交 Task 7**

```bash
git add services/netdisk_rapid/provider_execution_gate.py services/netdisk_rapid/ingest_executor.py services/netdisk_rapid/runtime_factory.py tests/unit/netdisk_rapid/test_provider_execution_gate.py tests/unit/netdisk_rapid/test_ingest_executor.py tests/unit/netdisk_rapid/test_runtime_factory.py
git commit -m "feat(rapid): serialize Guangya source execution"
```

### Task 8: 更新 API、Telegram、管理后台和配置页的九盘产品合同

**Files:**
- Modify: `admin/routes_netdisk_rapid.py`
- Modify: `tg_bot/features/rapid/error_hints.py`
- Modify: `tg_bot/features/rapid/service.py`
- Modify: `frontend/src/features/config/components/RapidCapabilityStatus.vue`
- Modify: `frontend/src/features/config/components/panels/RapidPanel.vue`
- Modify: `frontend/src/features/config/components/ServiceRail.vue`
- Modify: `frontend/src/features/rapid/types.ts`
- Modify: `frontend/src/features/rapid/utils.ts`
- Modify: `frontend/src/features/rapid/components/RapidTaskCard.vue`
- Modify: `frontend/src/features/rapid/components/RapidTaskDetail.vue`
- Test: `tests/contract/test_netdisk_rapid_admin_api_contract.py`
- Test: `tests/unit/test_tg_rapid_error_hints.py`
- Test: `tests/unit/test_tg_rapid_callbacks_config.py`
- Test: `tests/unit/test_tg_rapid_picker_callbacks.py`
- Test: `tests/unit/test_tg_rapid_terminal_notification.py`
- Test: `frontend/tests/unit/features/config/RapidCapabilityStatus.test.ts`
- Test: `frontend/tests/unit/features/rapid/utils.test.ts`
- Test: `frontend/tests/e2e/rapid.spec.ts`
- Test: `frontend/tests/e2e/rapid-attempts.spec.ts`

**Interfaces:**
- Preserves: `GET /api/netdisk-rapid/capabilities` endpoint/envelope 和 `provider/label/status/message` 字段。
- Produces: capability 响应严格按 registry 返回九项。
- Produces: `providerLabel(provider)` 将九个稳定 ID 显示为中文名；未知值安全回退。
- Preserves: DOM field IDs `cloud115_rapid_openlist_base_url/token` 和 API payload `{base_url, token}`。

- [ ] **Step 1: 写 API 与 Telegram 九盘 RED 测试**

```python
assert [item["provider"] for item in response.json()["data"]["providers"]] == [
    "quark_share", "uc_share", "baidu_share", "123_share", "189_share",
    "thunder_share", "pikpak_share", "aliyun_share", "guangya_share",
]
assert "secret" not in str(response.json())

text, _ = build_error_hint("SOURCE_UNSUPPORTED_PROVIDER")
for label in (
    "夸克", "UC", "百度", "123云盘", "天翼云盘",
    "迅雷", "PikPak", "阿里云盘", "光鸭网盘",
):
    assert label in text
```

Telegram picker 增加光鸭 URL 的 probe、目录钻取、单文件 submit 和整目录 submit；错误测试分别证明配置错误给配置按钮、解析/密码错误不给 retry、限流/网络错误才给 retry。

- [ ] **Step 2: 写前端品牌与 provider label RED 测试**

```ts
expect(providerLabel('guangya_share')).toBe('光鸭网盘')
expect(providerLabel('thunder_share')).toBe('迅雷')
expect(providerLabel('unknown-provider')).toBe('unknown-provider')

const labels = wrapper.findAll('.rapid-cap-name').map((node) => node.text())
expect(labels).toEqual([
  '夸克', 'UC', '百度', '123云盘', '天翼云盘',
  '迅雷', 'PikPak', '阿里云盘', '光鸭网盘',
])
expect(wrapper.text()).toContain('PowerList 能力')
```

`RapidPanel` 组件测试必须断言两个既有 field ID 不变，且标题为 `PowerList（OpenList v4 兼容）`。

- [ ] **Step 3: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_netdisk_rapid_admin_api_contract.py tests/unit/test_tg_rapid_error_hints.py tests/unit/test_tg_rapid_callbacks_config.py tests/unit/test_tg_rapid_picker_callbacks.py tests/unit/test_tg_rapid_terminal_notification.py
```

```bash
cd frontend && pnpm test:unit -- tests/unit/features/config/RapidCapabilityStatus.test.ts tests/unit/features/rapid/utils.test.ts
```

Expected: 两组均 FAIL；当前支持列表为五盘，能力和传输文案仍显示 OpenList，前端无 `providerLabel`。

- [ ] **Step 4: 实现后端和 Telegram 产品文案**

API 继续按 registry 生成视图，只把用户可见 fallback message 改为 PowerList。Telegram 支持列表从 registry 派生，禁止再维护手写五盘字符串：

```python
_SUPPORTED_DISKS = "、".join(
    spec.display_name for spec in SUPPORTED_SHARE_PROVIDERS
)
```

配置检查显示 `PowerList（OpenList v4 兼容）`；error code 和配置键保持 `OPENLIST_*`/`NETDISK_RAPID_OPENLIST_*`。

- [ ] **Step 5: 实现前端显示名与品牌文案**

```ts
const PROVIDER_LABELS: Record<string, string> = {
  quark_share: '夸克',
  uc_share: 'UC',
  baidu_share: '百度',
  '123_share': '123云盘',
  '189_share': '天翼云盘',
  thunder_share: '迅雷',
  pikpak_share: 'PikPak',
  aliyun_share: '阿里云盘',
  guangya_share: '光鸭网盘',
}

export function providerLabel(value: string | null | undefined): string {
  const key = String(value || '').trim()
  return PROVIDER_LABELS[key] || key || '—'
}
```

Card/detail 使用该函数，不显示 raw provider ID。用户可见“OpenList 传输中/能力/连接”改为“PowerList 传输中/能力/连接”；source type 和内部 API 类型值保持原样。

- [ ] **Step 6: 运行 GREEN、类型和 E2E 验证**

Run both Step 3 commands. Expected: PASS。

```bash
cd frontend && pnpm typecheck
```

```bash
cd frontend && pnpm test:e2e -- tests/e2e/rapid.spec.ts tests/e2e/rapid-attempts.spec.ts
```

Expected: PASS；能力九项、PowerList 文案和任务详情无 raw provider ID。

- [ ] **Step 7: 提交 Task 8**

```bash
git add admin/routes_netdisk_rapid.py tg_bot/features/rapid/error_hints.py tg_bot/features/rapid/service.py frontend/src/features/config/components/RapidCapabilityStatus.vue frontend/src/features/config/components/panels/RapidPanel.vue frontend/src/features/config/components/ServiceRail.vue frontend/src/features/rapid/types.ts frontend/src/features/rapid/utils.ts frontend/src/features/rapid/components/RapidTaskCard.vue frontend/src/features/rapid/components/RapidTaskDetail.vue tests/contract/test_netdisk_rapid_admin_api_contract.py tests/unit/test_tg_rapid_error_hints.py tests/unit/test_tg_rapid_callbacks_config.py tests/unit/test_tg_rapid_picker_callbacks.py tests/unit/test_tg_rapid_terminal_notification.py frontend/tests/unit/features/config/RapidCapabilityStatus.test.ts frontend/tests/unit/features/rapid/utils.test.ts frontend/tests/e2e/rapid.spec.ts frontend/tests/e2e/rapid-attempts.spec.ts
git commit -m "feat(rapid): expose nine PowerList sources"
```

### Task 9: 增加 PowerList v4 合同 smoke 与四来源 fake E2E

**Files:**
- Create: `scripts/powerlist_contract_smoke.py`
- Create: `tests/unit/test_powerlist_contract_smoke.py`
- Modify: `tests/unit/netdisk_rapid/test_openlist_transfer_client.py`
- Modify: `tests/integration/test_netdisk_rapid_fake_server.py`
- Modify: `services/netdisk_rapid/README.md`

**Interfaces:**
- Produces: `snapshot --output /tmp/powerlist-contract-baseline.json`，输出不含 addition/token 的 storage 基线。
- Produces: `verify --baseline /tmp/powerlist-contract-baseline.json`，验证必需 driver、原 storage 四元组和唯一 `115 Open status=work`。
- Produces: 只有显式调用 `transfer --source "$POWERLIST_SMOKE_SOURCE" --destination "$POWERLIST_SMOKE_DESTINATION"` 才执行写操作；它验证 `list/get/link/copy/info`，可选 `--exercise-cancel-retry` 进一步验证 `cancel/retry` 后同一 task 成功。
- Produces: `REQUIRED_POWERLIST_DRIVERS: frozenset[str]`，固定包含九盘合同所需的分享与账号 driver 名。
- Consumes: Token 只从 `NETDISK_RAPID_OPENLIST_TOKEN` 环境变量读取。

- [ ] **Step 1: 写 smoke report RED 测试**

```python
report = build_contract_report(
    storages=(OpenListStorageView(1, "115 Open", "/115", "work"),),
    driver_names=REQUIRED_POWERLIST_DRIVERS,
    capabilities=OpenListCapabilities(
        "discovered",
        tuple(
            OpenListProviderCapability(spec.name, True, True)
            for spec in dynamic_openlist_provider_specs()
        ),
        datetime.now(UTC),
    ),
)
assert set(report) == {"checked_at", "storages", "driver_names", "providers"}
assert report["storages"] == [{
    "id": 1, "driver": "115 Open", "mount_path": "/115", "status": "work",
}]
payload = json.dumps(report).lower()
assert "token" not in payload
assert "addition" not in payload
```

另测缺 `GuangYaPanShare`、storage 状态漂移、多个/零个工作中的 `115 Open` 均使 verify 返回非零；错误输出只列 driver/mount/status，不打印响应 body。

- [ ] **Step 2: 写 PowerList task fixture RED 测试**

在 `test_openlist_transfer_client.py` 增加 PowerList 形状：`data.tasks[0]` 同时包含整数 `state`、非终态 `status`、字符串 `progress`、字符串 `total_bytes`；断言 parse 正确。再增加 `NaN` progress、负字节、多个 tasks 的拒绝测试，错误消息不得包含 token。

- [ ] **Step 3: 写四来源 fake E2E RED 测试**

对 `baidu_share/189_share/thunder_share/guangya_share` 参数化执行：

```text
URL detect
-> capability ready
-> create expected PowerList storage driver/addition
-> list selected file
-> rapid miss
-> /api/fs/copy + /api/task/copy/info
-> target verification
-> delete temporary storage
```

断言最终 `TransferMode.OPENLIST_COPY`，且 fake server 请求日志不含 plaintext password、Bearer token 或 addition dump。光鸭另加两个并发任务的串行事件断言；迅雷 `.cas` 缺 `189CloudPC` 时在 copy 前失败。

- [ ] **Step 4: 运行 RED 验证**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_powerlist_contract_smoke.py tests/unit/netdisk_rapid/test_openlist_transfer_client.py tests/integration/test_netdisk_rapid_fake_server.py
```

Expected: FAIL；smoke 工具和四来源 fake 流程尚不存在。

- [ ] **Step 5: 实现只读 snapshot/verify 和显式 transfer 子命令**

脚本复用 `OpenListHttpApiClient`、`OpenListCapabilityGateway` 和 `OpenListTransferClient`，不得复制 HTTP 解析逻辑：

```python
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify PowerList's OpenList v4 contract"
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("NETDISK_RAPID_OPENLIST_BASE_URL", ""),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    snapshot = subparsers.add_parser("snapshot")
    snapshot.add_argument("--output", required=True)
    verify = subparsers.add_parser("verify")
    verify.add_argument("--baseline", required=True)
    transfer = subparsers.add_parser("transfer")
    transfer.add_argument("--source", required=True)
    transfer.add_argument("--destination", required=True)
    transfer.add_argument("--exercise-cancel-retry", action="store_true")
    return parser
```

入口缺 Base URL/Token 时退出 2；snapshot/verify 不发 fs 写请求；只有显式 transfer 子命令允许 copy。transfer 先通过 `OpenListHttpApiClient.list_path/get_path_item/get_link` 验证三个 fs 响应，只把路径、文件名和大小写入脱敏结果，绝不输出 link URL/header。它随后通过 `OpenListTransferClient` 提交并轮询单个 copy task；带 `--exercise-cancel-retry` 时必须观察到 cancel 终态，再 retry 同一 task 并轮询至 succeeded，若 fixture 太小而在 cancel 前完成则明确失败并要求换更大的隔离文件，不能伪造通过。输出 JSON 中不包含 token、addition、download URL 或完整错误 body。

`REQUIRED_POWERLIST_DRIVERS` 使用以下固定值，不从 baseline 反推：

```python
REQUIRED_POWERLIST_DRIVERS = frozenset({
    "Quark", "UC",
    "BaiduShare2", "BaiduNetdisk",
    "123PanShare",
    "189Share", "189CloudPC",
    "ThunderShare", "ThunderBrowser",
    "PikPakShare",
    "AliyundriveShare", "AliyundriveOpen",
    "GuangYaPanShare", "GuangYaPan",
})
```

- [ ] **Step 6: 实现 fake server 合同并补 README 命令**

```bash
test -n "$NETDISK_RAPID_OPENLIST_TOKEN" && NETDISK_RAPID_OPENLIST_BASE_URL="${NETDISK_RAPID_OPENLIST_BASE_URL:-http://127.0.0.1:5244}" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py verify --baseline /tmp/powerlist-contract-baseline.json
```

不得把真实 Token、真实分享 URL或本机 storage addition 写入 README/fixture。

- [ ] **Step 7: 运行 GREEN 验证**

Run Step 4 command. Expected: PASS。

- [ ] **Step 8: 提交 Task 9**

```bash
git add scripts/powerlist_contract_smoke.py tests/unit/test_powerlist_contract_smoke.py tests/unit/netdisk_rapid/test_openlist_transfer_client.py tests/integration/test_netdisk_rapid_fake_server.py services/netdisk_rapid/README.md
git commit -m "test(rapid): add PowerList contract smoke"
```

### Task 10: 执行完整静态与回归门禁

**Files:**
- Verify only; no planned production edits.

- [ ] **Step 1: 运行 Rapid 后端定向回归**

```bash
npm run test:clean -- tests/unit/netdisk_rapid tests/contract/test_netdisk_rapid_admin_api_contract.py tests/contract/test_netdisk_rapid_dynamic_storage_contract.py tests/contract/test_netdisk_rapid_openlist_contract.py tests/integration/test_netdisk_rapid_fake_server.py tests/unit/test_tg_rapid_callbacks_config.py tests/unit/test_tg_rapid_error_hints.py tests/unit/test_tg_rapid_picker_callbacks.py tests/unit/test_tg_rapid_submit_service.py tests/unit/test_tg_rapid_terminal_notification.py tests/unit/test_powerlist_contract_smoke.py
```

Expected: PASS，且 `npm run clean` 报 `[OK] transients is clean`。

- [ ] **Step 2: 运行前端完整 Rapid 验证**

```bash
cd frontend && pnpm test:unit -- tests/unit/features/config/RapidCapabilityStatus.test.ts tests/unit/features/rapid && pnpm typecheck && pnpm build
```

Expected: PASS。

- [ ] **Step 3: 运行 lint 与 format**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache services/netdisk_rapid admin/routes_netdisk_rapid.py tg_bot/features/rapid tests/unit/netdisk_rapid tests/unit/test_powerlist_contract_smoke.py tests/integration/test_netdisk_rapid_fake_server.py scripts/powerlist_contract_smoke.py
```

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff format --check --no-cache services/netdisk_rapid admin/routes_netdisk_rapid.py tg_bot/features/rapid tests/unit/netdisk_rapid tests/unit/test_powerlist_contract_smoke.py tests/integration/test_netdisk_rapid_fake_server.py scripts/powerlist_contract_smoke.py
```

Expected: both PASS。

- [ ] **Step 4: 检查最终 diff 和临时产物**

```bash
git status --short && git diff --check && npm run clean && git status --short
```

Expected: 只包含预期实现文件，`git diff --check` 无输出，第二次 status 不新增缓存。完成后进入 `docs/superpowers/plans/2026-07-27-powerlist-single-instance-migration.md`，不得跳过迁移前 snapshot。
