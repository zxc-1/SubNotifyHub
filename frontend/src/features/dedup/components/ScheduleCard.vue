<script setup lang="ts">
// features/dedup/components/ScheduleCard.vue —— 定时任务配置卡
// 旧版蓝本：static/admin_dedup/src/pages/settings/scheduleCard.js

import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import CardShell from '@/components/CardShell.vue'
import { useDedupStore } from '../store'
import CronInput from './CronInput.vue'
import type { ScheduleConfig } from '../api'
import { formatDateTime } from '../utils'

const store = useDedupStore()
const toast = useToast()
const { settings } = storeToRefs(store)

interface FormState {
  enabled: boolean
  scan_cron: string
  clean_enabled: boolean
  use_incremental: boolean
}

const initial = ref<FormState>({
  enabled: false,
  scan_cron: '0 3 * * *',
  clean_enabled: false,
  use_incremental: true,
})
const current = ref<FormState>({ ...initial.value })
const saving = ref(false)
const triggering = ref(false)
const cronRef = ref<InstanceType<typeof CronInput> | null>(null)

function readForm(cfg: ScheduleConfig | null): FormState {
  return {
    enabled: !!cfg?.enabled,
    scan_cron: (cfg?.scan_cron as string) ?? (cfg?.cron as string) ?? '0 3 * * *',
    clean_enabled: !!(cfg as { clean_enabled?: boolean })?.clean_enabled,
    use_incremental: (cfg as { use_incremental?: boolean })?.use_incremental !== false,
  }
}

watch(
  () => settings.value.schedule,
  (cfg) => {
    const s = readForm(cfg)
    initial.value = s
    current.value = { ...s }
  },
  { immediate: true },
)

const cfgRaw = computed(() => settings.value.schedule)
const running = computed(
  () =>
    !!(cfgRaw.value as { running?: boolean; scheduler_running?: boolean })?.running ||
    !!(cfgRaw.value as { running?: boolean; scheduler_running?: boolean })?.scheduler_running,
)
const nextRun = computed(() => {
  const v = (cfgRaw.value as { next_scan_time?: number; next_run?: number })?.next_scan_time
  return v ?? cfgRaw.value?.next_run
})
const lastRun = computed(() => {
  const v = (cfgRaw.value as { last_scan_time?: number; last_run?: number })?.last_scan_time
  return v ?? cfgRaw.value?.last_run
})

async function onSave(): Promise<void> {
  if (saving.value) return
  if (current.value.enabled && cronRef.value && !cronRef.value.isValid) {
    toast.error('扫描 cron 无效，请检查')
    return
  }
  saving.value = true
  try {
    const body: ScheduleConfig = {
      ...(settings.value.schedule ?? { enabled: false }),
      enabled: current.value.enabled,
      cron: current.value.scan_cron,
      scan_cron: current.value.scan_cron,
      clean_enabled: current.value.clean_enabled,
      use_incremental: current.value.use_incremental,
    } as ScheduleConfig
    const r = await store.saveSchedule(body)
    if (r.ok) toast.success('定时配置已保存')
    else toast.error(`保存失败：${r.detail ?? ''}`)
  } finally {
    saving.value = false
  }
}

async function onTrigger(): Promise<void> {
  if (triggering.value) return
  triggering.value = true
  try {
    const r = await store.api.schedule.trigger()
    toast.info(r.task_id ? `已触发扫描（${r.task_id}）` : '已触发扫描')
    setTimeout(() => void store.loadSchedule(), 1500)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '触发失败')
  } finally {
    triggering.value = false
  }
}

onMounted(() => {
  if (!settings.value.schedule) void store.loadSchedule()
})
</script>

<template>
  <div class="schedule-card">
    <CardShell>
      <template #title>
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="10" />
          <polyline points="12 6 12 12 16 14" />
        </svg>
        <span>定时任务</span>
      </template>
      <template #actions>
        <span class="sc-status" id="sc-status">
          <span class="chip" :class="{ success: running }">{{ running ? '运行中' : '空闲' }}</span>
          <span class="muted">
            下次：{{ nextRun ? formatDateTime(nextRun) : '--' }} · 上次：{{
              lastRun ? formatDateTime(lastRun) : '--'
            }}
          </span>
        </span>
      </template>

      <div class="sc-row">
        <label class="form-check">
          <input
            type="checkbox"
            id="sc-enabled"
            :checked="current.enabled"
            @change="current.enabled = ($event.target as HTMLInputElement).checked"
          />
          <span>启用定时扫描</span>
        </label>
      </div>
      <div id="sc-scan-cron" style="margin-top: 12px">
        <CronInput
          ref="cronRef"
          v-model="current.scan_cron"
          label="扫描 cron"
          placeholder="0 3 * * *"
        />
      </div>
      <div class="sc-row" style="margin-top: 14px">
        <label class="form-check">
          <input
            type="checkbox"
            id="sc-clean-enabled"
            :checked="current.clean_enabled"
            @change="current.clean_enabled = ($event.target as HTMLInputElement).checked"
          />
          <span>扫描完成后自动清理（使用扫描的同一 cron）</span>
        </label>
      </div>
      <div class="sc-row" style="margin-top: 14px">
        <label class="form-check">
          <input
            type="checkbox"
            id="sc-incremental"
            :checked="current.use_incremental"
            @change="current.use_incremental = ($event.target as HTMLInputElement).checked"
          />
          <span>使用增量扫描（跳过已记录文件）</span>
        </label>
      </div>
      <div class="sc-actions">
        <button
          class="btn btn-secondary btn-sm"
          data-act="trigger"
          type="button"
          :disabled="triggering"
          @click="onTrigger"
        >
          {{ triggering ? '触发中…' : '立即触发' }}
        </button>
        <button
          class="btn btn-primary btn-sm"
          data-act="save"
          type="button"
          :disabled="saving"
          @click="onSave"
        >
          {{ saving ? '保存中…' : '保存配置' }}
        </button>
      </div>
    </CardShell>
  </div>
</template>

<style scoped>
/* 定时任务卡私有样式（原 dedup.css settings 段 .sc-* 迁入，去 .legacy-page-dedup 前缀）。
   .chip / .btn* / .form-check / .muted 为共享原子，留全局。CronInput 自带 scoped。 */
.sc-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.sc-status {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-base);
}
.sc-status .muted {
  color: var(--muted);
}
.sc-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 18px;
}
</style>
