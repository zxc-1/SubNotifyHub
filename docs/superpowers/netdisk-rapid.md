# 网盘秒传（Netdisk Rapid）

## 秒传到底是什么

秒传不是跨网盘搬运真实数据，而是**目标端 hash 复用**：把源文件的哈希/元数据提交给目标网盘，
目标端如果已存在相同内容，就直接在目标账号下"挂"出一份引用，无需上传字节。命中与否完全取决于
目标端是否已有该内容，以及我们能否提供它要求的材料。

## 各目标端的材料要求

### 115（`115_normal` / `115_open`）

- 需要 **SHA1 + preid（前 128KiB 的 SHA1）**，外加文件大小、文件名、目标目录 cid。
- 部分情况下还会触发 **sign_check 二次校验**（服务端要求回传指定字节区间的 SHA1）。
- 成功标志：`reuse == true` 或 `status == 2`。
- 这是当前**唯一真正可执行**的目标。

### OpenList 来源读取策略

- OpenList **有 SHA1** 时：只读前 128KiB 计算 preid，不下载整文件。
- OpenList **没有 SHA1** 且开启 Hybrid 时：会**完整读取源文件**（不超过 Hybrid 上限）在本地算 SHA1，
  产生完整下载流量。默认 `NETDISK_RAPID_HYBRID_MAX_BYTES=0`（关闭），避免意外的整文件读取。

## MD5 / GCID 的价值边界

- 对 **115 不够**：115 只认 SHA1 + preid，MD5/GCID 无法直接命中。
- 对 **123 / 光鸭** 等目标有价值：它们接受 MD5 或 GCID 复用。
- 因此 provider hash bridge 会保留 MD5/GCID，供未来非-115 目标使用，但不会拿它去强行试 115。

## Direct link / 302 不是转存成功

- 拿到目标端直链或 302 跳转，只是**播放兜底**，文件并没有进入目标账号。
- 不要把 direct-link-only 当作转存成功；它在审计轨迹里是独立 phase，不计入成功态。

## 流量风险与推荐配置

| 场景 | 建议 Hybrid 上限 | 说明 |
|------|-----------------|------|
| 小文件库 | 1 GiB | 命中失败时整文件读取代价可控 |
| 普通剧集 | 5 GiB | 单集体积可接受 |
| 电影库 | 20 GiB（谨慎启用） | 单文件大，整文件读取流量高，确认带宽成本后再开 |

- `NETDISK_RAPID_HYBRID_MAX_BYTES` 默认 `0`：不开启 Hybrid，绝不因缺 SHA1 而偷偷读整文件。
- `NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED` 默认关闭：rapid miss 后**会真实上传**源文件，
  产生完整下载 + 上传双向流量，按需开启并设好 `NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES`。

## Target adapter contracts

新增目标策略前，先更新 `TargetAdapterSpecRegistry` 与对应测试。任意目标策略只有观察到该目标自己的 success marker 时才能上报 `success`。元数据复制（`cd2_copy`）与直链（`direct_link`）属于独立语义，不得当作 hash 秒传成功上报。

| 目标 | 必备材料 / 任一哈希 | 成功标记 | 语义 |
|------|--------------------|----------|------|
| 115_normal / 115_open | sha1 + preid + size + name + target_cid | reuse == true, status == 2 | hash_rapid |
| 123 | md5 或 sha1 | Reuse == true | hash_rapid |
| guangya（光鸭） | md5 或 gcid | code == 156 | hash_rapid |
| aliyun（阿里） | pre_hash + content_hash + proof_code | rapid_upload == true | hash_rapid |
| baidu（百度） | content_md5 + slice_md5 + content_crc32 | return_type == 2 | hash_rapid |
| quark / uc | md5 + sha1 + task_id 证明链 | finish == true | hash_rapid |
| 189（天翼） | md5 + target_path | FileDataExists == 1 | hash_rapid |
| pikpak | sha1 | Resumable == nil | hash_rapid |
| cd2_copy | — | — | metadata_copy（非秒传） |
| direct_link | — | — | direct_link_only（播放兜底，非转存成功） |
