<script setup lang="ts">
// features/tasks/components/SchedulerBar.vue —— 调度条：/health 的关键数字和两个暂停开关
// 开关不自己翻转：点一下只发请求，显示以服务端返回的 queue_paused / scheduler_paused 为准，
// 请求失败时开关自然停在原位。「清理僵尸任务」放在「更多」里，由页面负责二次确认。
import { computed } from 'vue'
import { cooldownHint, cooldownLeft, cooldownText } from '@/api/media/cooldown'
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import type { QueuePatch } from '@/api/media/system'
import type { HealthView } from '@/types/media'
import { schedulerFacts } from '../taskView'
import { ZOMBIE_STALE_MINUTES, writeKey } from '../writeKeys'

const props = defineProps<{
  health: HealthView | null
  error?: unknown
  busy?: boolean
  now: number
  /** 任务设置里的同时执行数；没读到时执行中只写正在跑的个数 */
  capacity?: number | null
}>()
const emit = defineEmits<{ 'set-queue': [patch: QueuePatch]; cleanup: [] }>()

const facts = computed(() =>
  props.health ? schedulerFacts(props.health, props.now, props.capacity ?? null) : [],
)
// 被限流（429）时按 Retry-After 倒计时：两个开关共用一个意图键，一起锁住，旁边写还要等几秒
const queueCooldown = computed(() => cooldownLeft(writeKey.queue))
const cleanupCooldown = computed(() => cooldownLeft(writeKey.cleanup(ZOMBIE_STALE_MINUTES)))
</script>

<template>
  <section class="tc-sched m-card" aria-label="调度">
    <template v-if="health">
      <dl class="tc-facts">
        <div
          v-for="f in facts"
          :key="f.key"
          class="tc-fact"
          :class="`is-${f.tone}`"
          :data-fact="f.key"
        >
          <dt>{{ f.label }}</dt>
          <dd class="m-num" :title="f.title">{{ f.value }}</dd>
        </div>
      </dl>
      <div class="tc-sched-controls">
        <label class="tc-toggle">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            data-control="queue"
            :checked="health.queue_paused"
            :disabled="busy || queueCooldown > 0"
            @click.prevent="emit('set-queue', { paused: !health.queue_paused })"
          />
          暂停领取
        </label>
        <label class="tc-toggle">
          <input
            type="checkbox"
            role="switch"
            class="m-switch"
            data-control="scheduler"
            :checked="health.scheduler_paused"
            :disabled="busy || queueCooldown > 0"
            @click.prevent="emit('set-queue', { scheduler_paused: !health.scheduler_paused })"
          />
          暂停定时
        </label>
        <span v-if="queueCooldown > 0" class="tc-cooldown m-num" data-test="queue-cooldown">{{
          cooldownHint(queueCooldown)
        }}</span>
        <details class="tc-more">
          <summary class="m-btn m-btn-sm m-btn-ghost">更多</summary>
          <div class="tc-more-menu m-card">
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="cleanup"
              :disabled="busy || cleanupCooldown > 0"
              @click="emit('cleanup')"
            >
              {{ cooldownText('清理僵尸任务', cleanupCooldown) }}
            </button>
          </div>
        </details>
      </div>
    </template>
    <ErrorDetail v-else-if="error" :error="error" />
    <p v-else class="tc-sched-loading">正在读取调度信息…</p>
  </section>
</template>

<style scoped>
.tc-sched {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 14px 24px;
  padding: 14px 18px;
}
.tc-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 26px;
  margin: 0;
}
.tc-fact dt {
  font-size: var(--fs-xs, 12px);
  color: var(--m-text-3);
}
.tc-fact dd {
  margin: 2px 0 0;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--m-text);
}
.tc-fact.is-warning dd {
  color: var(--state-warning);
}
.tc-fact.is-info dd {
  color: var(--state-info);
}
.tc-sched-controls {
  display: flex;
  align-items: center;
  gap: 18px;
}
.tc-toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
  cursor: pointer;
}
.tc-cooldown {
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
.tc-more {
  position: relative;
}
.tc-more > summary {
  list-style: none;
}
.tc-more > summary::-webkit-details-marker {
  display: none;
}
.tc-more-menu {
  position: absolute;
  right: 0;
  top: calc(100% + 6px);
  z-index: 5;
  padding: 6px;
  white-space: nowrap;
}
.tc-sched-loading {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
</style>
