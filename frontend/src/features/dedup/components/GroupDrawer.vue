<script setup lang="ts">
// features/dedup/components/GroupDrawer.vue —— 重复组详情抽屉（两步）
//   detail：海报横幅 + 版本对比（选保留 / 勾清理）+ 文件位置
//   preview：逐文件列出后端清理计划，确认前不改动任何文件；红色只出现在这一步的确认按钮
// 不可执行的文件如实列出并跳过，其余照常执行。
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import Drawer from '@/components/Drawer.vue'
import Icon from '@/components/Icon.vue'
import IconButton from '@/components/IconButton.vue'
import MediaPoster from '@/features/media/components/MediaPoster.vue'
import LocationBadge from '@/features/media/components/LocationBadge.vue'
import { useToast } from '@/composables/useToast'
import { useDedupStore } from '../store'
import type { GroupListItem } from '../api'
import { formatBytes, matchTypeLabel } from '../utils'
import { episodeMarker, groupDisplay, isTvGroup, mediaKeyOf, sortVersions, storageLocation } from '../groupView'
import { planCounts, type CleanPlanItemView } from '../cleanPlanView'
import VersionCompare from './VersionCompare.vue'
import CleanPlanPreview from './CleanPlanPreview.vue'

const store = useDedupStore()
const toast = useToast()
const { drawer } = storeToRefs(store)

const detail = computed(() => drawer.value.detail)
const currentTaskId = computed(() => store.groups.task_id || store.scan.task_id || undefined)

// 详情还没回来时用列表里的同一组撑起横幅，避免标题闪成 group_id
const group = computed<GroupListItem | null>(
  () => detail.value ?? store.groups.items.find((g) => g.group_id === drawer.value.groupId) ?? null,
)
const media = computed(() => {
  const key = group.value ? mediaKeyOf(group.value) : ''
  return key ? store.media[key] : undefined
})
const view = computed(() => (group.value ? groupDisplay(group.value, media.value) : null))
const heroBg = computed(() => view.value?.backdrop || view.value?.poster || null)
const episode = computed(() => (group.value ? episodeMarker(group.value) : ''))
const isTv = computed(() => (group.value ? isTvGroup(group.value, media.value) : false))
const similar = computed(() => detail.value?.match_type === 'similarity')

const MATCH_HINT: Record<string, string> = {
  exact: '文件哈希一致，是同一个文件的多份拷贝',
  media_id: 'TMDB ID / 番号相同，是同一作品的不同版本',
  similarity: '只是片名和年份相近，清理前请确认确实是同一部',
}

const recommendedId = computed(() => detail.value?.recommended_file_id ?? null)
const versions = computed(() => sortVersions(detail.value?.files ?? [], recommendedId.value))
const selectedIds = computed(() => versions.value.filter((f) => drawer.value.selected.has(f.file_id)).map((f) => f.file_id))
const selectedBytes = computed(() => versions.value.filter((f) => drawer.value.selected.has(f.file_id)).reduce((n, f) => n + Number(f.size || 0), 0))
const counts = computed(() => planCounts(((drawer.value.plan?.items ?? []) as unknown as CleanPlanItemView[])))

const keeping = ref(false)
const busy = computed(() => drawer.value.planBusy || keeping.value)

async function onKeep(fid: string): Promise<void> {
  keeping.value = true
  try {
    await store.api.files.recommend(fid, currentTaskId.value)
    const status = await store.refreshDrawer()
    if (status === 'ok') toast.success('已改为保留这个版本')
    void store.loadGroups()
  } catch (err) {
    toast.error(`保留版本没有改成：${err instanceof Error ? err.message : '操作失败'}`)
  } finally {
    keeping.value = false
  }
}

async function onExecute(): Promise<void> {
  const r = await store.executeCleanPlan()
  if (r.ok) {
    const parts = [`已清理 ${r.cleaned} 个文件`]
    if (r.skipped) parts.push(`跳过 ${r.skipped} 个无法自动清理的`)
    if (r.groupRemoved) parts.push('这组已没有重复')
    toast.success(parts.join('，'))
  } else if (r.cleaned > 0) {
    toast.warn(`已清理 ${r.cleaned} 个，${r.failed} 个失败`)
  } else if (!drawer.value.planError) {
    toast.error(`清理失败：${r.detail ?? '未知原因'}`)
  }
}

async function onCopyPath(path: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(path)
    toast.info('已复制路径')
  } catch {
    // 非 HTTPS 访问时浏览器不开放剪贴板
    toast.error('复制失败：浏览器不允许访问剪贴板，请手动选中路径复制')
  }
}
</script>

