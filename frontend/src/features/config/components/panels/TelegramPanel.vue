<script setup lang="ts">
// features/config/components/panels/TelegramPanel.vue —— Telegram Bot
// 主体是「Bot 名片 + 通知会发到哪」：左边是这个 Bot 是谁（getMe 的结果），右边是一个聊天窗口的样子，
// 标题就是 Chat ID 识别出的目标类型。下面一张卡管 Bot 怎么收消息、谁能用。
// 测试只调 getMe：证明 Token 有效，不验证 Chat ID 能否送达，也不验证 Bot 是否在群里。
// 主通知把 TG_CHAT_ID 原样作为 chat_id 发出（notifier/telegram/telegram_notifier.py），只能是一个目标；
// HDHive 签到汇总按整数列表解析同一个字段（admin/routes_hdhive.py）。
// webhook 模式且入站开启时，保存走严格校验：TG_BOT_WEBHOOK_URL 和 TG_BOT_WEBHOOK_SECRET 缺一个就回滚。
// 「现在的效果」按 tg_bot/app/auth.py 和 dispatch_message.py 推出：入站开、用户在白名单里才放行；
// 私聊命令只认私聊，群和频道里的按钮在配置了群白名单时还要求群在名单里。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTags from '../FieldTags.vue'
import FieldTune from '../FieldTune.vue'
import CfgNote from '../CfgNote.vue'
import CfgHero from '../CfgHero.vue'
import BrandLogo from '@/components/BrandLogo.vue'
import { useConfigStore } from '../../store'
import { useBackgroundCheck, useProbe } from '../../probe'
import { isPhantom } from '../../utils'
import { ICON } from '../../icons'

const store = useConfigStore()
const toast = useToast()
const { current, services } = storeToRefs(store)
const probe = useProbe('telegram')
const background = useBackgroundCheck('telegram')

const TELEGRAM_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 2L11 13"/><polygon points="22 2 15 22 11 13 2 9 22 2" fill="currentColor" fill-opacity="0.18"/></svg>`

