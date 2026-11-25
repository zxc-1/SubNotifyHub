<script setup lang="ts">
// features/crawler/components/PosterDetailModal.vue —— 影院式详情弹层
// hero（2:3 封面 + 眉标 + 标题 + facts + CTA 同屏）→ 资料两栏 → 预览条 → 弱化页脚；
// 点封面或预览格在同一弹层里切到 16:9 查看器（Esc / 「返回详情」回来）。
// 封面一律走本地 cover 代理（detail.cover）：竖封由后端代理带 referer 下载，前端不直连站外原图（防盗链必 403）。
// 番号 / Emby / rank / externalMeta 由 BFF 透传，本组件只消费；投递必须携带当前选中的 article id。

import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import Icon from '@/components/Icon.vue'
import PosterGallery from './PosterGallery.vue'
import PosterImage from './PosterImage.vue'
import PosterInfoBody from './PosterInfoBody.vue'
import PosterDetailFooter from './PosterDetailFooter.vue'
import PosterSearchLinks from './PosterSearchLinks.vue'
import PosterVersionPicker from './PosterVersionPicker.vue'
import type { PosterDetail } from '../api'
import { canDeliver, deliverCtaLabel, displayTitle, primaryNumber, providerDisplayLabel } from '../utils'
import { safeExternalUrl, type SearchProvider } from '../searchProviders'
import { buildGalleryItems } from '../gallery'
import { candidateHasMagnet, candidateKey, defaultDeliveryCandidateId, deliveryCandidates } from '../candidates'
import { useToast } from '@/composables/useToast'

// 样片预览本地默认：不在设置弹窗暴露开关 / 音量。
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
  /** 默认投递目标展示名（115 / CloudDrive2）；空串时主按钮退回「投递」 */
  deliverTarget?: string
  /** 主按钮下的保存位置说明 */
  deliverNote?: string
  /** 墙上还有上一张 / 下一张（含跨页） */
  canPrev?: boolean
  canNext?: boolean
}
const props = withDefaults(defineProps<Props>(), {
  loading: false,
  deliverTarget: '',
  deliverNote: '',
  canPrev: false,
  canNext: false,
})

const emit = defineEmits<{
  close: []
  deliver: [requestedId: PosterDetail['id'], selectedArticleId: string]
  refresh: [id: PosterDetail['id']]
  step: [delta: -1 | 1]
}>()

const toast = useToast()
const root = ref<HTMLElement | null>(null)
// ---- 身份：番号眉标（收敛为一个干净主番号）/ 标题（剥离开头冗余番号）/ facts ----
const displayNumber = computed(() => primaryNumber(props.detail?.number))
const sectionText = computed(() => String(props.detail?.section ?? ''))
// BFF 在未补全时也带默认 provider；只有真取到资料（fresh / stale）才写来源
const providerLabel = computed(() => {
  const meta = props.detail?.externalMeta
  return meta?.status === 'fresh' || meta?.status === 'stale' ? providerDisplayLabel(meta.provider) : ''
})
const titleText = computed(() => {
  const raw = String(props.detail?.title ?? '')
  return displayTitle(raw, props.detail?.number) || raw
})
const coverSrc = computed(() => String(props.detail?.cover ?? ''))
// 氛围底只是装饰：封面取不到就不画，免得模糊层下面露出破图图标
const backdropFailed = ref(false)
watch(coverSrc, () => {
  backdropFailed.value = false
})

// facts 行：★ 评分 · 发行 · 时长。片商在资料栏、板块在页脚，不在这里重复。
const ratingText = computed(() => {
  const r = props.detail?.externalMeta?.rating
  return typeof r === 'number' ? String(r) : ''
})
const facts = computed<string[]>(() => {
  const e = props.detail?.externalMeta
  if (!e) return []
  return [e.releaseDate, e.runtime].map((v) => String(v ?? '').trim()).filter(Boolean)
})

// 番号 click-to-copy：复制归一后的主番号（与眉标一致），非安全上下文明确提示失败，不静默吞。
async function onCopyNumber(): Promise<void> {
  const num = displayNumber.value
  if (!num) return
  try {
    if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable')
    await navigator.clipboard.writeText(num)
    toast.success('已复制番号')
  } catch {
    toast.error('复制失败，请手动选择番号')
  }
}

