<script setup lang="ts">
// features/config/components/panels/RapidPanel.vue —— Rapid 转存（OpenList 秒传）
// 字段 group 仍属 cloud115（见 fieldRegistry），仅在 rail 上与 115 网盘平级独立成页。
// 任务监控/重试界面在 features/rapid/RapidTasksPage.vue（路由 /admin/rapid），此处只管配置。

import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldList from '../FieldList.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'

const RAPID_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`
</script>

<template>
  <article class="svc-panel" data-panel="rapid">
    <PanelHeader
      :icon="RAPID_ICON"
      service="rapid"
      title="Rapid 转存"
      subtitle="OpenList 秒传 · 哈希命中 · 上传回退"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">OpenList 连接</span>
        </div>
        <div class="svc-grid-2">
          <FieldInput
            id="cloud115_rapid_openlist_base_url"
            label="OpenList Base URL"
            type="url"
            placeholder="https://openlist.example.test"
          />
          <FieldSecret
            id="cloud115_rapid_openlist_token"
            label="OpenList Token"
            placeholder="OpenList API Token"
            hint="敏感字段，只写入请求体，不在页面 diff 中明文展示"
          />
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="cloud115_rapid_enabled" label="启用 Rapid 转存入口" />
          <FieldCheckbox id="cloud115_rapid_allow_hybrid_hash" label="允许流式计算 SHA1 后秒传" />
        </div>
      </section>

      <details class="svc-section">
        <summary>秒传与回退</summary>
        <div class="svc-grid-2">
          <FieldInput
            id="cloud115_rapid_hybrid_max_bytes"
            label="Hybrid 最大字节数"
            type="number"
            :min="0"
            hint="仅当 OpenList 没有 SHA1 时生效；会完整读取不超过该大小的源文件来计算 SHA1。建议 1GiB-5GiB 起步，电影库谨慎设置 20GiB 以上。"
          />
          <FieldInput
            id="cloud115_rapid_upload_fallback_max_bytes"
            label="上传 fallback 最大字节数"
            type="number"
            :min="0"
            hint="rapid miss 后会真实上传源文件，产生完整下载与上传流量。"
          />
        </div>
        <div class="form-check-group">
          <FieldCheckbox
            id="cloud115_rapid_upload_fallback_enabled"
            label="允许 rapid miss 后上传 fallback"
          />
        </div>
        <p class="form-hint">
          直链/302 只表示来源可播放或可取流，不代表目标网盘已创建文件；direct-link-only
          仅作为尝试轨迹记录，不能当作转存成功。
        </p>
        <FieldList
          id="cloud115_rapid_dynamic_openlist_providers"
          label="动态 OpenList provider 白名单"
          placeholder="quark_share, uc_share"
          hint="逗号分隔；只允许可信内部配置，不信任外部用户传入 provider_hint"
        />
      </details>

      <details class="svc-section">
        <summary>批量与清理</summary>
        <div class="svc-grid-3">
          <FieldInput
            id="cloud115_rapid_batch_max_concurrency"
            label="批量并发上限"
            type="number"
            :min="1"
            :max="8"
          />
          <FieldInput
            id="cloud115_rapid_temp_resource_ttl_seconds"
            label="临时资源 TTL（秒）"
            type="number"
            :min="60"
          />
          <FieldInput
            id="cloud115_rapid_cleanup_batch_size"
            label="清理批大小"
            type="number"
            :min="1"
          />
        </div>
      </details>
    </div>
  </article>
</template>
