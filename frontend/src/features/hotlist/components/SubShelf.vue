<script setup lang="ts">
// features/hotlist/components/SubShelf.vue —— 我的订阅：一个订阅 = 一条货架
// 头部：类型图标 · 榜单名 + 抓取状态（暂停时再加「已暂停」）· 会话 / 更新时间 / 已忽略；
// 右侧「补抓第 N–M 名」+ 编辑 + 更多（查看全部 / 暂停或恢复 / 删除）。
// 下方：规则 chip、暂停提示条（带「恢复」）、抓取失败提示条、海报排。紧凑视图只留头部、规则和提示条。
// 这个定制版没有热榜推送：暂停只停自动建订阅，榜单照常抓取；地区规则由 subscriptionTags 标「不生效」。
import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import type { Snapshot, Subscription } from '../api'
import { relativeTime } from '../utils'
import { FETCH_STATE, backfillLabel, backfillRange, chatLabel, fetchError, fetchState, hotlistTimestamp, isPaused, listKind, pendingReason, posterKind, subscriptionTags } from '../hotlistView'
import RuleTags from './RuleTags.vue'
import PosterRail from './PosterRail.vue'
import MoreMenu, { type MoreMenuItem } from './MoreMenu.vue'

const props = withDefaults(
  defineProps<{
    sub: Subscription
    title: string
    snapshot?: Snapshot | null
    ignoreCount?: number
    prefChatId?: number
    compact?: boolean
    /** 这一条正在补抓 */
    busy?: boolean
    /** 全局 HOTLIST_AUTO_CREATE_SUBS：关闭时补抓不会建订阅（后端返回 409），按钮直接置灰 */
    autoCreate?: boolean
    /** 「约每小时」：抓取失败 / 未抓取时说明下一次什么时候；空串表示榜单检查已关闭（HOTLIST_ENABLED） */
    pollText?: string
    /** 这一条正在暂停 / 恢复 */
    toggling?: boolean
  }>(),
  { snapshot: null, ignoreCount: 0, prefChatId: 0, compact: false, busy: false, autoCreate: true, pollText: '约每小时', toggling: false },
)
const emit = defineEmits<{ backfill: []; edit: []; view: []; delete: []; pause: []; resume: [] }>()

const paused = computed(() => isPaused(props.sub))
const kind = computed(() => listKind(props.sub.list_key))
const state = computed(() => fetchState(props.snapshot))
const stateInfo = computed(() => FETCH_STATE[state.value])
const err = computed(() => fetchError(props.snapshot))
const chat = computed(() => chatLabel(props.sub.chat_id, props.prefChatId))
const items = computed(() => props.snapshot?.last_items ?? [])
const tags = computed(() => subscriptionTags(props.sub))
const updated = computed(() => (props.snapshot?.last_success_ts ? `更新于 ${relativeTime(props.snapshot.last_success_ts)}` : '尚未抓取'))
const status = computed(() => props.sub.status)
const pending = computed(() => Number(status.value?.pending_count ?? status.value?.metadata_pending) || 0)
const hasStats = computed(() => ['fetched', 'already_subscribed', 'rule_rejected', 'metadata_pending', 'created_ok', 'created_fail'].some(key => Object.prototype.hasOwnProperty.call(status.value ?? {}, key)))

const backfillTitle = computed(() => {
  if (!props.autoCreate) return '全局已关闭自动建订阅（HOTLIST_AUTO_CREATE_SUBS），补抓不会建订阅'
  const { from, to } = backfillRange(props.sub)
  return `处理榜单第 ${from}–${to} 名：给符合规则的条目建订阅，并往该会话发一条 Telegram 汇总`
})

const menu = computed<MoreMenuItem[]>(() => [
  { key: 'view', label: '查看全部条目', icon: 'eye' },
  paused.value ? { key: 'resume', label: '恢复订阅', icon: 'play' } : { key: 'pause', label: '暂停订阅', icon: 'pause' },
  { key: 'delete', label: '删除订阅', icon: 'trash', danger: true, ariaLabel: '删除订阅' },
])
function onMenu(key: string): void {
  if (key === 'view') emit('view')
  else if (key === 'pause') emit('pause')
  else if (key === 'resume') emit('resume')
  else if (key === 'delete') emit('delete')
}
</script>

