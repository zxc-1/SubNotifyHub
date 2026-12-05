<script setup lang="ts">
// features/media/components/UnknownOutcome.vue —— 写请求发出去但没收到结果时的提示
// 「再试一次」用同一个幂等键，后端会返回第一次的结果，不会重复执行；含密钥的请求刷新后不能重发。
defineProps<{ description: string; canResend?: boolean; busy?: boolean }>()
defineEmits<{ resend: []; dismiss: [] }>()
</script>

<template>
  <div class="m-unknown-outcome" role="status">
    <p class="m-unknown-outcome-text">
      <strong>{{ description }}</strong>
      <span>已经发出，但没收到结果，不确定是否已经生效。</span>
    </p>
    <div class="m-unknown-outcome-actions">
      <button
        v-if="canResend"
        type="button"
        class="m-btn m-btn-sm"
        data-action="resend"
        :disabled="busy"
        @click="$emit('resend')"
      >
        用同一个请求再试
      </button>
      <button
        type="button"
        class="m-btn m-btn-sm m-btn-glass"
        data-action="dismiss"
        @click="$emit('dismiss')"
      >
        我已核对
      </button>
    </div>
  </div>
</template>

<style scoped>
.m-unknown-outcome {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--state-warning) 40%, transparent);
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
  color: var(--m-text-2);
  font-size: 13px;
}
.m-unknown-outcome-text {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.m-unknown-outcome-text strong {
  color: var(--state-warning);
  font-weight: 600;
}
.m-unknown-outcome-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}
</style>