// ---- 投递：默认选评分最佳且有磁力的候选；版本只在多于一个时出现 ----
const candidates = computed(() => deliveryCandidates(props.detail))
const selectedArticleId = ref('')
watch(
  [
    () => props.open,
    () => props.detail?.id,
    () => props.detail?.rank?.bestArticleId,
    () => props.detail?.rank?.candidates,
    () => props.detail?.magnet,
  ],
  ([open]) => {
    if (open) selectedArticleId.value = defaultDeliveryCandidateId(props.detail)
  },
  { immediate: true },
)
const selectedCandidate = computed(
  () => candidates.value.find((c) => candidateKey(c) === selectedArticleId.value) ?? null,
)
const missingMagnet = computed(
  () => Boolean(props.detail && canDeliver(props.detail) && !candidateHasMagnet(selectedCandidate.value)),
)
const deliverable = computed(
  () => Boolean(props.detail && canDeliver(props.detail) && candidateHasMagnet(selectedCandidate.value)),
)
const ctaText = computed(() =>
  props.detail ? deliverCtaLabel(props.detail, props.deliverTarget) : '投递',
)
// 说明行：缺磁力时给原因；可投递时写保存位置；已投递 / 投递中按钮不可点，不再显示。
const ctaNote = computed(() => {
  if (missingMagnet.value) return '当前条目及同番号候选没有可投递磁力'
  return props.detail && canDeliver(props.detail) ? props.deliverNote : ''
})
// 原帖链接渲染前复核：危险协议（javascript:/data: 等）返回空串，不渲染可点击 <a>。
const safeLink = computed(() => safeExternalUrl(props.detail?.link))

function onCandidateSelect(articleId: string): void {
  const candidate = candidates.value.find((c) => candidateKey(c) === articleId)
  if (candidateHasMagnet(candidate)) selectedArticleId.value = articleId
}
function onDeliver(): void {
  if (props.detail && selectedArticleId.value && deliverable.value) {
    emit('deliver', props.detail.id, selectedArticleId.value)
  }
}

// ---- 预览：本地 previewUrls + 第三方 previewUrls 合并去重；预览条与查看器共用一份条目 ----
// 站外预览图常有防盗链（不带帖子 referer 时 403 / CORP same-origin），加载失败的直接移出，不留黑格子。
const failedPreviews = ref(new Set<string>())
function onPreviewFailed(src: string): void {
  if (failedPreviews.value.has(src)) return
  failedPreviews.value = new Set(failedPreviews.value).add(src)
}
const previewUrls = computed(() => {
  const out: string[] = []
  const add = (value: unknown): void => {
    const url = safeExternalUrl(typeof value === 'string' ? value : '')
    if (url && !out.includes(url) && !failedPreviews.value.has(url)) out.push(url)
  }
  if (Array.isArray(props.detail?.previewUrls)) props.detail.previewUrls.forEach(add)
  if (Array.isArray(props.detail?.externalMeta?.previewUrls)) props.detail.externalMeta.previewUrls.forEach(add)
  return out
})
const sampleVideoSrc = computed(() =>
  DEFAULT_PREVIEW_VIDEO_SETTINGS.sampleVideoEnabled ? safeExternalUrl(props.detail?.externalMeta?.sampleVideoUrl) : '',
)
const viewerItems = computed(() =>
  buildGalleryItems({ cover: coverSrc.value, images: previewUrls.value, videoSrc: sampleVideoSrc.value, videoPoster: coverSrc.value }),
)
// 预览条不放封面：封面已在 hero 展示
const stripItems = computed(() => viewerItems.value.filter((it) => it.kind !== 'cover'))
const previewCount = computed(() => {
  const images = stripItems.value.filter((it) => it.kind === 'preview').length
  const hasVideo = stripItems.value.some((it) => it.kind === 'video')
  if (hasVideo) return images ? `样片 + ${images} 张` : '样片'
  return `${images} 张`
})
// ---- 查看器：同一弹层内切换。Esc 在 window 捕获阶段先回到详情，早于 useDialogA11y 的关闭监听 ----
const viewerIndex = ref<number | null>(null)
const viewerOpen = computed(() => viewerIndex.value !== null)