<template>
  <article
    class="sub-card hl-shelf m-card"
    :class="[`is-${state}`, { 'is-compact': compact }]"
    :data-key="sub.list_key"
    :data-chat="String(sub.chat_id)"
    :data-state="state"
    :data-paused="String(paused)"
  >
    <header class="hl-shelf-head">
      <span class="hl-kind" :title="kind.label" aria-hidden="true"><Icon :name="kind.icon" :size="18" /></span>
      <div class="hl-shelf-title">
        <h3>
          <span class="hl-shelf-name" :title="title">{{ title }}</span>
          <span v-if="paused" class="m-status tone-warn hl-paused-status" title="暂停中：榜单照常抓取，不自动建订阅">已暂停</span>
          <span class="m-status" :class="stateInfo.tone">{{ stateInfo.text }}</span>
        </h3>
        <p class="sub-card-meta">
          <span :title="chat.title">{{ chat.text }}</span>
          <i aria-hidden="true">·</i>
          <span>{{ updated }}</span>
          <template v-if="compact && items.length">
            <i aria-hidden="true">·</i>
            <span>最近一次抓到 {{ items.length }} 条</span>
          </template>
          <template v-if="ignoreCount">
            <i aria-hidden="true">·</i>
            <span class="hl-ignored" title="被标记忽略的条目不会再自动建订阅"><Icon name="eye-off" :size="12" />已忽略 {{ ignoreCount }}</span>
          </template>
        </p>
      </div>
      <div class="hl-shelf-actions">
        <button type="button" class="m-btn m-btn-glass m-btn-sm hl-backfill" :disabled="busy || !autoCreate" :aria-busy="busy || undefined" :title="backfillTitle" @click="emit('backfill')">
          <Icon name="refresh" :size="14" :class="{ 'is-spinning': busy }" />
          <span>{{ busy ? '补抓中…' : backfillLabel(sub) }}</span>
        </button>
        <button type="button" class="m-btn m-btn-ghost hl-icon-btn" aria-label="编辑规则" title="编辑规则" @click="emit('edit')">
          <Icon name="edit" :size="15" />
        </button>
        <MoreMenu :items="menu" :label="`更多操作：${title}`" @select="onMenu" />
      </div>
    </header>

    <div class="hl-shelf-body">
      <RuleTags class="hl-shelf-rules" :tags="tags" />

      <div v-if="status" class="hl-subscription-status" role="status">
        <p v-if="hasStats">最近处理：抓到 {{ status.fetched ?? 0 }} 个，之前已订阅 {{ status.already_subscribed ?? 0 }} 个，不符合规则 {{ status.rule_rejected ?? 0 }} 个，待补资料 {{ status.metadata_pending ?? 0 }} 个，订阅成功 {{ status.created_ok ?? 0 }} 个，失败 {{ status.created_fail ?? 0 }} 个。</p>
        <p>榜单抓取于 {{ hotlistTimestamp(snapshot?.last_success_ts) }} · {{ status.last_subscription_success ? `订阅成功于 ${hotlistTimestamp(status.last_subscription_success)}` : '暂无订阅成功记录' }}</p>
        <p v-if="pending">
          还有 {{ pending }} 个条目待处理：{{ pendingReason(status.reason) }}。
          <template v-if="status.next_retry_ts">最早在 {{ hotlistTimestamp(status.next_retry_ts) }} 后具备重试条件；</template>
          {{ !autoCreate ? '自动建订阅已关闭，开启后才能重试。' : !pollText ? '榜单检查已关闭，开启后才会重试。' : paused ? '订阅已暂停，恢复后由后续轮询重试，也可手动补抓。' : status.next_retry_ts ? '由后续轮询尝试，实际时间可能更晚。' : '需要人工核对后再处理。' }}
        </p>
      </div>

      <div v-if="paused" class="hl-shelf-paused" role="status">
        <Icon name="pause" :size="15" />
        <p>
          <b>已暂停</b> · 榜单照常抓取，暂停期间上榜的不会自动建订阅；恢复后从当时的榜单接着追。手动补抓不受影响。
        </p>
        <button type="button" class="m-btn m-btn-glass m-btn-sm" :disabled="toggling" :aria-busy="toggling || undefined" @click="emit('resume')">
          <Icon name="play" :size="13" />{{ toggling ? '恢复中…' : '恢复' }}
        </button>
      </div>

      <div v-if="err && snapshot" class="hl-shelf-alert" role="status">
        <Icon name="alert" :size="16" />
        <div class="hl-shelf-alert-text">
          <p><b>最近一次抓取失败</b> · {{ relativeTime(snapshot.last_error_ts) }} · {{ err.reason }}<span v-if="err.detail" class="hl-err-detail" :title="err.full">：{{ err.detail }}</span></p>
          <small>{{ items.length ? `下方是上次成功抓取（${relativeTime(snapshot.last_success_ts)}）的快照` : '还没有成功抓取过' }}；{{ pollText ? `${pollText}自动重试` : '榜单检查已关闭，不会再抓取' }}</small>
        </div>
      </div>

      <template v-if="!compact">
        <PosterRail v-if="items.length" :items="items" :kind="posterKind(sub.list_key)" @open="emit('view')" />
        <p v-else-if="state === 'pending'" class="hl-shelf-empty">
          还没有抓取过。{{ pollText ? `${pollText}检查一次，抓到后这里显示榜单条目。` : '榜单检查已关闭，开启后才会抓取。' }}
        </p>
        <p v-else-if="state === 'ok'" class="hl-shelf-empty">最近一次抓取没有条目。</p>
      </template>
    </div>
  </article>
