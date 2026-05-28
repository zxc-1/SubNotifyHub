<script setup lang="ts">
// features/config/components/panels/Cloud115Panel.vue —— 115 网盘
// 旧版蓝本：static/admin_config/src/pages/cloud115.js render() + templates/pages/admin_config.html #cloud115QrModal

import { onBeforeUnmount, ref, watch } from 'vue'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldList from '../FieldList.vue'
import FieldSegment from '../FieldSegment.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()

const CLOUD_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg>`
const QR_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><line x1="14" y1="14" x2="14" y2="21"/><line x1="18" y1="14" x2="21" y2="14"/><line x1="14" y1="18" x2="18" y2="18"/><line x1="18" y1="18" x2="18" y2="21"/></svg>`

const QR_APP_OPTIONS = [
  { value: 'alipaymini', label: '支付宝小程序' },
  { value: 'web', label: 'Web 浏览器' },
  { value: 'android', label: 'Android' },
  { value: 'ios', label: 'iOS' },
]
const DUP_MODE_OPTIONS = [
  { value: '', label: '默认' },
  { value: 'count', label: '计数模式' },
  { value: 'window', label: '时间窗口模式' },
]

async function onTest(): Promise<void> {
  store.setServiceState('cloud115', { status: 'loading' })
  const t0 = performance.now()
  try {
    const data = (await store.api.tests.cloud115()) as { uid?: string | number; message?: string }
    const ms = performance.now() - t0
    const uid = data?.uid ? `UID=${data.uid}` : '在线'
    store.setServiceState('cloud115', { status: 'ok', latency_ms: ms, message: uid })
    toast.success(`115 云盘可用 · ${uid}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('cloud115', { status: 'err', message: msg })
    toast.error(`115 云盘不可用：${msg}`)
  }
}

// ============ QR 扫码登录 ============

const qrOpen = ref(false)
const qrImage = ref<string>('')
const qrStatus = ref<string>('')
let qrAborted = false
let qrSessionId = 0

function closeQr(): void {
  qrAborted = true
  qrOpen.value = false
}

watch(qrOpen, (open) => {
  if (typeof document === 'undefined') return
  document.body.classList.toggle('modal-open', open)
})

onBeforeUnmount(() => {
  qrAborted = true
  if (typeof document !== 'undefined') document.body.classList.remove('modal-open')
})

async function openQrLogin(): Promise<void> {
  qrAborted = false
  qrSessionId += 1
  const session = qrSessionId
  qrOpen.value = true
  qrImage.value = ''
  qrStatus.value = '正在生成二维码…'

  const app = String(store.current.cloud115_qr_app ?? 'alipaymini').trim() || 'alipaymini'

  let qid = ''
  let qtoken = ''
  try {
    const data = await store.api.cloud115.startQr(app)
    if (qrAborted || session !== qrSessionId) return
    qid = String(data.qid ?? '')
    qtoken = String(data.qtoken ?? '')
    if (data.png_base64) qrImage.value = 'data:image/png;base64,' + String(data.png_base64)
    else if (data.image) qrImage.value = String(data.image)
    qrStatus.value = '请使用 115 App 扫码（二维码有效期较短，请尽快完成）'
  } catch (err) {
    if (qrAborted || session !== qrSessionId) return
    const msg = err instanceof Error ? err.message : '生成失败'
    qrStatus.value = `生成二维码失败：${msg}`
    toast.error(`扫码登录失败：${msg}`)
    return
  }

  const startedAt = Date.now()
  const maxMs = 2 * 60 * 1000
  while (Date.now() - startedAt < maxMs) {
    if (qrAborted || session !== qrSessionId || !qrOpen.value) return
    await new Promise((r) => setTimeout(r, 1500))
    if (qrAborted || session !== qrSessionId || !qrOpen.value) return
    try {
      const env = await store.api.cloud115.pollQrRaw(qid, qtoken)
      if (qrAborted || session !== qrSessionId || !qrOpen.value) return
      const success = !!env?.success
      const data =
        success
          ? env?.data ?? {}
          : (env?.error?.details?.payload ?? {})
      const st = Number((data as { status?: number | string }).status ?? 0)
      const detail = String((data as { detail?: string }).detail ?? '')
      const cookie = String((data as { cookie?: string }).cookie ?? '')

      if (!success && st === 2) {
        const reason = env?.error?.message ?? detail ?? 'unknown'
        qrStatus.value = `扫码完成，但未拿到 Cookie：${reason}`
        toast.error('扫码完成但未获取到 Cookie')
        return
      }
      if (st === 2 && cookie) {
        store.setField('cloud115_cookie', cookie)
        qrStatus.value = '扫码成功，Cookie 已自动填入（请点击保存）'
        toast.success('扫码成功，Cookie 已填入')
        qrOpen.value = false
        return
      }
      if (st === -1 || st === -2) {
        qrStatus.value = `扫码失败：${detail || '已过期/已取消'}`
        toast.error(`扫码失败：${detail || '已过期/已取消'}`)
        return
      }
      qrStatus.value = detail || '等待扫码…'
    } catch (err) {
      if (qrAborted || session !== qrSessionId || !qrOpen.value) return
      console.warn('cloud115 qr poll', err)
    }
  }
  if (!qrAborted && session === qrSessionId) {
    qrStatus.value = '扫码超时，请关闭后重试'
  }
}

void isPhantom // suppress unused
</script>

<template>
  <article class="svc-panel" data-panel="cloud115">
    <PanelHeader
      :icon="CLOUD_ICON"
      service="cloud115"
      title="115 网盘"
      subtitle="Cookie · 扫码登录 · 去重策略"
      can-test
      test-text="健康检查"
      @test="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">凭证</span>
        </div>
        <FieldSecret
          id="cloud115_cookie"
          label="115 Cookie"
          placeholder="115 登录 Cookie"
          hint="可从浏览器开发者工具复制；或使用下方扫码登录自动填入"
        />
        <div class="svc-grid-2">
          <FieldSegment
            id="cloud115_qr_app"
            label="扫码登录方式"
            :options="QR_APP_OPTIONS"
          />
          <div class="form-group">
            <label class="form-label">扫码操作</label>
            <button
              class="btn btn-secondary"
              type="button"
              style="width: 100%; justify-content: center;"
              data-action="show-qr-login"
              @click="openQrLogin"
            >
              <span v-html="QR_ICON" />
              打开扫码登录
            </button>
          </div>
        </div>
      </section>

      <details class="svc-section" open>
        <summary>去重</summary>
        <div class="svc-grid-2">
          <FieldSegment id="cloud115_dup_mode" label="去重模式" :options="DUP_MODE_OPTIONS" />
          <FieldInput id="cloud115_dup_window" label="去重窗口（分钟）" type="number" :min="1" />
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="cloud115_health_enabled" label="启用健康检查" />
          <FieldCheckbox id="cloud115_poll_on_submit" label="提交后轮询状态" />
        </div>
      </details>

      <details class="svc-section">
        <summary>Rapid 转存（实验）</summary>
        <div class="form-check-group">
          <FieldCheckbox id="cloud115_rapid_enabled" label="启用 Rapid 转存入口" />
          <FieldCheckbox
            id="cloud115_rapid_allow_hybrid_hash"
            label="允许流式计算 SHA1 后秒传"
          />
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
        <div class="svc-grid-2">
          <FieldInput
            id="cloud115_rapid_hybrid_max_bytes"
            label="Hybrid 最大字节数"
            type="number"
            :min="0"
          />
          <FieldInput
            id="cloud115_rapid_upload_fallback_max_bytes"
            label="上传 fallback 最大字节数"
            type="number"
            :min="0"
          />
        </div>
        <div class="form-check-group">
          <FieldCheckbox
            id="cloud115_rapid_upload_fallback_enabled"
            label="允许 rapid miss 后上传 fallback"
          />
        </div>
        <FieldList
          id="cloud115_rapid_dynamic_openlist_providers"
          label="动态 OpenList provider 白名单"
          placeholder="quark_share, uc_share"
          hint="逗号分隔；只允许可信内部配置，不信任外部用户传入 provider_hint"
        />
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

    <Teleport to="body">
      <div class="legacy-page legacy-page-config">
        <div
          class="modal-overlay"
          id="cloud115QrModal"
          :class="{ open: qrOpen }"
          @click.self="closeQr"
        >
          <div class="modal modal-md" role="dialog" aria-modal="true" aria-labelledby="cloud115QrModalTitle">
            <div class="modal-header">
              <h3 id="cloud115QrModalTitle">115 扫码登录</h3>
              <button class="modal-close" type="button" aria-label="关闭" @click="closeQr">
                ×
              </button>
            </div>
            <div class="modal-body">
              <div class="form-hint" style="margin-bottom: 12px;">{{ qrStatus }}</div>
              <div style="display:flex; justify-content:center;">
                <img
                  v-if="qrImage"
                  :src="qrImage"
                  alt="115 QR"
                  style="max-width: 260px; width: 100%; border-radius: 12px; background: #fff;"
                />
              </div>
              <div class="form-hint" style="margin-top: 12px;">
                扫码成功后会自动把 Cookie 填入上方输入框（请记得点击应用变更保存）。
              </div>
            </div>
            <div class="modal-footer">
              <button class="btn btn-secondary" type="button" @click="closeQr">关闭</button>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
  </article>
</template>
