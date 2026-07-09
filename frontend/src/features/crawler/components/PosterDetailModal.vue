<script setup lang="ts">
// features/crawler/components/PosterDetailModal.vue —— 详情弹层：单部影片双列完整视图
// 左列视觉（主封面 + 预览图画廊），右列影片资料 + rank，底部动作区（原帖 + 投递这部片）。
// 投递与卡片快投钮并存；批量/跨片动作不进详情页。番号/Emby/rank 由 BFF 透传，本组件只消费。

import { computed } from 'vue'
import Modal from '@/components/Modal.vue'
import PosterImage from './PosterImage.vue'
import PosterGallery from './PosterGallery.vue'
import PosterPreviewVideo from './PosterPreviewVideo.vue'
import PosterMetaList from './PosterMetaList.vue'
import type { PosterDetail } from '../api'
import { canDeliver, deliverLabel } from '../utils'
import { safeExternalUrl, type SearchProvider } from '../searchProviders'
import { useToast } from '@/composables/useToast'

// P1-A 样片预览本地默认：本轮不在设置弹窗暴露开关/音量，仅用本地常量。
const DEFAULT_PREVIEW_VIDEO_SETTINGS = {
  sampleVideoEnabled: true,
  videoVolume: 0.2,
} as const

interface Props {
  open: boolean
  detail: PosterDetail | null
  loading?: boolean
  // 外部搜索 provider：由页面从 store 透传；undefined 时下游回退默认，空数组视为显式清空。
  searchProviders?: SearchProvider[]
}
const props = withDefaults(defineProps<Props>(), { loading: false })

const emit = defineEmits<{
  close: []
  deliver: [id: PosterDetail['id']]
  refresh: [id: PosterDetail['id']]
}>()

const toast = useToast()

// 番号 click-to-copy：走 navigator.clipboard（同 FieldSecret 模式），非安全上下文明确提示失败，不静默吞。
async function onCopyNumber(): Promise<void> {
  const num = String(props.detail?.number ?? '').trim()
  if (!num) return
  try {
    if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable')
    await navigator.clipboard.writeText(num)
    toast.success('已复制番号')
  } catch {
    toast.error('复制失败，请手动选择番号')
  }
}

const previewUrls = computed(() => {
  const out: string[] = []
  const add = (value: unknown): void => {
    const url = safeExternalUrl(typeof value === 'string' ? value : '')
    if (url && !out.includes(url)) out.push(url)
  }
  if (Array.isArray(props.detail?.previewUrls)) props.detail.previewUrls.forEach(add)
  if (Array.isArray(props.detail?.externalMeta?.previewUrls)) {
    props.detail.externalMeta.previewUrls.forEach(add)
  }
  return out
})
// 详情封面统一走本地 cover 代理（detail.cover）：竖封（externalMeta.coverUrl，如 JavDB）
// 由后端代理透明返回——JavDB 等站外原图有防盗链，前端直连必 403，必须服务端带 referer 下载。
// 代理内部按番号优先竖封、失败回退横图，前端无需感知竖/横差异。
const coverSrc = computed(() => String(props.detail?.cover ?? ''))
// 样片是否可放入画廊首格：仅当 URL 通过 safe 复核且预览开关开启；否则不提供 lead 插槽，
// 避免画廊网格留一个空的首格。
const hasSampleVideo = computed(
  () =>
    DEFAULT_PREVIEW_VIDEO_SETTINGS.sampleVideoEnabled &&
    !!safeExternalUrl(props.detail?.externalMeta?.sampleVideoUrl),
)
const deliverable = computed(() => (props.detail ? canDeliver(props.detail) : false))
const deliverText = computed(() => (props.detail ? deliverLabel(props.detail) : '一键投递'))
// 原帖链接渲染前复核：危险协议（javascript:/data: 等）返回空串，不渲染可点击 <a>。
const safeLink = computed(() => safeExternalUrl(props.detail?.link))

function onDeliver(): void {
  if (props.detail) emit('deliver', props.detail.id)
}
function onClose(): void {
  emit('close')
}
</script>

