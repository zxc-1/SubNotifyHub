<script setup lang="ts">
// features/subscriptions/components/RunHistory.vue —— 订阅详情的运行记录（/subscriptions/{id}/runs，游标分页）
// 列表本身是共用的 JobRunList；这里给数据来源和订阅结果码的说法。
import JobRunList from '@/features/media/components/JobRunList.vue'
import { useSubscriptionsApi } from '../api'
import { outcomeLabel } from '../subscriptionView'

const PAGE = 20

const props = defineProps<{ subscriptionId: string; now: number; reloadKey: number }>()
const emit = defineEmits<{ open: [jobId: string] }>()
const api = useSubscriptionsApi()

const fetchPage = (cursor: string | null, signal?: AbortSignal) =>
  api.runs(props.subscriptionId, { cursor, limit: PAGE }, signal)
</script>

<template>
  <JobRunList
    :fetch-page="fetchPage"
    :scope="subscriptionId"
    :now="now"
    :reload-key="reloadKey"
    :outcome="outcomeLabel"
    empty-text="还没跑过：点「立即运行」，或者等定时到点。"
    @open="emit('open', $event)"
  />
</template>
