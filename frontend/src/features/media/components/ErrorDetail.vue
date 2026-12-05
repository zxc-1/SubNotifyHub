<script setup lang="ts">
// features/media/components/ErrorDetail.vue —— 原生媒体接口错误的详细说明
// 文案和动作来自 describeMediaError（API 规格 §8）；错误码和 trace_id 给用户复制，方便排查。
import { computed, ref } from 'vue'
import { describeMediaError } from '@/api/media/errors'

const props = defineProps<{ error: unknown }>()
const view = computed(() => describeMediaError(props.error))
const copied = ref(false)

async function copyTrace(): Promise<void> {
  const text = [view.value.code, view.value.traceId].filter(Boolean).join(' · ')
  try {
    await navigator.clipboard.writeText(text)
    copied.value = true
    window.setTimeout(() => (copied.value = false), 1500)
  } catch (err) {
    console.warn('[media] 复制错误信息失败：', err)
  }
}
</script>

<template>
  <div class="m-error-detail" role="alert">
    <strong class="m-error-title">{{ view.title }}</strong>
    <p v-if="view.message && view.message !== view.title" class="m-error-message">
      {{ view.message }}
    </p>
    <ul v-if="view.fields.length > 0" class="m-error-fields">
      <li v-for="f in view.fields" :key="f.path">
        <code>{{ f.path }}</code>
        <span>{{ f.message }}</span>
      </li>
    </ul>
    <p v-if="view.code || view.traceId" class="m-error-trace">
      <span>{{ view.code }}</span>
      <span v-if="view.traceId">trace {{ view.traceId }}</span>
      <button type="button" class="m-error-copy" @click="copyTrace">
        {{ copied ? '已复制' : '复制' }}
      </button>
    </p>
  </div>
</template>

<style scoped>
.m-error-detail {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--state-error) 32%, transparent);
  background: color-mix(in srgb, var(--state-error) 6%, transparent);
  font-size: 13px;
  color: var(--m-text-2);
}
.m-error-title {
  color: var(--state-error);
}
.m-error-message {
  margin: 0;
}
.m-error-fields {
  margin: 0;
  padding-left: 16px;
}
.m-error-fields code {
  margin-right: 6px;
}
.m-error-trace {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 12px;
  color: var(--m-text-3);
  font-family: var(--font-mono, ui-monospace, monospace);
}
.m-error-copy {
  border: 0;
  background: none;
  padding: 0;
  color: var(--accent);
  cursor: pointer;
  font-size: 12px;
}
</style>