function focusIn(selector: string): void {
  const el = root.value?.querySelector<HTMLElement>(selector)
  if (!el) return
  try {
    el.focus({ preventScroll: true })
  } catch {
    el.focus()
  }
}
async function openViewerAt(index: number): Promise<void> {
  if (index < 0) return
  viewerIndex.value = index
  await nextTick()
  focusIn('[data-test="gallery-back"]')
}
function openViewerAtStrip(i: number): void {
  void openViewerAt(viewerItems.value.indexOf(stripItems.value[i]))
}
function openViewerAtCover(): void {
  void openViewerAt(viewerItems.value.findIndex((it) => it.kind === 'cover'))
}
async function closeViewer(): Promise<void> {
  viewerIndex.value = null
  await nextTick()
  focusIn('.poster-detail-poster')
}
function onViewerKeydown(e: KeyboardEvent): void {
  if (e.key !== 'Escape') return
  e.stopPropagation()
  e.preventDefault()
  void closeViewer()
}
watch(viewerOpen, (v) => {
  if (typeof window === 'undefined') return
  if (v) window.addEventListener('keydown', onViewerKeydown, true)
  else window.removeEventListener('keydown', onViewerKeydown, true)
})
// 换片或关闭弹层时回到详情视图，并清空失败记录
watch([() => props.open, () => props.detail?.id], () => {
  viewerIndex.value = null
  failedPreviews.value = new Set()
})
onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', onViewerKeydown, true)
    window.removeEventListener('keydown', onStepKeydown)
  }
})

// ---- 前后切换：← → 看墙上的上一张 / 下一张。查看器里方向键归图库，输入控件里归光标 ----
function step(delta: -1 | 1): void {
  if (delta < 0 ? !props.canPrev : !props.canNext) return
  emit('step', delta)
  root.value?.closest('.modal')?.scrollTo?.({ top: 0 })
}
function onStepKeydown(e: KeyboardEvent): void {
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
  if (viewerOpen.value || e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey)
    return
  const target = e.target as HTMLElement | null
  if (
    target?.closest?.(
      'input, textarea, select, [contenteditable="true"], [role="listbox"], [role="menu"]',
    )
  )
    return
  e.preventDefault()
  step(e.key === 'ArrowLeft' ? -1 : 1)
}
watch(
  () => props.open,
  (open) => {
    if (typeof window === 'undefined') return
    if (open) window.addEventListener('keydown', onStepKeydown)
    else window.removeEventListener('keydown', onStepKeydown)
  },
  { immediate: true },
)

function onClose(): void {
  emit('close')
}
</script>

