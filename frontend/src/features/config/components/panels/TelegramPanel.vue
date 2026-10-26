<script setup lang="ts">
// features/config/components/panels/TelegramPanel.vue —— Telegram Bot
// 测试只调 getMe：证明 Token 有效，不验证 Chat ID 能否送达，也不验证 Bot 是否在群里。
// 主通知把 TG_CHAT_ID 原样作为 chat_id 发出（notifier/telegram/telegram_notifier.py），只能是一个目标；
// HDHive 签到汇总按整数列表解析同一个字段（admin/routes_hdhive.py）。
// webhook 模式且入站开启时，保存走严格校验：TG_BOT_WEBHOOK_URL 和 TG_BOT_WEBHOOK_SECRET 缺一个就回滚。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTags from '../FieldTags.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import PanelHeader from '../PanelHeader.vue'
import ProbeCard, { type ProbeFact } from '../ProbeCard.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)

const TELEGRAM_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 2L11 13"/><polygon points="22 2 15 22 11 13 2 9 22 2" fill="currentColor" fill-opacity="0.18"/></svg>`

const MODE_OPTIONS = [
  { value: 'polling', label: 'Polling', hint: '长轮询' },
  { value: 'webhook', label: 'Webhook', hint: '需要公网地址' },
]

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

const mode = computed(() =>
  String(current.value.telegram_bot_mode ?? '').trim() === 'webhook' ? 'webhook' : 'polling',
)
const inbound = computed(() => truthy(current.value.telegram_inbound_enabled))
const userCount = computed(() => {
  const v = current.value.telegram_allowed_user_ids
  return Array.isArray(v) ? v.length : 0
})

const chatKind = computed<{ text: string; tone: 'ok' | 'warn' | 'idle' } | null>(() => {
  const raw = String(current.value.telegram_chat_id ?? '').trim()
  if (!raw) return null
  if (raw.includes(',')) {
    return { text: '填了多个值：主通知只能发到一个目标，多个值会发送失败', tone: 'warn' }
  }
  if (/^-100\d+$/.test(raw)) return { text: '频道或超级群', tone: 'ok' }
  if (/^-\d+$/.test(raw)) return { text: '普通群组', tone: 'ok' }
  if (/^\d+$/.test(raw)) return { text: '私聊（用户 ID）', tone: 'ok' }
  if (/^@\w+$/.test(raw)) {
    return { text: '公开频道用户名：主通知可用，HDHive 签到汇总需要数字 ID', tone: 'warn' }
  }
  return { text: '无法识别的格式', tone: 'warn' }
})

const facts = computed<ProbeFact[]>(() => {
  const f = services.value.telegram?.facts
  if (!f) return []
  const out: ProbeFact[] = []
  if (f.username) out.push({ label: 'Bot', value: `@${f.username}` })
  if (f.first_name) out.push({ label: '显示名', value: String(f.first_name) })
  if (f.id != null && f.id !== '') out.push({ label: 'ID', value: String(f.id), mono: true })
  const caps = [
    f.can_join_groups ? '可加入群组' : '',
    f.supports_inline_queries ? '支持内联查询' : '',
  ]
    .filter(Boolean)
    .join(' · ')
  out.push({ label: '能力', value: caps || '无' })
  return out
})

const interactionMeta = computed(() =>
  inbound.value ? `入站开 · ${mode.value === 'webhook' ? 'Webhook' : 'Polling'}` : '入站关',
)
const accessMeta = computed(() =>
  userCount.value ? `${userCount.value} 个用户` : inbound.value ? '白名单为空' : '未设置',
)