<template>
  <Modal
    :open="open"
    id="posterModal"
    feature="crawler"
    max-width="960px"
    hide-header
    flush
    @close="onClose"
  >
    <button
      class="modal-close poster-modal-close"
      type="button"
      aria-label="关闭"
      data-test="poster-close"
      @click="onClose"
    >
      ×
    </button>

    <!-- 顶部身份区（跨两列）：番号唯一展示处 + click-to-copy；Emby 归右列本地状态行 -->
    <div class="poster-detail-head">
      <div class="poster-detail-identity">
        <span class="poster-detail-number" data-test="poster-detail-number">
          {{ detail?.number || '番号未知' }}
        </span>
        <button
          v-if="detail?.number"
          type="button"
          class="poster-copy-btn"
          data-test="poster-copy-number"
          aria-label="复制番号"
          @click="onCopyNumber"
        >
          复制
        </button>
      </div>
      <h2 class="poster-detail-title">{{ detail?.title }}</h2>
    </div>

    <div class="poster-detail-body">
      <!-- 左列：视觉 -->
      <div class="poster-detail-visual">
        <div class="poster-detail-cover">
          <PosterImage v-if="detail" :src="coverSrc" :alt="detail.title" />
        </div>
        <PosterGallery :images="previewUrls">
          <template v-if="hasSampleVideo" #lead>
            <PosterPreviewVideo
              :src="detail?.externalMeta?.sampleVideoUrl"
              :poster="detail?.cover"
              :enabled="DEFAULT_PREVIEW_VIDEO_SETTINGS.sampleVideoEnabled"
              :volume="DEFAULT_PREVIEW_VIDEO_SETTINGS.videoVolume"
            />
          </template>
        </PosterGallery>
      </div>

      <!-- 右列：影片资料 + rank -->
      <div class="poster-detail-info">
        <PosterMetaList
          :detail="detail"
          :search-providers="searchProviders"
          @refresh="emit('refresh', $event)"
        />
        <div v-if="loading && !detail?.desc" class="poster-detail-loading">加载详情中…</div>
      </div>
    </div>

    <!-- 底部动作区（跨两列） -->
    <div class="poster-detail-actions">
      <a
        v-if="safeLink"
        class="btn btn-secondary"
        :href="safeLink"
        target="_blank"
        rel="noopener noreferrer"
      >
        原帖
      </a>
      <button
        class="btn btn-primary"
        type="button"
        data-test="poster-deliver"
        :disabled="!deliverable"
        @click="onDeliver"
      >
        {{ deliverText }}
      </button>
    </div>
  </Modal>
</template>

<style scoped>
.poster-detail-head {
  padding: 20px 24px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.poster-detail-identity {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.poster-detail-number {
  font-family: 'SF Mono', ui-monospace, monospace;
  font-weight: 700;
  font-size: var(--fs-md);
  color: var(--text);
}
.poster-copy-btn {
  padding: 2px 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-pill, 999px);
  background: rgba(255, 255, 255, 0.06);
  color: var(--text);
  font-size: var(--fs-xs);
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}
.poster-copy-btn:hover {
  background: rgba(255, 255, 255, 0.12);
}
.poster-detail-title {
  font-size: 20px;
  font-weight: 600;
  line-height: 1.35;
  color: var(--text);
}
.poster-detail-body {
  display: grid;
  grid-template-columns: 360px 1fr;
  gap: 24px;
  padding: 0 24px;
  align-items: start;
}
.poster-detail-visual {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.poster-detail-cover {
  background: #000;
  overflow: hidden;
  aspect-ratio: 2 / 3;
  border-radius: var(--radius-md, 8px);
  box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45);
}
.poster-detail-info {
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow-y: auto;
}
.poster-detail-loading {
  font-size: var(--fs-base);
  color: var(--muted);
}
.poster-detail-actions {
  margin-top: 12px;
  padding: 16px 24px 20px;
  display: flex;
  gap: 10px;
  position: sticky;
  bottom: 0;
  background: linear-gradient(to top, var(--glass-bg-strong) 70%, transparent);
}
.poster-detail-actions .btn {
  flex: 1;
}
.poster-modal-close {
  position: absolute;
  top: 12px;
  right: 12px;
  z-index: 4;
}
@media (max-width: 640px) {
  .poster-detail-body {
    grid-template-columns: 1fr;
  }
}
</style>