const MODE_OPTIONS = [
  {
    value: 'polling',
    label: 'Polling',
    hint: '长轮询',
    desc: '本服务主动向 Telegram 拉取更新，不需要公网地址。',
  },
  {
    value: 'webhook',
    label: 'Webhook',
    hint: '需要公网地址',
    desc: 'Telegram 把更新推到本服务，需要公网可访问的 HTTPS 地址。',
  },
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
const chatCount = computed(() => {
  const v = current.value.telegram_allowed_chat_ids
  return Array.isArray(v) ? v.length : 0
})

// 同一个 Bot Token 发的消息：前两项发到 Chat ID，Cookie 告警私聊白名单用户。
const DUTIES = [
  { key: 'notify', icon: ICON.send, text: '入库通知', to: '发到 Chat ID' },
  { key: 'hdhive', icon: ICON.calendar, text: 'HDHive 签到汇总', to: '发到 Chat ID' },
  { key: 'cookie', icon: ICON.alert, text: '115 Cookie 告警', to: '私聊白名单用户' },
  { key: 'reply', icon: ICON.message, text: '命令和按钮回复', to: '回到对话里' },
]

const access = computed(() => {
  if (!inbound.value) {
    const off = { text: '入站已关闭', tone: 'idle' }
    return [
      { key: 'dm', label: '私聊命令和按钮', ...off },
      { key: 'group', label: '群 / 频道里的按钮', ...off },
    ]
  }
  if (!userCount.value) {
    const deny = { text: '全部拒绝', tone: 'warn' }
    return [
      { key: 'dm', label: '私聊命令和按钮', ...deny },
      { key: 'group', label: '群 / 频道里的按钮', ...deny },
    ]
  }
  const users = `名单里的 ${userCount.value} 人`
  return [
    { key: 'dm', label: '私聊命令和按钮', text: users, tone: 'ok' },
    {
      key: 'group',
      label: '群 / 频道里的按钮',
      text: chatCount.value ? `${users}，限 ${chatCount.value} 个群` : `${users}，任何群`,
      tone: 'ok',
    },
  ]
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

const POLL_SCALE = [
  { value: 5, label: '5' },
  { value: 15, label: '15' },
  { value: 25, label: '25' },
  { value: 40, label: '40' },
  { value: 60, label: '60' },
]

const chatId = computed(() => String(current.value.telegram_chat_id ?? '').trim())

// 聊天窗口标题：Chat ID 像什么类型的目标。
const chatTitle = computed(() => {
  const raw = chatId.value
  if (!raw) return '还没填 Chat ID'
  if (raw.includes(',')) return '多个目标（会发送失败）'
  if (/^-100\d+$/.test(raw)) return '频道 / 超级群'
  if (/^-\d+$/.test(raw)) return '普通群组'
  if (/^\d+$/.test(raw)) return '私聊'
  if (/^@\w+$/.test(raw)) return raw
  return '无法识别的目标'
})

const bot = computed(() => {
  const p = probe.value
  const f = services.value.telegram?.facts
  const hasToken = !!String(current.value.telegram_bot_token ?? '').trim()
  if (p.status === 'ok') {
    return {
      tone: 'ok',
      name: String(f?.first_name || '已验证'),
      handle: f?.username ? `@${f.username}` : '',
      caps: [
        f?.can_join_groups && '可加入群组',
        f?.supports_inline_queries && '支持内联查询',
      ].filter(Boolean) as string[],
      id: f?.id != null && f.id !== '' ? String(f.id) : '',
    }
  }
  if (p.status === 'err') return { tone: 'err', name: 'Token 无效', handle: '', caps: [], id: '' }
  if (p.status === 'loading')
    return { tone: 'loading', name: '验证中…', handle: '', caps: [], id: '' }
  return {
    tone: 'idle',
    name: hasToken ? '还没验证' : '还没有 Bot',
    handle: '',
    caps: [],
    id: '',
  }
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
  const before = { ...store.services.telegram }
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
    if (store.restoreIfTestCancelled('telegram', before, err)) return
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('telegram', { status: 'err', message: msg })
    toast.error(`Telegram 测试失败：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="telegram">
    <CfgHero
      :icon="TELEGRAM_ICON"
      title="Telegram Bot"
      subtitle="通知送达 · Bot 交互 · 访问控制"
      service="telegram"
      ok-text="Token 有效"
    />
    <div class="svc-panel-body">
      <section class="svc-section tg-top">
        <div
          class="cfg-card tg-bot"
          :data-tone="bot.tone"
          :data-token="!!String(current.telegram_bot_token ?? '').trim()"
        >
          <div class="tg-bot-id">
            <span class="tg-avatar"><BrandLogo name="telegram" variant="mark" :size="52" /></span>
            <div class="tg-bot-name">
              <strong>{{ bot.name }}</strong>
              <span v-if="bot.handle" class="tg-handle">{{ bot.handle }}</span>
              <span v-else class="tg-handle muted">{{
                bot.tone === 'err' ? probe.message || '验证失败' : '填好 Token 后点下面的验证'
              }}</span>
            </div>
          </div>
          <div v-if="bot.caps.length || bot.id" class="tg-caps">
            <span v-if="bot.id" class="tg-cap mono">ID {{ bot.id }}</span>
            <span v-for="c in bot.caps" :key="c" class="tg-cap">{{ c }}</span>
          </div>
          <FieldSecret id="telegram_bot_token" label="Bot Token" placeholder="从 @BotFather 获取" />
          <div class="tg-duties">
            <span class="cfg-eyebrow">这个 BOT 负责</span>
            <ul>
              <li v-for="d in DUTIES" :key="d.key">
                <span class="tg-duty-icon" aria-hidden="true" v-html="d.icon" />
                <b>{{ d.text }}</b>
                <small>{{ d.to }}</small>
              </li>
            </ul>
          </div>
          <div class="tg-bot-foot">
            <span class="tg-bg" :data-tone="background.tone"><i />{{ background.text }}</span>
            <button
              type="button"
              class="cfg-hero-btn"
              title="调用 Telegram 的 getMe：只证明 Token 有效，不验证 Chat ID 能否送达，也不验证 Bot 是否在群里"
              :disabled="services.telegram?.status === 'loading'"
              @click="onTest"
            >
              {{ services.telegram?.status === 'loading' ? '验证中…' : '验证 Token' }}
            </button>
          </div>
        </div>

        <div class="cfg-card tg-chat">
          <div class="tg-window" :data-empty="!chatId" aria-hidden="true">
            <div class="tg-window-bar">
              <span class="tg-window-avatar" />
              <div>
                <b>{{ chatTitle }}</b>
                <small>{{ chatId || '主通知和 HDHive 签到汇总会发到这里' }}</small>
              </div>
            </div>
            <div class="tg-window-body">
              <span class="tg-day">今天</span>
              <div class="tg-msg">
                <span class="tg-msg-poster" />
                <span class="tg-msg-lines"><i /><i /><i /></span>
                <span class="tg-msg-meta">
                  12:30
                  <svg viewBox="0 0 18 10" aria-hidden="true">
                    <polyline points="1 5.5 4 8.5 10.5 1.5" />
                    <polyline points="7 7.5 8 8.5 14.5 1.5" />
                  </svg>
                </span>
              </div>
            </div>
          </div>
          <FieldInput
            id="telegram_chat_id"
            label="Chat ID"
            placeholder="例如 -1001234567890"
            hint="主通知只发到这一个目标；频道和超级群以 -100 开头。"
          >
            <template #below>
              <span v-if="chatKind" class="tg-chat-kind" :data-tone="chatKind.tone">
                {{ chatKind.text }}
              </span>
            </template>
          </FieldInput>
        </div>
      </section>

      <section class="svc-section tg-inter">
        <div class="cfg-card tg-inter-card">
          <div class="tg-inter-col">
            <header>
              <h3>Bot 怎么收消息</h3>
              <span>{{ interactionMeta }}</span>
            </header>
            <FieldSwitch
              id="telegram_inbound_enabled"
              class="tg-row first"
              plain
              label="处理入站消息"
              desc="关闭后不再处理私聊命令，通知上的按钮也会失效；不影响通知发送。"
            />
            <FieldChoice
              id="telegram_bot_mode"
              label="运行模式"
              :options="MODE_OPTIONS"
              fallback="polling"
            />
            <FieldTune
              v-if="mode === 'polling'"
              id="telegram_poll_timeout"
              label="长轮询等待"
              :min="5"
              :max="60"
              :step="1"
              integer
              strict
              range
              :scale="POLL_SCALE"
              :format="(n) => `${n} 秒`"
              hint="每次向 Telegram 拉取更新时最多挂起多久；越长请求越少。"
            />
            <template v-else>
              <CfgNote tone="warn">
                Webhook 模式要先在 <code>.env</code> 配置 <code>TG_BOT_WEBHOOK_URL</code> 或
                <code>TG_BOT_WEBHOOK_BASE_URL</code
                >（这一页不能设置）。入站开启时，地址和回调路径密钥缺一个，保存都会失败并回滚。
              </CfgNote>
              <FieldSecret
                id="telegram_webhook_secret"
                label="回调路径密钥"
                placeholder="回调地址的最后一段"
                hint="即 /tg/webhook/<密钥> 的最后一段，必须和回调地址里的一致；会出现在反向代理的访问日志里。"
              />
            </template>
            <FieldSwitch
              id="telegram_outbox_enabled"
              class="tg-row last"
              plain
              label="回复按会话串行发送"
              desc="Bot 回复按会话排队，保证顺序；主通知不经过这个队列。"
            />
          </div>
          <div class="tg-inter-col">
            <header>
              <h3>谁能用</h3>
              <span>{{ accessMeta }}</span>
            </header>
            <FieldTags
              id="telegram_allowed_user_ids"
              label="用户白名单"
              kind="int"
              unit="人"
              empty-readout="空"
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
              unit="个"
              empty-readout="不限"
              placeholder="-1001234567890，回车添加"
              rejects="all"
              invalid-hint="不是整数的项会被丢弃；全部无效时整次保存被拒绝"
              hint="只限制群组和频道里通知按钮的点击；群里的文字命令始终不处理。"
            />
            <div class="tg-access">
              <span class="cfg-eyebrow">现在的效果</span>
              <dl>
                <div v-for="a in access" :key="a.key" :data-tone="a.tone">
                  <dt>{{ a.label }}</dt>
                  <dd><i />{{ a.text }}</dd>
                </div>
              </dl>
            </div>
          </div>
        </div>
      </section>
    </div>
  </article>
</template>

<style scoped>
.tg-top {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  padding-top: 20px;
}
/* Bot 名片：蓝色顶光 + 头像 + 名字 + 能力标签 */
.tg-bot {
  --brand: #26a5e4;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 22px 22px 0;
  background:
    radial-gradient(
      420px 180px at 50% -40px,
      color-mix(in srgb, #26a5e4 22%, transparent),
      transparent 72%
    ),
    var(--surface-2);
}
.tg-bot-id {
  display: flex;
  align-items: center;
  gap: 16px;
}
.tg-avatar {
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  background: var(--surface-1);
  box-shadow:
    0 0 0 3px color-mix(in srgb, #26a5e4 30%, transparent),
    0 12px 28px -14px #26a5e4;
}

/* 没有 Token：头像是一个灰色占位；有 Token 但没验证：半饱和 */
.tg-bot[data-token='false'] .tg-avatar {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--text) 8%, transparent);
}
.tg-bot[data-token='false'] .tg-avatar :deep(.brand-mark) {
  filter: grayscale(1);
  opacity: 0.35;
}
.tg-bot[data-token='true'][data-tone='idle'] .tg-avatar :deep(.brand-mark) {
  filter: saturate(0.45);
  opacity: 0.8;
}
.tg-bot-name {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.tg-bot-name strong {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--text-strong);
}
.tg-bot[data-tone='err'] .tg-bot-name strong {
  color: var(--state-error);
}
.tg-bot[data-tone='idle'] .tg-bot-name strong {
  color: var(--muted);
}
.tg-handle {
  font-size: var(--fs-base);
  color: #4cb8ec;
  overflow-wrap: anywhere;
}
.tg-handle.muted {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.tg-bot[data-tone='err'] .tg-handle.muted {
  color: var(--state-error);
}
.tg-caps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: -4px;
}
.tg-cap {
  height: 24px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 24px;
  color: #4cb8ec;
  background: color-mix(in srgb, #26a5e4 13%, transparent);
}
.tg-cap.mono {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
}
/* 这个 Bot 负责的几件事：两列小格 */
.tg-duties {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.tg-duties ul {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 8px;
  list-style: none;
}
.tg-duties li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  grid-template-areas: 'icon text' 'icon to';
  align-items: center;
  column-gap: 10px;
  padding: 9px 11px;
  border-radius: 11px;
  background: color-mix(in srgb, var(--text) 3.5%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 5%, transparent);
}
.tg-duty-icon {
  grid-area: icon;
  display: inline-grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  color: #4cb8ec;
  background: color-mix(in srgb, #26a5e4 13%, transparent);
}
.tg-duty-icon :deep(svg) {
  width: 14px;
  height: 14px;
}
.tg-duties b {
  grid-area: text;
  min-width: 0;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tg-duties small {
  grid-area: to;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
/* 底栏：贴着卡片下沿的一条，后台检查 + 验证按钮 */
.tg-bot-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: auto -22px 0;
  padding: 12px 22px;
  border-top: 1px solid var(--border);
  border-radius: 0 0 15px 15px;
  background: color-mix(in srgb, var(--text) 2.5%, transparent);
}
.tg-bg {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.tg-bg i {
  flex: 0 0 auto;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle);
}
.tg-bg[data-tone='ok'] i {
  background: var(--state-success);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-success) 70%, transparent);
}
.tg-bg[data-tone='warn'] i {
  background: var(--state-warning);
}
.tg-bg[data-tone='err'] i {
  background: var(--state-error);
}

/* 通知会发到哪：一个聊天窗口的样子 */
.tg-chat {
  --brand: #26a5e4;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 18px;
}
/* 窗口跟着卡片拉高；消息贴在底部，像真的聊天窗口 */
.tg-window {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface-1);
}
.tg-window-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border);
  background: color-mix(in srgb, #26a5e4 8%, transparent);
}
.tg-window-avatar {
  flex: 0 0 auto;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: linear-gradient(135deg, #5bc0f0, #2a8bd4);
}
.tg-window[data-empty='true'] .tg-window-avatar {
  background: color-mix(in srgb, var(--text) 12%, transparent);
}
.tg-window-bar div {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.tg-window-bar b {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text-strong);
}
.tg-window-bar small {
  font-size: var(--fs-xs);
  color: var(--text-faint);
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tg-window-body {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  gap: 12px;
  padding: 16px 14px 18px;
  background-image: radial-gradient(
    color-mix(in srgb, var(--text) 7%, transparent) 1px,
    transparent 1px
  );
  background-size: 14px 14px;
}
.tg-day {
  align-self: center;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 10.5px;
  color: var(--muted);
  background: color-mix(in srgb, var(--surface-3) 85%, transparent);
}
.tg-msg {
  position: relative;
  display: grid;
  grid-template-columns: 54px minmax(0, 1fr);
  gap: 10px;
  width: min(300px, 92%);
  padding: 10px 12px 18px 10px;
  border-radius: 14px 14px 14px 4px;
  background: var(--surface-3);
  box-shadow: 0 6px 18px -12px rgba(0, 0, 0, 0.6);
}
.tg-msg-poster {
  height: 72px;
  border-radius: 8px;
  background: linear-gradient(160deg, color-mix(in srgb, var(--accent) 55%, #222), #1d2433);
}
.tg-msg-lines {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding-top: 4px;
}
.tg-msg-lines i {
  height: 8px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--text) 16%, transparent);
}
.tg-msg-lines i:first-child {
  width: 70%;
  background: color-mix(in srgb, var(--text) 30%, transparent);
}
.tg-msg-lines i:nth-child(2) {
  width: 92%;
}
.tg-msg-lines i:nth-child(3) {
  width: 55%;
}
.tg-msg-meta {
  position: absolute;
  right: 10px;
  bottom: 5px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 10px;
  color: #4cb8ec;
  font-variant-numeric: tabular-nums;
}
.tg-msg-meta svg {
  width: 14px;
  height: 8px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.tg-chat-kind {
  align-self: flex-start;
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 1.5;
  padding: 1px 8px;
  border-radius: 999px;
  color: var(--muted);
  background: color-mix(in srgb, var(--text) 8%, transparent);
}
.tg-chat-kind[data-tone='ok'] {
  color: var(--state-success);
  background: color-mix(in srgb, var(--state-success) 12%, transparent);
}
.tg-chat-kind[data-tone='warn'] {
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 12%, transparent);
}

/* 交互：左边怎么收，右边谁能用 */
.tg-inter-card {
  --brand: #26a5e4;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
}
.tg-inter-col {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  padding: 20px 22px 22px;
}
.tg-inter-col + .tg-inter-col {
  border-left: 1px solid var(--border);
}
.tg-inter-col header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 2px;
}
.tg-inter-col h3 {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
/* 现在的效果：按入站开关和两个白名单推出来的结果 */
.tg-access {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.tg-access dl {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tg-access div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: var(--fs-sm);
}
.tg-access dt {
  color: var(--muted);
}
.tg-access dd {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-weight: 600;
  color: var(--text);
  text-align: right;
}
.tg-access dd i {
  flex: 0 0 auto;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--state-idle);
}
.tg-access [data-tone='ok'] dd i {
  background: var(--state-success);
}
.tg-access [data-tone='warn'] dd {
  color: var(--state-warning);
}
.tg-access [data-tone='warn'] dd i {
  background: var(--state-warning);
}
.tg-access [data-tone='idle'] dd {
  color: var(--text-faint);
}
/* 列里的两个开关：不套卡片，用细线和上下内容隔开 */
.tg-inter-col :deep(.cfg-switch.tg-row) {
  padding: 12px 0;
}
.tg-inter-col :deep(.cfg-switch.tg-row.first) {
  padding-top: 0;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border);
}
.tg-inter-col :deep(.cfg-switch.tg-row.last) {
  margin-top: 2px;
  padding-top: 14px;
  padding-bottom: 0;
  border-top: 1px solid var(--border);
}
.tg-inter-col header span {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}

@media (max-width: 480px) {
  .tg-access div {
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
  }
  .tg-access dd {
    text-align: left;
  }
}
@media (max-width: 960px) {
  .tg-top,
  .tg-inter-card {
    grid-template-columns: minmax(0, 1fr);
  }
  .tg-inter-col + .tg-inter-col {
    border-left: 0;
    border-top: 1px solid var(--border);
  }
}
</style>
