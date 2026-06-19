<script setup lang="ts">
// features/dedup/components/NotifyCard.vue —— Telegram 通知配置卡
// 旧版蓝本：static/admin_dedup/src/pages/settings/notifyCard.js

import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import CardShell from '@/components/CardShell.vue'
import { useDedupStore } from '../store'
import type { NotifyConfig } from '../api'

const store = useDedupStore()
const toast = useToast()
const { settings } = storeToRefs(store)

interface FormState {
  enabled: boolean
  on_scan_complete: boolean
  on_clean_complete: boolean
  on_duplicate_found: boolean
}

const initial = ref<FormState>({
  enabled: false,
  on_scan_complete: true,
  on_clean_complete: true,
  on_duplicate_found: false,
})
const current = ref<FormState>({ ...initial.value })
const saving = ref(false)

function readForm(cfg: NotifyConfig | null): FormState {
  return {
    enabled: !!cfg?.enabled,
    on_scan_complete: (cfg as { on_scan_complete?: boolean })?.on_scan_complete !== false,
    on_clean_complete: (cfg as { on_clean_complete?: boolean })?.on_clean_complete !== false,
    on_duplicate_found: !!(cfg as { on_duplicate_found?: boolean })?.on_duplicate_found,
  }
}

watch(
  () => settings.value.notify,
  (cfg) => {
    const s = readForm(cfg)
    initial.value = s
    current.value = { ...s }
  },
  { immediate: true },
)

const dirty = computed(
  () =>
    current.value.enabled !== initial.value.enabled ||
    current.value.on_scan_complete !== initial.value.on_scan_complete ||
    current.value.on_clean_complete !== initial.value.on_clean_complete ||
    current.value.on_duplicate_found !== initial.value.on_duplicate_found,
)

async function onSave(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    const body: NotifyConfig = {
      ...(settings.value.notify ?? {}),
      enabled: current.value.enabled,
      on_scan_complete: current.value.on_scan_complete,
      on_clean_complete: current.value.on_clean_complete,
      on_duplicate_found: current.value.on_duplicate_found,
    } as NotifyConfig
    const r = await store.saveNotify(body)
    if (r.ok) toast.success('通知配置已保存')
    else toast.error(`保存失败：${r.detail ?? ''}`)
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  if (!settings.value.notify) void store.loadNotify()
})
</script>

<template>
  <div class="notify-card">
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
          <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
          <path d="M13.73 21a2 2 0 0 1-3.46 0" />
        </svg>
        <span>Telegram 通知</span>
      </template>
      <template #actions>
        <span v-show="dirty" class="muted" style="font-size: var(--fs-xs); color: var(--accent)"
          >有未保存改动</span
        >
      </template>

      <div class="nf-row">
        <span>启用通知</span>
        <label class="switch">
          <input
            type="checkbox"
            id="nf-enabled"
            :checked="current.enabled"
            @change="current.enabled = ($event.target as HTMLInputElement).checked"
          />
          <span class="switch-slider"></span>
        </label>
      </div>
      <div class="nf-sub" id="nf-sub" :class="{ 'is-disabled': !current.enabled }">
        <label class="form-check">
          <input
            type="checkbox"
            id="nf-on-scan"
            :checked="current.on_scan_complete"
            :disabled="!current.enabled"
            @change="current.on_scan_complete = ($event.target as HTMLInputElement).checked"
          />
          <span>扫描完成时通知</span>
        </label>
        <label class="form-check">
          <input
            type="checkbox"
            id="nf-on-clean"
            :checked="current.on_clean_complete"
            :disabled="!current.enabled"
            @change="current.on_clean_complete = ($event.target as HTMLInputElement).checked"
          />
          <span>清理完成时通知</span>
        </label>
        <label class="form-check">
          <input
            type="checkbox"
            id="nf-on-dup"
            :checked="current.on_duplicate_found"
            :disabled="!current.enabled"
            @change="current.on_duplicate_found = ($event.target as HTMLInputElement).checked"
          />
          <span>发现重复时通知</span>
        </label>
      </div>
      <div class="nf-actions">
        <button
          class="btn btn-primary btn-sm"
          data-act="save"
          type="button"
          :disabled="saving"
          @click="onSave"
        >
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </div>
    </CardShell>
  </div>
</template>

<style scoped>
/* Telegram 通知卡私有样式（原 dedup.css settings 段 .nf-* 迁入，去 .legacy-page-dedup 前缀）。
   .switch / .form-check / .btn* / .muted 为共享原子，留全局。 */
.nf-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border);
  margin-bottom: 12px;
}
.nf-sub {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-left: 4px;
  transition: opacity var(--motion-fast) var(--easing);
}
.nf-sub.is-disabled {
  opacity: 0.45;
  pointer-events: none;
}
.nf-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
