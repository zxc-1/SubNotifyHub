<script setup lang="ts">
// features/config/components/CfgNote.vue —— 面板内的提醒
// warn：生效有前提或有副作用；danger：会放开安全限制或丢数据；info / ok：补充说明。
// 放在 CfgGroup 里是一条通栏的浅色带；放在设置行的 after 插槽里是一行彩色小字。

interface Props {
  tone?: 'info' | 'warn' | 'danger' | 'ok'
}
withDefaults(defineProps<Props>(), { tone: 'info' })
</script>

<template>
  <div class="cfg-note" :data-tone="tone" role="note">
    <svg
      v-if="tone === 'info' || tone === 'ok'"
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="16" x2="12" y2="12" />
      <line x1="12" y1="8" x2="12.01" y2="8" />
    </svg>
    <svg
      v-else
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >
      <path
        d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
      />
      <line x1="12" y1="9" x2="12" y2="13" />
      <line x1="12" y1="17" x2="12.01" y2="17" />
    </svg>
    <div class="cfg-note-body"><slot /></div>
  </div>
</template>

<style scoped>
.cfg-note {
  --tone: var(--faint);
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 12px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--text-strong) 4%, transparent);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.cfg-note > svg {
  flex: 0 0 auto;
  margin-top: 3px;
  color: var(--tone);
}
.cfg-note[data-tone='warn'] {
  --tone: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 9%, transparent);
  color: color-mix(in srgb, var(--state-warning) 70%, var(--text-strong));
}
.cfg-note[data-tone='danger'] {
  --tone: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 9%, transparent);
  color: color-mix(in srgb, var(--state-error) 70%, var(--text-strong));
}
.cfg-note[data-tone='ok'] {
  --tone: var(--state-success);
}
.cfg-note-body {
  min-width: 0;
  overflow-wrap: anywhere;
}
.cfg-note-body :deep(ul) {
  margin: 4px 0 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
</style>
