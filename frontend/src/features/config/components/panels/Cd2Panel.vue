<script setup lang="ts">
// features/config/components/panels/Cd2Panel.vue —— CloudDrive2（cd2）投递配置
// cd2 投递配置已从 NSFW 设置弹窗迁移到统一配置中心（.env + pydantic Settings，
// field_registry 的 crawler_cd2 段）。本面板统一管理 cd2 的连接参数、保存路径与鉴权。
// 「测试连接」走 crawler api（/admin/crawler/api/settings/test-cd2），用 base_url 探测。

import { useConfigStore } from '../../store'
import { useCrawlerApi } from '@/features/crawler/api'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSegment from '../FieldSegment.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'

const CD2_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/><path d="M9 13l2 2 4-4"/></svg>`

const MODE_OPTIONS = [
  { value: 'cloudapi', label: 'CloudAPI（HTTP）' },
  { value: 'grpc', label: 'gRPC' },
]

const store = useConfigStore()
const crawlerApi = useCrawlerApi()
const toast = useToast()

async function onTest(): Promise<void> {
  store.setServiceState('cd2', { status: 'loading' })
  const t0 = performance.now()
  try {
    // 后端 /settings/test-cd2 把整个 body 当 cfg；用当前已保存/编辑的 base_url 探测。
    const baseUrl = String(store.current.crawler_cd2_base_url ?? '').trim()
    const data = (await crawlerApi.settings.testCd2({ base_url: baseUrl })) as {
      ok?: boolean
      message?: string
    }
    const ms = performance.now() - t0
    if (data?.ok) {
      store.setServiceState('cd2', { status: 'ok', latency_ms: ms, message: data.message || '连接成功' })
      toast.success(data.message || 'CloudDrive2 连接成功')
    } else {
      const msg = data?.message || '连接失败'
      store.setServiceState('cd2', { status: 'err', message: msg })
      toast.error(`CloudDrive2 不可用：${msg}`)
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('cd2', { status: 'err', message: msg })
    toast.error(`CloudDrive2 不可用：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel" data-panel="cd2">
    <PanelHeader
      :icon="CD2_ICON"
      service="cd2"
      title="CloudDrive2"
      subtitle="cd2 投递 · 连接 · 鉴权"
      can-test
      @test="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">投递与连接</span>
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="crawler_cd2_enabled" label="启用 cd2 投递" />
          <FieldCheckbox id="crawler_cd2_auto_mkdir" label="自动创建保存目录" />
        </div>
        <div class="svc-grid-2">
          <FieldSegment id="crawler_cd2_mode" label="连接模式" :options="MODE_OPTIONS" />
          <FieldInput id="crawler_cd2_save_path" label="保存路径" placeholder="/path/to/save" />
        </div>
        <div class="svc-grid-2">
          <FieldInput
            id="crawler_cd2_base_url"
            label="服务地址（CloudAPI）"
            type="url"
            placeholder="http://127.0.0.1:19798"
          />
          <FieldInput
            id="crawler_cd2_grpc_addr"
            label="gRPC 地址"
            placeholder="127.0.0.1:19797"
          />
        </div>
      </section>

      <details class="svc-section" open>
        <summary>账号与鉴权</summary>
        <div class="svc-grid-2">
          <FieldInput id="crawler_cd2_username" label="用户名" placeholder="CloudDrive2 用户名" />
          <FieldSecret
            id="crawler_cd2_password"
            label="密码"
            placeholder="CloudDrive2 密码"
            hint="敏感字段，只写入请求体，不在页面 diff 中明文展示"
          />
        </div>
        <FieldSecret
          id="crawler_cd2_token"
          label="访问 Token"
          placeholder="CloudDrive2 API Token"
          hint="敏感字段，只写入请求体，不在页面 diff 中明文展示"
        />
        <FieldSecret
          id="crawler_cd2_webhook_secret"
          label="Webhook 鉴权 Secret"
          placeholder="用于校验 CD2 回调 X-CD2-Token"
          hint="敏感字段；CD2 回调鉴权使用，留空表示不校验"
        />
      </details>

      <details class="svc-section">
        <summary>云盘绑定（可选）</summary>
        <div class="svc-grid-2">
          <FieldInput id="crawler_cd2_cloud_name" label="云盘名称" placeholder="115网盘" />
          <FieldInput
            id="crawler_cd2_cloud_account_id"
            label="云盘账号 ID"
            placeholder="cloud account id"
          />
        </div>
      </details>
    </div>
  </article>
</template>