<template>
  <Modal :open="open" id="posterModal" feature="crawler" max-width="960px" hide-header flush fit-content @close="onClose">
    <div ref="root" class="pd" :class="{ 'is-viewer': viewerOpen }">
      <!-- 氛围底：封面模糊放大，只铺 hero 区并向下渐隐成实底，保证正文可读 -->
      <div
        v-if="coverSrc && !viewerOpen && !backdropFailed"
        class="poster-detail-backdrop"
        aria-hidden="true"
      >
        <img :src="coverSrc" alt="" referrerpolicy="no-referrer" @error="backdropFailed = true" />
      </div>
      <div class="pd-actions">
        <template v-if="!viewerOpen && (canPrev || canNext)">
          <button
            class="pd-action"
            type="button"
            aria-label="上一张（←）"
            title="上一张（←）"
            data-test="poster-prev"
            :disabled="!canPrev"
            @click="step(-1)"
          >
            <Icon name="chevronLeft" :size="18" />
          </button>
          <button
            class="pd-action"
            type="button"
            aria-label="下一张（→）"
            title="下一张（→）"
            data-test="poster-next"
            :disabled="!canNext"
            @click="step(1)"
          >
            <Icon name="chevronRight" :size="18" />
          </button>
        </template>
        <button
          class="pd-action"
          type="button"
          aria-label="关闭"
          data-test="poster-close"
          @click="onClose"
        >
          <Icon name="x" :size="18" />
        </button>
      </div>

      <PosterGallery
        v-if="viewerOpen"
        :items="viewerItems"
        :start-index="viewerIndex ?? 0"
        :title="displayNumber || sectionText"
        :video-volume="DEFAULT_PREVIEW_VIDEO_SETTINGS.videoVolume"
        @back="closeViewer"
      />

      <template v-else>
        <section class="poster-detail-hero" :class="{ 'no-cover': !coverSrc }">
          <button v-if="coverSrc" type="button" class="poster-detail-poster" aria-label="查看大图" @click="openViewerAtCover">
            <PosterImage :src="coverSrc" alt="" :lazy="false" />
          </button>
          <div class="poster-detail-info">
            <div v-if="displayNumber || sectionText" class="poster-detail-kicker">
              <template v-if="displayNumber">
                <span data-test="poster-detail-number">{{ displayNumber }}</span>
                <span v-if="providerLabel" class="poster-detail-provider">{{ providerLabel }}</span>
                <button
                  type="button"
                  class="poster-copy-btn"
                  data-test="poster-copy-number"
                  aria-label="复制番号"
                  title="复制番号"
                  @click="onCopyNumber"
                >
                  <Icon name="copy" :size="14" />
                </button>
              </template>
              <span v-else class="poster-detail-kind">{{ sectionText }}</span>
            </div>
            <h2 class="poster-detail-title" :title="String(detail?.title ?? '')">{{ titleText }}</h2>
            <div v-if="ratingText || facts.length" class="poster-facts">
              <span v-if="ratingText" class="poster-facts-star">★ {{ ratingText }}</span>
              <span v-for="f in facts" :key="f">{{ f }}</span>
            </div>
            <div v-if="loading" class="poster-detail-loading">正在加载详情…</div>
            <div class="poster-cta-row">
              <button class="poster-cta" type="button" data-test="poster-deliver" :disabled="!deliverable" @click="onDeliver">
                <Icon name="export" :size="18" />
                {{ ctaText }}
              </button>
              <PosterVersionPicker
                v-if="candidates.length > 1"
                :candidates="candidates"
                :selected-id="selectedArticleId"
                @select="onCandidateSelect"
              />
              <a v-if="safeLink" class="poster-ghost" :href="safeLink" target="_blank" rel="noopener noreferrer">
                原帖 <Icon name="external" :size="14" />
              </a>
            </div>
            <div v-if="ctaNote" class="poster-cta-note" :class="{ 'is-warn': missingMagnet }">{{ ctaNote }}</div>
            <PosterSearchLinks :number="displayNumber" :title="String(detail?.title ?? '')" :providers="searchProviders" />
          </div>
        </section>

        <PosterInfoBody class="pd-body" :detail="detail" />

        <section v-if="stripItems.length" class="poster-previews" aria-label="预览">
          <div class="poster-cap-row"><span>预览</span><span>{{ previewCount }}</span></div>
          <div class="poster-preview-strip">
            <button
              v-for="(item, i) in stripItems"
              :key="item.type + item.src"
              type="button"
              class="poster-preview-thumb"
              :aria-label="item.kind === 'video' ? '播放样片' : `查看预览 ${i + 1}`"
              @click="openViewerAtStrip(i)"
            >
              <PosterImage
                :src="item.type === 'video' ? (item.poster ?? '') : item.src"
                alt=""
                @failed="item.kind === 'preview' && onPreviewFailed(item.src)"
              />
              <template v-if="item.kind === 'video'">
                <span class="poster-preview-play" aria-hidden="true"><span><Icon name="play" :size="14" /></span></span>
                <span class="poster-preview-badge">样片</span>
              </template>
            </button>
          </div>
        </section>

        <PosterDetailFooter class="pd-foot" :detail="detail" @refresh="emit('refresh', $event)" />
      </template>
    </div>
  </Modal>
</template>

<style>
/* 详情外壳：比通用 Modal 更深的底、更大的圆角与投影。按 #posterModal 限定，不影响其它弹窗。
   --pd-sheet 供 scoped 段的渐隐遮罩取同一底色。 */
#posterModal.modal-overlay {
  padding: 24px;
  background: rgba(5, 6, 8, 0.64);
  backdrop-filter: blur(14px) saturate(1.1);
  -webkit-backdrop-filter: blur(14px) saturate(1.1);
}
:root[data-theme='light'] #posterModal.modal-overlay {
  background: rgba(238, 241, 245, 0.62);
}
#posterModal > .modal {
  --pd-sheet: #141519;
  border: 0;
  border-radius: 20px;
  background: var(--pd-sheet);
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.08),
    0 40px 120px -20px rgba(0, 0, 0, 0.85);
}
:root[data-theme='light'] #posterModal > .modal {
  --pd-sheet: #fbfbfd;
  box-shadow:
    0 0 0 1px rgba(15, 23, 42, 0.08),
    0 40px 100px -30px rgba(15, 23, 42, 0.35);
}
@media (max-width: 767px) {
  #posterModal.modal-overlay {
    padding: 0;
    align-items: flex-end;
  }
  #posterModal > .modal {
    max-height: 94dvh;
    border-radius: 18px 18px 0 0;
  }
}
@media (prefers-reduced-transparency: reduce) {
  #posterModal.modal-overlay {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
    background: rgba(5, 6, 8, 0.9);
  }
}
</style>