<template>
  <Drawer :open="drawer.open" width="640px" mobile="fullscreen" :dismissible="!busy" @close="store.closeDrawer()">
    <template #hero="{ titleId }">
      <div class="gd-hero" :class="{ 'has-bg': heroBg }">
        <img v-if="heroBg" class="gd-hero-bg" :src="heroBg" alt="" aria-hidden="true" />
        <MediaPoster class="gd-poster" :src="view?.poster" :kind="isTv ? 'tv' : 'movie'" :alt="view?.title ?? ''" />
        <div class="gd-hero-text">
          <h2 :id="titleId">
            {{ view?.title || (drawer.groupId ? `重复组 ${drawer.groupId.slice(0, 8)}` : '详情') }}<span v-if="view?.year" class="gd-year">{{ view.year }}</span>
            <span v-if="episode" class="gd-ep">{{ episode }}</span>
          </h2>
          <p v-if="group" class="gd-sub">
            <span>{{ isTv ? '剧集单集' : '电影' }}</span><i>·</i><span>{{ group.file_count }} 个版本</span><i>·</i><span>共 {{ formatBytes(group.total_size) }}</span>
          </p>
          <p v-if="detail" class="gd-match" :class="{ 'is-warn': similar }">
            <Icon :name="similar ? 'alert' : 'shield'" :size="14" />{{ matchTypeLabel(detail.match_type) }}<template v-if="MATCH_HINT[String(detail.match_type)]">：{{ MATCH_HINT[String(detail.match_type)] }}</template>
          </p>
        </div>
      </div>
    </template>

    <div v-if="drawer.loading" class="gd-state"><p>加载中…</p></div>
    <div v-else-if="!detail && drawer.error" class="gd-state">
      <h3>加载失败</h3>
      <p>{{ drawer.error }}</p>
      <button v-if="drawer.groupId" type="button" class="m-btn m-btn-glass m-btn-sm" @click="store.openGroup(drawer.groupId)">重试</button>
    </div>
    <template v-else-if="detail">
      <p v-if="drawer.error" class="gd-alert" role="alert">刷新失败：{{ drawer.error }}</p>

      <template v-if="drawer.step === 'preview' && drawer.plan">
        <header class="gd-step-head">
          <h3>清理预览</h3>
          <p>确认前不会改动任何文件</p>
        </header>
        <CleanPlanPreview :files="versions" :plan="drawer.plan" :recommended-id="recommendedId" />
      </template>

      <template v-else>
        <VersionCompare
          :files="versions"
          :recommended-id="recommendedId"
          :selected="drawer.selected"
          :busy="busy"
          @keep="onKeep"
          @toggle="store.toggleSelect"
        />
        <p class="gd-note">默认保留质量分最高的版本，分数相同时保留体积更大的。悬停质量分可看各项得分。</p>

        <h4 class="gd-section">文件位置</h4>
        <ul class="gd-files">
          <li v-for="(f, i) in versions" :key="f.file_id" class="dedup-file-row" :data-file-id="f.file_id">
            <span class="file-index m-num" aria-hidden="true">{{ i + 1 }}</span>
            <div class="file-main">
              <div class="file-name-line">
                <LocationBadge v-bind="storageLocation(f)" />
                <span class="file-name">{{ f.title || f.name || f.path }}</span>
              </div>
              <div class="file-path" :title="f.path || ''">{{ f.path || '' }}</div>
            </div>
            <IconButton icon="copy" :size="15" aria-label="复制路径" title="复制路径" @click="onCopyPath(f.path || '')" />
          </li>
        </ul>
      </template>

      <p v-if="drawer.planError" class="gd-alert" role="alert">{{ drawer.planError }}</p>
    </template>
    <div v-else class="gd-state"><p>无数据</p></div>

    <template v-if="detail" #footer>
      <div v-if="drawer.step === 'preview' && drawer.plan" class="gd-foot">
        <button type="button" class="m-btn m-btn-ghost" :disabled="busy" @click="store.backToDetail()">返回</button>
        <span class="gd-sum">
          将释放 <b class="m-num">{{ formatBytes(counts.bytes) }}</b><template v-if="counts.skipped">，<span class="gd-skip">跳过 {{ counts.skipped }} 个</span></template>
        </span>
        <button type="button" class="m-btn m-btn-danger" :disabled="!counts.executable || busy" @click="onExecute">
          {{ drawer.planBusy ? '清理中…' : `清理 ${counts.executable} 个文件` }}
        </button>
      </div>
      <div v-else class="gd-foot">
        <span class="gd-sum">
          <template v-if="selectedIds.length">清理 <b class="m-num">{{ selectedIds.length }}</b> 个文件，释放 <b class="m-num">{{ formatBytes(selectedBytes) }}</b></template>
          <template v-else>没有勾选要清理的版本</template>
        </span>
        <button type="button" class="m-btn m-btn-primary" :disabled="!selectedIds.length || busy" @click="store.previewClean()">
          {{ drawer.planBusy ? '生成计划中…' : '预览清理…' }}
        </button>
      </div>
    </template>
  </Drawer>
