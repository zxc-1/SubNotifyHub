<script setup lang="ts">
// features/strm/components/StrmSharePlayback.vue —— 分享播放（设计 6.3「分享播放」）
// 列最近接收（分享 STRM 播放时转存到自己网盘的文件），可以按账号筛；每行能撤销 / 重签它的播放授权；
// 「立即清理」删掉过期的转存。签发新的分享播放授权要先做分享分析，在整理页（P3）。
// 分享播放不可用（features.share_playback）时写原因：重签用不了，撤销照样能点（只是作废链接）。
import { computed, onMounted, ref, watch } from 'vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { bindingLabel, providerLabel } from '@/api/media/directories'
import { codeTitle } from '@/api/media/errors'
import JobStatus from '@/features/media/components/JobStatus.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import JobDrawer from '@/features/tasks/components/JobDrawer.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import { formatBytes, formatDateTime } from '@/utils/format'
import { copyState } from '../strmView'
import { useStrmSharePlayback } from '../useStrmSharePlayback'

const caps = useMediaCapabilities()
const now = ref(Date.now())
const openJob = ref<string | null>(null)
/** 回执提示上的「查看任务」 */
function showJob(id: string): void {
  now.value = Date.now()
  openJob.value = id
}
const store = useStrmSharePlayback({ openJob: showJob })
const { account, accounts, items, cursor, loading, loadingMore, loadError, busy, pending } = store

onMounted(() => {
  void store.loadAccounts()
  void store.load()
})
watch(account, () => void store.load())

const share = computed(() => caps.feature('share_playback'))
const shareReason = computed(() => {
  const code = share.value.reason
  return code ? (codeTitle(code) ?? code) : '分享播放暂时不可用'
})
</script>

<template>
  <section class="ssp" aria-labelledby="ssp-title">
    <header class="ssp-head">
      <div class="ssp-intro">
        <h2 id="ssp-title" class="ssp-title">分享播放</h2>
        <p class="ssp-lead">
          分享 STRM
          播放时，文件先转存到自己的网盘再播放。这里列最近转存的文件；撤销或重签它的播放授权会让旧的
          STRM 链接作废。新的分享 STRM 在整理页分析分享后生成。
        </p>
      </div>
      <div class="ssp-tools">
        <label class="ssp-filter">
          <span class="ssp-label">账号</span>
          <select v-model="account" class="m-select" data-filter="account">
            <option value="">全部账号</option>
            <option v-for="a in accounts" :key="a.binding_id" :value="a.binding_id">
              {{ providerLabel(a.provider_id) }} · {{ a.name }}
            </option>
          </select>
        </label>
        <button
          type="button"
          class="m-btn m-btn-glass"
          data-action="cleanup"
          title="删掉超过保留天数、没在播放的转存文件"
          :disabled="busy.cleanup"
          @click="store.cleanup()"
        >
          <Icon name="trash" :size="15" />立即清理
        </button>
      </div>
    </header>

    <p v-if="!share.available" class="ssp-warn m-card" role="status" data-test="share-unavailable">
      <Icon name="alert" :size="15" />
      分享播放暂时不可用：{{ shareReason }}。重签要等它恢复，撤销照样能用。
    </p>
    <UnknownOutcome
      v-if="pending"
      :description="pending.intent.description"
      can-resend
      :busy="busy.pending"
      @resend="store.resend()"
      @dismiss="store.dismiss()"
    />
    <LoadingCard v-if="loading && items.length === 0" message="正在读取最近接收…" />
    <div v-else-if="loadError" data-test="load-error">
      <ErrorCard
        title="最近接收没读到"
        :message="loadError.message || loadError.title"
        :retry="() => void store.load()"
      />
    </div>
    <EmptyState
      v-else-if="items.length === 0"
      data-test="no-receives"
      icon="film"
      title="还没有接收过分享文件"
      description="播放分享 STRM 时，文件会先转存到网盘，转存的会列在这里。"
    />
    <template v-else>
      <ul class="ssp-list m-card" :aria-busy="loading">
        <li v-for="c in items" :key="c.copy_id" class="ssp-row" :data-copy="c.copy_id">
          <div class="ssp-main">
            <span class="ssp-name" :title="c.name">{{ c.name }}</span>
            <p class="ssp-meta">
              <JobStatus
                :state="c.state"
                :label="copyState(c.state).label"
                :tone="copyState(c.state).tone"
              />
              <span class="m-num">{{ formatBytes(c.size) }}</span>
              <span>{{ bindingLabel(c.binding_id, accounts) }}</span>
              <span>最近播放 {{ formatDateTime(c.touched_at_ms) }}</span>
            </p>
          </div>
          <span class="ssp-actions">
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost"
              data-action="reissue"
              :title="
                share.available
                  ? '作废旧链接，换一个新的 STRM 文件'
                  : `分享播放不可用：${shareReason}`
              "
              :disabled="!share.available || busy[c.source_id]"
              @click="store.reissue(c)"
            >
              重签
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost ssp-danger"
              data-action="revoke"
              title="作废这个文件的 STRM 链接"
              :disabled="busy[c.source_id]"
              @click="store.revoke(c)"
            >
              撤销授权
            </button>
          </span>
        </li>
      </ul>
      <LoadMore
        :has-more="cursor !== null"
        :loading="loadingMore"
        :loaded="items.length"
        @more="store.more()"
      />
    </template>
    <JobDrawer :job-id="openJob" :now="now" @close="openJob = null" />
  </section>
</template>

<style scoped>
.ssp-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px 24px;
  margin: 16px 0 14px;
}
.ssp-intro {
  min-width: 0;
  max-width: 680px;
}
.ssp-title {
  margin: 0 0 4px;
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--m-text);
}
.ssp-lead {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.ssp-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 10px;
}
.ssp-filter {
  display: flex;
  flex: 1 1 180px;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.ssp-filter .m-select {
  width: 100%;
  min-width: 0;
  text-overflow: ellipsis;
}
.ssp-label {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ssp-warn {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 12px;
  padding: 10px 14px;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
.ssp-list {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
}
.ssp-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px 12px;
  padding: 10px 16px;
}
.ssp-row + .ssp-row {
  border-top: 1px solid var(--m-line);
}
.ssp-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.ssp-name {
  font-size: var(--fs-sm);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.ssp-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.ssp-actions {
  display: flex;
  gap: 6px;
}
.ssp-danger {
  color: var(--state-error);
}
@media (max-width: 640px) {
  .ssp-row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
