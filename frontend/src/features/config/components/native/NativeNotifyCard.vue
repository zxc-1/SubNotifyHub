<script setup lang="ts">
// features/config/components/native/NativeNotifyCard.vue —— 通知器面板里的原生通知状态和测试推送（设计 6.6）
// 原生通知走自己的投递队列（订阅、STRM、Emby 入库的通知都在任务中心的「投递记录」里），
// 渠道设置还是上面这些；这里只说原生通知现在能不能发，以及发一条测试推送看结果。
import { onMounted } from 'vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import NativeCard from './NativeCard.vue'
import { useNativeNotify } from './useNativeNotify'

const notify = useNativeNotify()
const { view, unsupported, loading, loadError, sending, outcome, sendError, pending, canTest } =
  notify

onMounted(() => void notify.load())
</script>

<template>
  <NativeCard
    title="原生通知"
    :desc="view?.note ?? ''"
    :badge="view?.badge ?? ''"
    :badge-tone="view?.tone ?? 'idle'"
    :loading="loading && !view"
    :error="view ? null : loadError"
    @retry="notify.load()"
  >
    <template #actions>
      <button
        type="button"
        class="btn btn-sm btn-secondary"
        data-action="test"
        :disabled="!canTest"
        :title="canTest ? '发一条测试通知，结果在投递记录里也能看到' : '原生通知现在发不出去'"
        @click="notify.test()"
      >
        {{ sending ? '发送中…' : '测试推送' }}
      </button>
    </template>

    <p v-if="unsupported.length > 0" class="nn-note" data-role="unsupported">
      原生通知只发有送达回执的 Telegram；{{ unsupported.join('、') }}
      收不到原生通知（旧的通知照旧发）。
    </p>
    <UnknownOutcome
      v-if="pending"
      :description="pending.description"
      can-resend
      :busy="sending"
      @resend="notify.resend()"
      @dismiss="notify.dismiss()"
    />
    <p v-if="sendError" class="nn-error" role="alert">{{ sendError }}</p>
    <p v-if="outcome" class="nn-result" data-role="test-result" :data-tone="outcome.tone">
      <span>{{ outcome.text }}</span>
      <RouterLink to="/admin/tasks/deliveries" class="nn-link">投递记录</RouterLink>
    </p>
  </NativeCard>
</template>

<style scoped>
.nn-note {
  margin: 0;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.nn-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.nn-result {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  margin: 0;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  font-size: var(--fs-sm);
  color: var(--text);
}
.nn-result[data-tone='ok'] {
  border-color: color-mix(in srgb, var(--state-success) 40%, var(--border));
}
.nn-result[data-tone='warn'] {
  border-color: color-mix(in srgb, var(--state-warning) 40%, var(--border));
}
.nn-result[data-tone='err'] {
  border-color: color-mix(in srgb, var(--state-error) 45%, var(--border));
  color: var(--state-error);
}
.nn-link {
  color: var(--accent);
  font-size: var(--fs-xs);
}
</style>
