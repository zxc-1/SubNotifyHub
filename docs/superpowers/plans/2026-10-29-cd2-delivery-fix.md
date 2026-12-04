# CD2 投递修复（CloudAPI + gRPC 两种模式）

第六轮核查发现 CD2 投递链路本身是坏的（`docs/superpowers/specs/2026-10-26-config-panels-redesign-design.md` 第六轮「新发现」）。用户要求两种模式都修。分支 `fix/cd2-delivery`，基于 `feat/config-panels-redesign`（PR #290）。

## 已核实的事实

来源：镜像锁定的 `python-clouddrive2==2.0.8.1.2`（proto 与客户端源码）、官方 `https://www.clouddrive2.com/api/clouddrive.proto` 和 gRPC API Guide（2026-10-29 读取）。

- 两种模式是同一个 gRPC 服务 `CloudDriveFileSrv`，区别只在鉴权：CloudAPI 用账号密码 `GetToken` 换 JWT，gRPC 用 API Token。库的 `CloudDriveClient` 只是这套 stub 的薄封装。
- `AddOfflineFiles(AddOfflineFileRequest{urls: string, toFolder: string})` → `FileOperationResult{success, errorMessage, resultFilePaths}`。没有任务 ID；只对 `canOfflineDownload=true` 的目录有效。
- `ListOfflineFilesByPath(FileRequest{path, forceRefresh})` → `OfflineFileListResult{offlineFiles, status}`，不分页。
- `ListAllOfflineFiles(OfflineFileListAllRequest{cloudName, cloudAccountId, page})` → `OfflineFileListAllResult{pageNo, pageRowCount, pageCount, totalCount, status, offlineFiles}`。页码从 0 还是 1 开始，文档和 proto 都没写。
- `OfflineFile{name, size, url, status, infoHash, fileId, add_time, parentId, percendDone, peers}`；`OfflineFileStatus`：INIT=0、DOWNLOADING=1、FINISHED=2、ERROR=3、UNKNOWN=4。
- `RemoveOfflineFiles`、`RestartOfflineTask` 都按 `infoHash` 定位任务，所以 infoHash（磁力的 btih）就是任务 ID。
- CD2 没有离线任务完成的回调，推送消息类型里也没有离线下载。`/cd2/task` 只有用户自建的脚本会调，任务终态只能靠轮询。

## 现状的问题

1. CloudAPI 提交：dict 里 `urls` 传列表、目录字段叫 `savePath`，库的 `ParseDict` 抛 `ParseError`（不是 `TypeError`），回退分支接不住，必然失败。
2. 提交失败时丢掉 CD2 返回的 `errorMessage`。
3. 轮询：CloudAPI 先查 `download_tasklist`（本地下载列表，和离线任务无关），再试一串不存在的 RPC，最后返回 `unknown`；gRPC 模式每个 RPC 都不带请求体调用，全部 `TypeError`，每轮报错。匹配时先取 `fileId` 再取 `infoHash`，按 btih 永远对不上。
4. `mkdirp`/`stat` 拼出 `//dl`；`CreateFolder` 不看 `result.success`；`FindFileByPath` 的连接、鉴权错误被当成「目录不存在」，接着去建目录。
5. CloudAPI 的 RPC 走库的 `async_stub`（grpclib，另一套 HTTP/2 实现），没有超时；gRPC 模式也没有超时。
6. `/cd2/task` 没配 Secret 时不鉴权，任何人都能伪造第一个终态。

## 方案