<style scoped>
.pd {
  position: relative;
  --pd-cta-bg: #f5f5f7;
  --pd-cta-fg: #0d0e12;
}
:root[data-theme='light'] .pd {
  --pd-cta-bg: #0f172a;
  --pd-cta-fg: #f5f5f7;
}
.poster-detail-backdrop {
  position: absolute;
  inset: 0 0 auto 0;
  height: 380px;
  overflow: hidden;
  pointer-events: none;
}
.poster-detail-backdrop img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: blur(48px) saturate(1.3);
  transform: scale(1.25);
  opacity: 0.5;
}
.poster-detail-backdrop::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, color-mix(in srgb, var(--pd-sheet) 25%, transparent), var(--pd-sheet) 96%);
}
:root[data-theme='light'] .poster-detail-backdrop img {
  opacity: 0.32;
}
.pd-actions {
  position: absolute;
  top: 16px;
  right: 16px;
  z-index: 3;
  display: flex;
  gap: 6px;
}
.pd-action {
  width: 34px;
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  color: var(--text);
  background: rgba(128, 128, 128, 0.18);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  transition:
    background var(--motion-fast) var(--easing),
    opacity var(--motion-fast) var(--easing);
}
.pd-action:hover:not(:disabled) {
  background: rgba(128, 128, 128, 0.3);
}
.pd-action:disabled {
  opacity: 0.35;
  cursor: default;
}
/* hero：封面与身份底对齐，CTA 在首屏内 */
.poster-detail-hero {
  position: relative;
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
  gap: 32px;
  align-items: end;
  padding: 36px 40px 30px;
}
.poster-detail-hero.no-cover {
  grid-template-columns: minmax(0, 1fr);
  padding-top: 56px;
}
.poster-detail-poster {
  display: block;
  width: 100%;
  aspect-ratio: 2 / 3;
  padding: 0;
  border-radius: 12px;
  overflow: hidden;
  cursor: zoom-in;
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.1),
    0 28px 60px -18px rgba(0, 0, 0, 0.8);
}
.poster-detail-poster :deep(.poster-image) {
  background: transparent;
}
.poster-detail-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-bottom: 2px;
}
.poster-detail-kicker {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-right: 124px;
  font-size: var(--fs-md);
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--text);
}
.poster-detail-kind {
  font-weight: 500;
  letter-spacing: 0;
  color: var(--muted);
}
.poster-detail-provider {
  height: 20px;
  padding: 0 7px;
  display: inline-flex;
  align-items: center;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0;
  color: var(--muted);
  box-shadow: inset 0 0 0 1px var(--border-strong);
}
.poster-copy-btn {
  width: 26px;
  height: 26px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 7px;
  color: var(--text-faint);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.poster-copy-btn:hover {
  color: var(--text);
  background: var(--surface-2);
}
.poster-detail-title {
  font-size: 26px;
  line-height: 1.3;
  font-weight: 650;
  letter-spacing: -0.015em;
  color: var(--text-strong);
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.poster-facts {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 0;
  font-size: var(--fs-base);
  color: var(--muted);
}
.poster-facts > span + span::before {
  content: '·';
  margin: 0 9px;
  color: var(--text-faint);
}
.poster-facts-star {
  font-weight: 600;
  color: #fbbf24;
}
:root[data-theme='light'] .poster-facts-star {
  color: #b45309;
}
.poster-detail-loading {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.poster-cta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
}
/* 主 CTA 反白实心（媒体类应用惯例）：与幽灵态次按钮拉开主次 */
.poster-cta {
  height: 44px;
  padding: 0 22px 0 18px;
  display: inline-flex;
  align-items: center;
  gap: 9px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-md);
  font-weight: 650;
  white-space: nowrap;
  color: var(--pd-cta-fg);
  background: var(--pd-cta-bg);
  transition:
    transform var(--motion-fast) var(--easing),
    opacity var(--motion-fast) var(--easing);
}
.poster-cta:hover:not(:disabled) {
  transform: translateY(-1px);
}
.poster-cta:disabled {
  opacity: 0.32;
  cursor: not-allowed;
}
.poster-ghost {
  height: 44px;
  padding: 0 16px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  font-weight: 600;
  white-space: nowrap;
  color: var(--text);
  text-decoration: none;
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
  transition: background var(--motion-fast) var(--easing);
}
.poster-ghost:hover {
  background: var(--surface-3);
}
.poster-cta-note {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.poster-cta-note.is-warn {
  color: var(--state-warning);
}
/* 资料两栏与页脚：子组件根上的类，经父级 scoped 选择器统一缩进 */
.pd > .pd-body {
  position: relative;
  padding: 26px 40px 4px;
  border-top: 1px solid var(--divider);
}
.pd > .pd-foot {
  position: relative;
  margin: 26px 40px 0;
  padding-bottom: 24px;
}
.poster-previews {
  position: relative;
  padding: 26px 40px 0;
}
.poster-cap-row {
  display: flex;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--text-faint);
}
.poster-preview-strip {
  display: flex;
  gap: 10px;
  overflow-x: auto;
  scrollbar-width: none;
  padding-bottom: 2px;
}
.poster-preview-strip::-webkit-scrollbar {
  display: none;
}
.poster-preview-thumb {
  position: relative;
  flex: none;
  width: 196px;
  aspect-ratio: 16 / 9;
  padding: 0;
  border-radius: 9px;
  overflow: hidden;
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
}
.poster-preview-thumb :deep(img) {
  transition: transform 400ms var(--easing);
}
.poster-preview-thumb:hover :deep(img) {
  transform: scale(1.05);
}
.poster-preview-play {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: rgba(0, 0, 0, 0.28);
}
.poster-preview-play > span {
  width: 40px;
  height: 40px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: rgba(10, 10, 12, 0.55);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.2);
}
.poster-preview-badge {
  position: absolute;
  left: 8px;
  bottom: 8px;
  padding: 2px 7px;
  border-radius: 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: #fff;
  background: rgba(10, 10, 12, 0.6);
}
@media (prefers-reduced-transparency: reduce) {
  .pd-action,
  .poster-preview-play > span {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
  }
  .poster-detail-backdrop {
    display: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .poster-detail-backdrop img {
    transform: none;
  }
}
/* 窄屏：底部抽屉；封面 + 身份并排，CTA 与说明通栏（info 摊平进 hero 网格） */
@media (max-width: 767px) {
  .poster-detail-hero {
    grid-template-columns: 104px minmax(0, 1fr);
    column-gap: 16px;
    row-gap: 8px;
    align-items: start;
    padding: 26px 18px 18px;
  }
  .poster-detail-hero.no-cover {
    grid-template-columns: minmax(0, 1fr);
    padding-top: 52px;
  }
  .poster-detail-hero:not(.no-cover) .poster-detail-poster {
    grid-row: 1 / span 4;
  }
  .poster-detail-hero:not(.no-cover) .poster-detail-info {
    display: contents;
  }
  .poster-detail-hero:not(.no-cover) .poster-detail-kicker,
  .poster-detail-hero:not(.no-cover) .poster-detail-title,
  .poster-detail-hero:not(.no-cover) .poster-facts,
  .poster-detail-hero:not(.no-cover) .poster-detail-loading {
    grid-column: 2;
  }
  .poster-detail-hero:not(.no-cover) .poster-cta-row,
  .poster-detail-hero:not(.no-cover) .poster-cta-note,
  .poster-detail-hero:not(.no-cover) .poster-search-links {
    grid-column: 1 / -1;
  }
  .poster-detail-title {
    font-size: 18px;
  }
  .poster-cta-row {
    margin-top: 10px;
  }
  .poster-cta {
    flex: 1 1 100%;
    justify-content: center;
  }
  .poster-cta-row > .pvp,
  .poster-cta-row > .poster-ghost {
    flex: 1 1 0;
    justify-content: center;
  }
  .pd > .pd-body {
    padding: 20px 18px 0;
  }
  .poster-previews {
    padding: 22px 18px 0;
  }
  .pd > .pd-foot {
    margin: 22px 18px 0;
  }
  .poster-preview-thumb {
    width: 168px;
  }
}
</style>
