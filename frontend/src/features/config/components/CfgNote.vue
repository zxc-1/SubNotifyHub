<script setup lang="ts">
// features/config/components/CfgNote.vue —— 面板内的说明 / 提示条
// info：补充说明；warn：生效有前提或有副作用；danger：会放开安全限制或丢数据。

interface Props {
  tone?: 'info' | 'warn' | 'danger' | 'ok'
}
withDefaults(defineProps<Props>(), { tone: 'info' })
</script>

<template>
  <div class="cfg-note" :data-tone="tone" role="note">
    <svg
      v-if="tone === 'info' || tone === 'ok'"
      width="15"
      height="15"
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
      width="15"
      height="15"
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
  --tone: var(--muted);
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.cfg-note > svg {
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--tone);
}
.cfg-note[data-tone='warn'] {
  --tone: var(--state-warning);
  border-color: color-mix(in srgb, var(--state-warning) 30%, transparent);
  background: color-mix(in srgb, var(--state-warning) 7%, transparent);
  color: var(--text);
}
.cfg-note[data-tone='danger'] {
  --tone: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 30%, transparent);
  background: color-mix(in srgb, var(--state-error) 7%, transparent);
  color: var(--text);
}
.cfg-note[data-tone='ok'] {
  --tone: var(--state-success);
}
.cfg-note-body {
  min-width: 0;
  overflow-wrap: anywhere;
}
.cfg-note-body :deep(code) {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.92em;
  padding: 0 4px;
  border-radius: 4px;
  background: var(--surface-3);
  color: var(--text);
}
.cfg-note-body :deep(ul) {
  margin: 4px 0 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
</style>
