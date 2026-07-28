# PowerList 本地兼容镜像

本目录将固定的 PowerList `addd657` 与一组最小兼容补丁构建为本地镜像
`subnotifyhub/powerlist-compat:addd657-v1`。镜像不会被推送到任何 registry。

兼容补丁只处理三件事：

- 缺少 PowerList Web 凭据的 `AliyundriveOpen` 兼容旧 `AccessToken` 键并保留原 Open API 初始化；
- 缺少 Cookie 的 `BaiduNetdisk` 兼容旧 `AccessToken` 键并保留 OAuth 个人盘能力；
- 启动迁移包含 `model.Token`，以创建 `x_tokens`。

百度分享转存仍需要与 OAuth token 同账号的 Cookie；OAuth-only fallback 不扩展这项能力。

## 构建

前置条件：Docker、Git、curl、tar，以及包含固定提交和兼容提交的干净 PowerList checkout。

```sh
./deploy/powerlist_compat/build_local.sh /Users/dala/Desktop/emby-orbstack/powerlist_compat_src
```

脚本会依次：

1. 校验 `upstream.env` 中的提交、镜像 digest、前端包 digest 和补丁 digest；
2. 在临时 worktree 中把补丁应用到固定上游提交，并比对最终 Git tree；
3. 使用固定 Go 1.26.4 builder 运行三个目标 package 测试；
4. 下载并校验固定 `v4.2.3` 前端，再构建静态二进制；
5. 以固定 PowerList runtime digest 封装本地镜像，并验证 Go 版本和组合 commit metadata。

成功时只输出本地 tag、image ID 和 `version`。组合 Commit ID 的格式为
`addd657+08efd27`：前者是固定上游，后者是已审计兼容提交。

## 约束

- 不在运行中的数据目录直接试跑镜像；先停止单实例并复制出候选目录。
- 不复用 stock PowerList 失败试跑产生的数据目录。
- 切换前后都必须核对 storage 的 `id/driver/mount_path/status` 脱敏元组。
- 原 OpenList 数据目录和固定回滚镜像至少保留 14 天。