</template>

<style scoped>
.hl-subscription-status {
  margin-top: 10px;
  color: var(--m-text-2);
  font-size: var(--fs-sm);
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.hl-shelf {
  padding: 18px 20px 16px;
}
.hl-shelf.is-compact {
  padding-bottom: 14px;
}
.hl-shelf-head {
  display: flex;
  align-items: center;
  gap: 14px;
}
.hl-kind {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 11px;
  color: var(--m-text-2);
  background: var(--m-fill-2);
  border: 1px solid var(--m-line);
}
.hl-shelf-title {
  flex: 1;
  min-width: 0;
}
.hl-shelf-title h3 {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--m-text);
}
.hl-shelf-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hl-shelf-title h3 .m-status {
  flex-shrink: 0;
  font-weight: 400;
}
.hl-shelf-title p {
  margin-top: 3px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0 7px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.hl-shelf-title p i {
  font-style: normal;
  opacity: 0.5;
}
.hl-ignored {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.hl-shelf-actions {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 4px;
}
.m-btn.m-btn.hl-icon-btn {
  width: 34px;
  height: 34px;
  padding: 0;
}
.hl-backfill {
  margin-right: 2px;
}
.is-spinning {
  animation: hl-spin 0.9s linear infinite;
}
@keyframes hl-spin {
  to {
    transform: rotate(360deg);
  }
}
.hl-shelf-body {
  margin-left: 52px;
}
.hl-shelf-rules {
  margin: 12px 0 14px;
}
.hl-shelf.is-compact .hl-shelf-rules {
  margin-bottom: 0;
}
.hl-shelf.is-compact .hl-shelf-alert,
.hl-shelf.is-compact .hl-shelf-paused {
  margin: 12px 0 0;
}
/* 暂停不是异常：用警示色做底和图标，文字保持中性 */
.hl-shelf-paused {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 0 14px;
  padding: 8px 10px 8px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  background: linear-gradient(90deg, color-mix(in srgb, var(--state-warning) 13%, transparent), color-mix(in srgb, var(--state-warning) 3%, transparent));
}
.hl-shelf-paused > svg {
  flex-shrink: 0;
  color: var(--state-warning);
}
.hl-shelf-paused p {
  flex: 1;
  min-width: 0;
}
.hl-shelf-paused b {
  font-weight: 600;
  color: var(--m-text);
}
.hl-shelf-paused .m-btn {
  flex-shrink: 0;
}
.hl-shelf-alert {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin: 0 0 14px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: color-mix(in srgb, var(--state-error) 55%, var(--m-text));
  background: linear-gradient(90deg, color-mix(in srgb, var(--state-error) 14%, transparent), color-mix(in srgb, var(--state-error) 4%, transparent));
}
.hl-shelf-alert > svg {
  flex-shrink: 0;
  margin-top: 1px;
  color: var(--state-error);
}
.hl-shelf-alert-text {
  min-width: 0;
}
.hl-shelf-alert b {
  font-weight: 600;
  color: color-mix(in srgb, var(--state-error) 35%, var(--m-text));
}
.hl-err-detail {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: var(--fs-xs);
  overflow-wrap: anywhere;
}
.hl-shelf-alert small {
  display: block;
  margin-top: 2px;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.hl-shelf-empty {
  padding: 4px 0 2px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
@media (max-width: 768px) {
  .hl-shelf {
    padding: 14px;
  }
  .hl-shelf-head {
    flex-wrap: wrap;
    gap: 10px 12px;
  }
  .hl-kind {
    display: none;
  }
  .hl-shelf-title {
    flex: 1 1 100%;
  }
  .hl-shelf-title h3 {
    font-size: 15px;
  }
  .hl-shelf-actions {
    flex: 1 1 100%;
  }
  .hl-shelf-actions .hl-backfill {
    margin-right: auto;
  }
  .hl-shelf-body {
    margin-left: 0;
  }
  /* 窄屏：说明占一行，「恢复」按钮换到下一行靠右 */
  .hl-shelf-paused {
    flex-wrap: wrap;
  }
  .hl-shelf-paused p {
    flex-basis: calc(100% - 30px);
  }
  .hl-shelf-paused .m-btn {
    margin-left: auto;
  }
}
@media (prefers-reduced-motion: reduce) {
  .is-spinning {
    animation: none;
  }
}
</style>