</template>

<style scoped>
/* ===== 横幅：海报虚化背景 + 海报 + 片名 ===== */
.gd-hero {
  position: relative;
  display: flex;
  gap: 18px;
  padding: 24px 56px 20px 22px;
  overflow: hidden;
  isolation: isolate;
}
.gd-hero-bg {
  position: absolute;
  inset: -40px;
  z-index: -2;
  width: calc(100% + 80px);
  height: calc(100% + 80px);
  /* 全局 img 有 max-width: 100%，不解开右边会缺一条 */
  max-width: none;
  object-fit: cover;
  filter: blur(36px) saturate(1.15) brightness(0.55);
}
.gd-hero.has-bg::before {
  content: '';
  position: absolute;
  inset: 0;
  z-index: -1;
  background: linear-gradient(180deg, color-mix(in srgb, var(--bg) 15%, transparent), color-mix(in srgb, var(--bg) 88%, transparent));
}
:root[data-theme='light'] .gd-hero-bg {
  filter: blur(36px) saturate(1.2) brightness(1.15);
}
.gd-poster {
  width: 92px;
  box-shadow: 0 16px 36px -14px rgba(0, 0, 0, 0.75);
}
.gd-hero-text {
  min-width: 0;
  align-self: center;
}
.gd-hero-text h2 {
  font-size: 22px;
  font-weight: 600;
  line-height: 1.25;
  letter-spacing: -0.02em;
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.gd-year {
  margin-left: 8px;
  font-size: 0.72em;
  font-weight: 500;
  color: var(--m-text-2);
}
.gd-ep {
  margin-left: 8px;
  padding: 2px 7px;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  vertical-align: 3px;
  color: var(--m-text-2);
  background: var(--m-fill-3);
}
.gd-sub {
  margin-top: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.gd-sub i {
  margin: 0 6px;
  font-style: normal;
  opacity: 0.5;
}
/* 「共 86.3 GB」整段换行，不在数字和单位之间断开 */
.gd-sub span,
.gd-sum b,
.gd-skip {
  white-space: nowrap;
}
.gd-match {
  margin-top: 12px;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.gd-match :deep(svg) {
  flex-shrink: 0;
  margin-top: 2px;
}
.gd-match.is-warn {
  color: var(--state-warning);
}

/* ===== 正文 ===== */
.gd-state {
  padding: 40px 0;
  text-align: center;
  color: var(--m-text-3);
}
.gd-state h3 {
  margin-bottom: 6px;
  color: var(--m-text);
}
.gd-state .m-btn {
  margin-top: 12px;
}
.gd-alert {
  margin: 0 0 14px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--state-error);
  background: color-mix(in srgb, var(--state-error) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--state-error) 25%, transparent);
}
.gd-note {
  margin: 10px 2px 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.gd-section {
  margin: 22px 0 10px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--m-text-3);
}
.gd-step-head {
  margin-bottom: 14px;
}
.gd-step-head h3 {
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--m-text);
}
.gd-step-head p {
  margin-top: 2px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}

/* ===== 文件位置：完整路径可换行、可复制 ===== */
.gd-files {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.dedup-file-row {
  display: grid;
  /* minmax(0, 1fr)：栅格轨道默认 min-width:auto 会被长路径撑破抽屉 */
  grid-template-columns: 22px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  padding: 8px 6px 8px 10px;
  border-radius: var(--radius-md);
  background: var(--m-fill-1);
}
.dedup-file-row .file-index {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--m-text-3);
  text-align: center;
}
.dedup-file-row .file-main {
  min-width: 0;
}
.dedup-file-row .file-name-line {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.dedup-file-row .file-name {
  min-width: 0;
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--m-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.dedup-file-row .file-path {
  margin-top: 4px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: var(--fs-xs);
  line-height: 1.45;
  color: var(--m-text-2);
  overflow-wrap: anywhere;
  word-break: break-word;
}

/* ===== 粘底操作条 ===== */
.gd-foot {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
}
.gd-sum {
  flex: 1;
  min-width: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.gd-sum b {
  margin: 0 2px;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--m-text);
}

@media (max-width: 768px) {
  .gd-hero {
    gap: 14px;
    padding: 18px 52px 16px 22px;
  }
  .gd-poster {
    width: 72px;
  }
  .gd-hero-text h2 {
    font-size: var(--fs-lg);
  }
}
</style>
