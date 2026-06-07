<script setup lang="ts">
// features/config/components/panels/TelegramPanel.vue —— Telegram Bot
// 旧版蓝本：static/admin_config/src/pages/telegram.js render()

import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldList from '../FieldList.vue'
import FieldCheckbox from '../FieldCheckbox.vue'
import FieldSegment from '../FieldSegment.vue'
import PanelHeader from '../PanelHeader.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()

const TELEGRAM_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 2L11 13"/><polygon points="22 2 15 22 11 13 2 9 22 2" fill="currentColor" fill-opacity="0.18"/></svg>`

const MODE_OPTIONS = [
  { value: 'polling', label: 'Polling（轮询）' },
  { value: 'webhook', label: 'Webhook' },
]

async function onTest(): Promise<void> {
  const formToken = String(store.current.telegram_bot_token ?? '').trim()
  if (!formToken) {
    toast.warn('请先填写 Telegram Bot Token')
    store.setServiceState('telegram', { status: 'warn', message: '未配置 TG_BOT_TOKEN' })
    return
  }
  store.setServiceState('telegram', { status: 'loading' })
  const t0 = performance.now()
  const usable = !isPhantom(formToken) ? formToken : ''
  try {
    const data = (await store.api.tests.telegram({ token: usable })) as {
      username?: string
    }
    const ms = performance.now() - t0
    const uname = data?.username ? `@${data.username}` : '在线'
    store.setServiceState('telegram', { status: 'ok', latency_ms: ms, message: uname })
    toast.success(`Telegram 连接成功 · ${uname}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('telegram', { status: 'err', message: msg })
    toast.error(`Telegram 测试失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel" data-panel="telegram">
    <PanelHeader
      :icon="TELEGRAM_ICON"
      service="telegram"
      title="Telegram Bot"
      subtitle="凭证 · 模式 · 访问控制"
      can-test
      test-text="测试 getMe"
      @test="onTest"
    />
    <div class="svc-panel-body">
      <section class="svc-section">
        <div class="svc-section-head">
          <span class="svc-section-title">凭证</span>
        </div>
        <FieldSecret
          id="telegram_bot_token"
          label="Bot Token"
          placeholder="从 @BotFather 获取"
          hint="格式 123456:ABC-DEF..."
        />
        <FieldInput
          id="telegram_chat_id"
          label="Chat ID"
          placeholder="目标聊天 ID（用户/群组/频道）"
          hint="群组 ID 通常以 - 开头"
        />
      </section>
      <details class="svc-section" open>
        <summary>运行模式</summary>
        <div class="svc-grid-2">
          <FieldSegment id="telegram_bot_mode" label="运行模式" :options="MODE_OPTIONS" />
          <FieldInput
            id="telegram_poll_timeout"
            label="轮询超时（秒）"
            type="number"
            :min="1"
            :max="60"
          />
        </div>
        <div class="form-check-group">
          <FieldCheckbox id="telegram_inbound_enabled" label="启用入站消息处理" />
          <FieldCheckbox id="telegram_outbox_enabled" label="启用出站消息发送" />
        </div>
      </details>
      <details class="svc-section">
        <summary>访问控制</summary>
        <FieldList
          id="telegram_allowed_user_ids"
          label="允许的用户 ID"
          placeholder="12345, 67890"
          hint="逗号分隔；留空时入站交互会被拒绝"
        />
        <FieldList
          id="telegram_allowed_chat_ids"
          label="允许的群组/频道 Chat ID"
          placeholder="-1001234567890, -42"
          hint="逗号分隔；可为负数；留空表示非私聊不额外限制"
        />
        <FieldSecret
          id="telegram_webhook_secret"
          label="Webhook Secret"
          placeholder="Webhook 验证密钥（仅 webhook 模式）"
        />
      </details>
    </div>
  </article>
</template>
