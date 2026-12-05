# HDHive 付费解锁：结果说不准时不换接口重发（2026-12-05）

## 问题

一次「确认解锁」由 `tg_bot/features/hdhive/service.py::unlock_resource` 处理，按 签名接口 → 资源页接口（Server Action）→ 旧 Go API 依次尝试：

- 签名接口出任何异常（含读超时）、返回不是 JSON、`success` 不是 `True`、解不开旧版加密数据，都返回 `None`，换资源页接口再解锁一次。
- 资源页接口返回格式不认识、5xx、超时，换旧 Go API 再解锁一次。
- 资源页接口返回空结果时，`client._call_with_retry` 自己还会刷新动作 ID 重发、再重新登录重发。

请求其实已经到了 HDHive、只是回应丢了时，一次点击可能发出好几次解锁请求，会不会重复扣分取决于 HDHive 是否幂等（没法不花积分去试）。

## 改法

只有确定这次没解锁，才换下一条链路：

| 情况 | 处理 |
|------|------|
| 没有签名会话；加密参数、握手失败；连接没建好（`ConnectError` / `ConnectTimeout` / `PoolTimeout` / `ProxyError` 等） | 请求没发出去，换下一条 |
| HTTP 4xx；`success` 明确是 `False`；资源页接口 `response.success` 是 `False` | HDHive 处理了并拒绝，换下一条 |
| 读写超时、对方断开、5xx、返回不是 JSON、没有 `success`、资源页空结果或格式不认识 | 可能已经解锁：不再重发 |

- 结果说不准时用不扣分的 `get_resource_url` 查链接：查到就当解锁成功，查不到抛 `HDHiveUnlockUncertain`，回执写「⚠️ 解锁结果不确定」，说明可能已经扣了积分、没有自动重试，留着「返回资源列表」。
- 解锁前先用不扣分的签名接口查一次链接，查到就直接用。这样用户在「结果不确定」后再点一次不会重复扣分；没有签名会话时查不了，回执改成请用户先到 HDHive 网页上看。
- `success: true` 但解不开返回的旧版加密数据时，按解锁成功返回，链接交给不扣分的接口去取（原来会换接口再解锁一次）。
- 资源页接口的 401/403 重新登录后重发、404 刷新动作 ID 后重发保留：请求被拒，动作没执行。查链接（不扣分）的空结果重发不变。

## 验证

- 新增 `tests/unit/test_hdhive_unlock_does_not_resend.py`，并在 `tests/unit/test_hdhive_fetch_receipt_and_unlock_once.py` 补了回执用例；改代码前 25 个失败，改后全部通过。
- HDHive 相关 34 个测试文件、`tests/unit` + `tests/contract` 全量通过。

## 没验证的

- 12-05 发现 hdhive.com 已经不是 HDHive：页面只有一行跳到 `/lander` 的脚本，DNS 指向 Afternic 的停放地址（NS 是 `ns3/ns4.afternic.com`，域名在售），开发环境登录失败。所以这次改动没法在真实 HDHive 上验，HDHive 的签名链接接口对未解锁资源具体回什么也没核对到。
- HDHive 对同一资源重复解锁是否只扣一次，仍然不知道；这次改动让程序不再自己重发，用户在「结果不确定」后再点时先查链接。