- 传输：两种模式都用 grpcio 同步 stub + metadata，在线程里调用，单次 RPC 30 秒超时；`grpc.RpcError` 转成 `Cd2RpcError`（带状态码和人话原因）。CloudAPI 用库的 `cli.stub`（和登录同一个 channel），gRPC 用自建 channel 的 stub。
- 提交：直接调 `AddOfflineFiles(AddOfflineFileRequest(urls=磁力, toFolder=目录))`。`success=false` 时先查一次离线列表：任务已经在列表里（重复提交、上次超时其实已受理）就当作已提交；否则报 CD2 的 `errorMessage`。任务 ID 取磁力的 btih（小写 hex，base32 转 hex）。删掉按函数名、字段名猜接口的兼容层。
- 轮询：按 btih 找任务。先 `ListOfflineFilesByPath(path=保存目录, forceRefresh=True)`；没找到、且配置了 `cloud_name`/`cloud_account_id` 时再翻 `ListAllOfflineFiles`：从第 0 页开始，下一页取 `max(本页, 返回的 pageNo) + 1`，按 infoHash 去重，读满 `totalCount`、`totalCount` 为 0 或翻到空页就停，最多 20 页。这样 0 起始、1 起始、把第 0 页当第 1 页的服务端都能翻完，也不会重复计数。同一轮里同一个目录只查一次（缓存挂在客户端上，提交后清空）。匹配 `infoHash`，兼容大小写和 base32，也从 `url` 里取 btih。状态按 `OfflineFileStatus` 映射；找不到返回 `not_found`。
- 进度：`percendDone` 按 0–100 的百分数处理（字段名就是 percent，115 等云盘的离线进度也是 0–100），小数舍去免得没下完显示 100；FINISHED 一律 100；NaN、无穷不写进度。
- 找不到的任务：按退避继续找。第 12 次起（约 70 分钟）且上一轮也是 `not_found` 才标记失败并通知：一直没出现的任务照常在第 12 次失败；已经在下载、某一轮列表恰好没返回它的任务，要连续两轮找不到才判失败。
- 目录：`_norm_path` 合并连续斜杠；`FindFileByPath` 和库自己的用法一致，`path` 填完整路径、`parentPath` 留空；返回 NOT_FOUND 或空对象才算不存在，连接、鉴权、超时错误直接抛出；`CreateFolder` 检查 `result.success`，回 ALREADY_EXISTS（并发建同一目录）当作已存在。
- 回调：没配 Secret 时 `/cd2/task` 返回 403 且不解析请求体；CD2 面板的回调说明、占位符、保存路径规则、「任务进度查询」说明同步修改。

## 步骤

- [x] RED：`tests/unit/integrations/test_cd2_delivery.py`，进程内假 CD2 gRPC 服务端，两种模式参数化
- [x] 传输层：统一 stub、超时、错误转换
- [x] 提交：请求体、errorMessage、重复提交、btih 任务 ID
- [x] 轮询：两个列表 RPC、匹配、状态映射、每轮缓存；`not_found` 终态
- [x] 目录：斜杠、CreateFolder 结果、错误分类
- [x] `/cd2/task` 无 Secret 403，调整依赖「无 Secret 放行」的测试，面板文案
- [x] 删掉锁定虚构接口的旧测试（在 PR 里逐个列出）
- [ ] `npm run pr:gate`、推送、开 PR

## 验证与风险

- 单测对着进程内的假 CD2 服务端跑真实 proto 和 stub，能证明请求类型、字段、RPC 名和 metadata 是对的；证明不了 CD2 服务端的行为。
- 没有真实 CD2 环境：提交到真实网盘、真实任务的状态和进度没有验证，需要用户在真实 CD2 上试一次（步骤写在 PR 里）。
- 未核实：`ListOfflineFilesByPath` 返回的是这个网盘账号的全部离线任务还是只限该目录（按 btih 匹配，两种都不影响结果）；`percendDone` 按 0–100 处理，若真实是 0–1，下载中会显示 0%（只影响进度显示，FINISHED 仍是 100）；`cloudAccountId` 对应 `CloudAPI.userName` 只是推测，所以不自动推导，只用用户配置的值；`CreateFolder` 在目录已存在时回 ALREADY_EXISTS 还是 `result.success=false`。
- 已完成的任务如果被网盘在我们看到 FINISHED 之前就从离线列表里清掉，会按「任务未找到」判失败（文件其实已经下好）。
- 旧任务行 `save_path` 为空时，轮询用当前配置的默认目录；默认目录改过的话可能找不到，12 次后标记失败。