async function onTest(): Promise<void> {
  const formToken = String(current.value.telegram_bot_token ?? '').trim()
  if (!formToken) {
    toast.warn('请先填写 Telegram Bot Token')
    store.setServiceState('telegram', { status: 'warn', message: '未配置 TG_BOT_TOKEN' })
    return
  }
  store.setServiceState('telegram', { status: 'loading' })
  const t0 = performance.now()
  const usable = !isPhantom(formToken) ? formToken : ''
  try {
    const data = await store.api.tests.telegram({ token: usable })
    const ms = performance.now() - t0
    const uname = data?.username ? `@${data.username}` : '在线'
    store.setServiceState('telegram', {
      status: 'ok',
      latency_ms: ms,
      message: uname,
      facts: {
        username: data?.username ?? '',
        first_name: data?.first_name ?? '',
        id: data?.id != null ? String(data.id) : '',
        can_join_groups: !!data?.can_join_groups,
        supports_inline_queries: !!data?.supports_inline_queries,
      },
    })
    toast.success(`Telegram 连接成功 · ${uname}`)
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('telegram', { status: 'err', message: msg })
    toast.error(`Telegram 测试失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="telegram">
    <PanelHeader
      :icon="TELEGRAM_ICON"
      service="telegram"
      title="Telegram Bot"
      subtitle="通知送达 · Bot 交互 · 访问控制"
      :show-status-pill="false"
    />
    <div class="svc-panel-body">
      <div class="cfg-overview">
        <ProbeCard
          service="telegram"
          background="telegram"
          ok-text="Token 有效"
          :facts="facts"
          action-text="验证 Token"
          :action-busy="services.telegram?.status === 'loading'"
          @action="onTest"
        >
          <template #note>
            验证调用 Telegram 的 <code>getMe</code>，只证明 Token 有效；不验证 Chat ID
            能否送达，也不验证 Bot 是否在群里。
          </template>
        </ProbeCard>
      </div>

      <CfgSection title="通知送达" :collapsible="false">
        <div class="cfg-grid">
          <FieldSecret id="telegram_bot_token" label="Bot Token" placeholder="从 @BotFather 获取" />
          <div class="cfg-stack">
            <FieldInput
              id="telegram_chat_id"
              label="Chat ID"
              placeholder="例如 -1001234567890"
              hint="主通知只发到这一个目标；HDHive 签到汇总也发到这里。"
            />
            <span v-if="chatKind" class="tg-chat-kind" :data-tone="chatKind.tone">
              {{ chatKind.text }}
            </span>
          </div>
        </div>
      </CfgSection>

      <CfgSection title="Bot 交互" :meta="interactionMeta" open>
        <FieldSwitch
          id="telegram_inbound_enabled"
          label="处理入站消息"
          desc="关闭后不再处理私聊命令，通知上的按钮也会失效；不影响通知发送。"
        />
        <FieldChoice
          id="telegram_bot_mode"
          label="运行模式"
          :options="MODE_OPTIONS"
          fallback="polling"
        />
        <FieldInput
          v-if="mode === 'polling'"
          id="telegram_poll_timeout"
          label="长轮询等待"
          type="number"
          suffix="秒"
          :min="5"
          :max="60"
          integer
          strict
          hint="每次向 Telegram 拉取更新时最多等待的时间。"
        />
        <template v-else>
          <CfgNote tone="warn">
            Webhook 模式需要先在 <code>.env</code> 配置 <code>TG_BOT_WEBHOOK_URL</code> 或
            <code>TG_BOT_WEBHOOK_BASE_URL</code
            >，这一页不能设置。入站开启时，地址和下面的回调路径密钥缺一个，保存都会校验失败并回滚。
          </CfgNote>
          <FieldSecret
            id="telegram_webhook_secret"
            label="回调路径密钥"
            placeholder="Webhook 回调地址的最后一段"
            hint="它是 /tg/webhook/<密钥> 的最后一段路径，必须和回调地址里的一致；会出现在反向代理的访问日志里。"
          />
        </template>
      </CfgSection>

      <CfgSection title="访问控制" :meta="accessMeta" open>
        <FieldTags
          id="telegram_allowed_user_ids"
          label="用户白名单"
          kind="int"
          placeholder="Telegram 用户 ID，回车添加"
          invalid-hint="不是整数的项保存时会被丢弃"
          hint="只有名单里的用户能和 Bot 交互。"
        />
        <CfgNote v-if="inbound && !userCount" tone="warn">
          入站已开启，但用户白名单为空：所有入站交互都会被拒绝。
        </CfgNote>
        <FieldTags
          id="telegram_allowed_chat_ids"
          label="群组 / 频道回调白名单"
          kind="int"
          placeholder="例如 -1001234567890，回车添加"
          invalid-hint="不是整数的项会被丢弃；全部无效时整次保存被拒绝"
          hint="只限制群组和频道里通知按钮的点击；群里的文字命令始终不处理。留空表示不额外限制。"
        />
      </CfgSection>

      <CfgSection title="高级">
        <FieldSwitch
          id="telegram_outbox_enabled"
          label="回复按会话串行发送"
          desc="Bot 回复按会话排队，保证顺序并提供背压；关闭后照常发送，只是不保证顺序。主通知不经过这个队列。"
        />
      </CfgSection>
    </div>
  </article>
</template>

<style scoped>
.tg-chat-kind {
  align-self: flex-start;
  font-size: var(--fs-xs);
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid var(--border);
  color: var(--muted);
}
.tg-chat-kind[data-tone='ok'] {
  color: var(--state-success);
  border-color: color-mix(in srgb, var(--state-success) 35%, transparent);
}
.tg-chat-kind[data-tone='warn'] {
  color: var(--state-warning);
  border-color: color-mix(in srgb, var(--state-warning) 40%, transparent);
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
}
</style>
