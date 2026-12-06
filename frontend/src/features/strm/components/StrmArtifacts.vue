<script setup lang="ts">
// features/strm/components/StrmArtifacts.vue —— STRM 产物（设计 6.3「产物」）
// 按生成配置和状态筛（地址里带 ?profile=&state=，任务页的「产物 N」链到这里），游标分页、滚到底接着读。
// 每行：相对路径、状态、播放授权、生成时间、哪个配置；可以换播放授权（旧链接作废，后台重写文件）。
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import JobStatus from '@/features/media/components/JobStatus.vue'
import LoadMore from '@/features/media/components/LoadMore.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import JobDrawer from '@/features/tasks/components/JobDrawer.vue'
import type { StrmArtifactView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { ARTIFACT_STATES, artifactState } from '../strmView'
import { ROTATABLE, useStrmArtifacts } from '../useStrmArtifacts'

const route = useRoute()
const router = useRouter()
const one = (value: unknown) => (typeof value === 'string' ? value : '')
const now = ref(Date.now())
const openJob = ref<string | null>(null)
/** 回执提示上的「查看任务」 */
function showJob(id: string): void {
  now.value = Date.now()
  openJob.value = id
}
const store = useStrmArtifacts(
  { profile_id: one(route.query.profile), state: one(route.query.state) },
  { openJob: showJob },
)
const { filter, items, total, cursor, loading, loadingMore, loadError, busy, pending } = store
const { profileOptions, filtered, profileLabel } = store

onMounted(() => {
  void store.loadCatalog()
  void store.load()
})

watch(
  () => [filter.profile_id, filter.state],
  () => {
    const query: Record<string, string> = {}
    if (filter.profile_id) query.profile = filter.profile_id
    if (filter.state) query.state = filter.state
    void router.replace({ query })
    void store.load()
  },
)

const playbackText = (a: StrmArtifactView) =>
  a.state !== 'committed' ? '' : a.playback === 'configured' ? '播放授权有效' : '授权已作废'
const canRotate = (a: StrmArtifactView) => ROTATABLE.includes(a.state)
</script>

<template>
  <section class="sa" aria-labelledby="sa-title">
    <header class="sa-head">
      <div class="sa-intro">
        <h2 id="sa-title" class="sa-title">STRM 产物</h2>
        <p class="sa-lead">
          生成的 STRM 文件，按生成配置和状态筛。路径是相对输出目录的；换播放授权后旧链接马上作废。
        </p>
      </div>
      <div class="sa-filters">
        <label class="sa-filter">
          <span class="sa-label">生成配置</span>
          <select v-model="filter.profile_id" class="m-select" data-filter="profile">
            <option value="">全部生成配置</option>
            <option v-for="o in profileOptions" :key="o.value" :value="o.value">
              {{ o.label }}
            </option>
            <option
              v-if="filter.profile_id && !profileOptions.some((o) => o.value === filter.profile_id)"
              :value="filter.profile_id"
            >
              {{ profileLabel(filter.profile_id) }}
            </option>
          </select>
        </label>
        <label class="sa-filter">
          <span class="sa-label">状态</span>
          <select v-model="filter.state" class="m-select" data-filter="state">
            <option value="">全部状态</option>
            <option v-for="s in ARTIFACT_STATES" :key="s.value" :value="s.value">
              {{ s.label }}
            </option>
          </select>
        </label>
      </div>
    </header>

    <UnknownOutcome
      v-if="pending"
      :description="pending.intent.description"
      can-resend
      :busy="busy[pending.artifact.artifact_id]"
      @resend="store.resend()"
      @dismiss="store.dismiss()"
    />
    <LoadingCard v-if="loading && items.length === 0" message="正在读取产物…" />
    <div v-else-if="loadError" data-test="load-error">
      <ErrorCard
        title="产物没读到"
        :message="loadError.message || loadError.title"
        :retry="() => void store.load()"
      />
    </div>
    <EmptyState
      v-else-if="items.length === 0"
      data-test="no-artifacts"
      icon="layers"
      :title="filtered ? '没有符合条件的产物' : '还没有产物'"
      :description="
        filtered ? '换个配置或状态看看。' : '在 STRM 任务里点「立即运行」，生成后会列在这里。'
      "
    />
    <template v-else>
      <ul class="sa-list m-card" :aria-busy="loading">
        <li v-for="a in items" :key="a.artifact_id" class="sa-row" :data-artifact="a.artifact_id">
          <div class="sa-main">
            <span class="sa-path m-num" :title="a.relative_path">{{ a.relative_path }}</span>
            <p class="sa-meta">
              <JobStatus
                :state="a.state"
                :label="artifactState(a.state).label"
                :tone="artifactState(a.state).tone"
              />
              <span v-if="playbackText(a)">{{ playbackText(a) }}</span>
              <span>{{
                a.committed_at ? `生成于 ${formatDateTime(a.committed_at)}` : '还没生成'
              }}</span>
              <span>{{ profileLabel(a.profile_id) }}</span>
            </p>
          </div>
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-ghost"
            data-action="rotate"
            :title="
              canRotate(a) ? '换一份播放授权，旧链接作废' : '只有已生成或文件不见了的能换授权'
            "
            :disabled="!canRotate(a) || busy[a.artifact_id]"
            @click="store.rotate(a)"
          >
            <Icon name="refresh" :size="14" />换授权
          </button>
        </li>
      </ul>
      <LoadMore
        :has-more="cursor !== null"
        :loading="loadingMore"
        :loaded="items.length"
        :total="total"
        @more="store.more()"
      />
    </template>
    <JobDrawer :job-id="openJob" :now="now" @close="openJob = null" />
  </section>
</template>

<style scoped>
.sa-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px 24px;
  margin: 16px 0 14px;
}
.sa-intro {
  min-width: 0;
  max-width: 640px;
}
.sa-title {
  margin: 0 0 4px;
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--m-text);
}
.sa-lead {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.sa-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  min-width: 0;
  max-width: 100%;
}
.sa-filter {
  display: flex;
  flex: 1 1 180px;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
/* 下拉框默认按最长的选项撑宽（任务名长时会撑出屏幕），跟着格子走 */
.sa-filter .m-select {
  width: 100%;
  min-width: 0;
  text-overflow: ellipsis;
}
.sa-label {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sa-list {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
}
.sa-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px 12px;
  padding: 10px 16px;
}
.sa-row + .sa-row {
  border-top: 1px solid var(--m-line);
}
.sa-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.sa-path {
  font-size: var(--fs-sm);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.sa-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
@media (max-width: 640px) {
  .sa-filter {
    flex: 1 1 100%;
  }
}
</style>
