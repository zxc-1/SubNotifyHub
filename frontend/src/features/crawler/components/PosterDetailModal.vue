<script setup lang="ts">
// features/crawler/components/PosterDetailModal.vue —— 影院式详情弹层
// 顶部一整条「舞台」（封面虚化 + 强调色光晕），2:3 封面压在舞台下沿，旁边是眉标 / 标题 / facts；
// 下面两栏：左边资料 + 预览拼贴，右边浮在舞台上的玻璃操作面板（投递 / 版本 / 原帖 / 搜索 / 出处与入库状态），滚动时吸住。
// 窄屏单栏：身份 → 操作面板 → 资料 → 预览，主按钮留在首屏。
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
const contentKey = computed(() => String(props.detail?.id ?? ''))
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
// 拼贴最多 9 格，多出来的在最后一格标 +N（点它从那一张进查看器，查看器里能翻全部）
const PREVIEW_CAP = 9
const visibleStrip = computed(() => stripItems.value.slice(0, PREVIEW_CAP))
const moreCount = computed(() => Math.max(0, stripItems.value.length - PREVIEW_CAP))
// 宽屏 6 列网格：3 格以上时第一格做 2×2 主图，后面每行 3 格；末行不满时拉宽补齐，不留空洞。
// feature = 主图，w3 = 半行，w6 = 整行（压成宽幅）；默认占 2 列。
const mosaic = computed<string[]>(() => {
  const n = visibleStrip.value.length
  if (n === 1) return ['w6']
  if (n === 2) return ['w3', 'w3']
  const out = Array.from({ length: n }, (_, i): string => (i === 0 ? 'feature' : ''))
  const rest = (n - 3) % 3
  if (rest === 1) out[n - 1] = 'w6'
  if (rest === 2) out[n - 1] = out[n - 2] = 'w3'
  return out
})
function thumbLabel(item: { kind: string }, i: number): string {
  if (item.kind === 'video') return '播放样片'
  const more = i === visibleStrip.value.length - 1 && moreCount.value > 0 ? `，还有 ${moreCount.value} 张` : ''
  return `查看预览 ${i + 1}${more}`
}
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
  // 滚动的是 Modal 的 .modal-body（.modal 本身 overflow: hidden）
  root.value?.closest('.modal-body')?.scrollTo?.({ top: 0 })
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
  <Modal :open="open" id="posterModal" feature="crawler" max-width="1080px" hide-header flush fit-content @close="onClose">
    <div ref="root" class="pd" :class="{ 'is-viewer': viewerOpen }">
      <!-- 舞台：封面虚化成一整条影院背景带 + 强调色光晕，向下渐隐成实底；没封面时只剩光晕 -->
      <div v-if="!viewerOpen" class="pd-stage" aria-hidden="true">
        <div v-if="coverSrc && !backdropFailed" :key="coverSrc" class="poster-detail-backdrop">
          <img :src="coverSrc" alt="" referrerpolicy="no-referrer" @error="backdropFailed = true" />
        </div>
        <span class="pd-stage-aura"></span>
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

      <!-- 换片时整块按 id 重新挂载，带一次淡入；同一部片的详情补全（卡片数据 → 完整详情）id 不变，不会闪 -->
      <div v-else :key="contentKey" class="pd-layout" :class="{ 'no-cover': !coverSrc }">
        <div class="pd-main">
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
                <span v-for="f in facts" :key="f" class="poster-facts-item">{{ f }}</span>
              </div>
              <div v-if="loading" class="poster-detail-loading">正在加载详情…</div>
            </div>
          </section>

          <PosterInfoBody class="pd-body" :detail="detail" />

          <section v-if="stripItems.length" class="poster-previews" aria-label="预览">
            <div class="poster-cap-row"><span>预览</span><span>{{ previewCount }}</span></div>
            <div class="poster-preview-strip">
              <button
                v-for="(item, i) in visibleStrip"
                :key="item.type + item.src"
                type="button"
                class="poster-preview-thumb"
                :class="mosaic[i]"
                :aria-label="thumbLabel(item, i)"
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
                <span v-if="i === visibleStrip.length - 1 && moreCount > 0" class="poster-preview-more" aria-hidden="true">+{{ moreCount }}</span>
              </button>
            </div>
          </section>
        </div>

        <!-- 操作面板：浮在舞台上的玻璃卡，滚动时吸住；投递相关的一切都在这里 -->
        <aside class="pd-rail" aria-label="投递与出处">
          <button class="poster-cta" type="button" data-test="poster-deliver" :disabled="!deliverable" @click="onDeliver">
            <Icon name="export" :size="18" />
            {{ ctaText }}
          </button>
          <div v-if="ctaNote" class="poster-cta-note" :class="{ 'is-warn': missingMagnet }">{{ ctaNote }}</div>
          <div v-if="candidates.length > 1 || safeLink" class="pd-rail-row">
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
          <PosterSearchLinks :number="displayNumber" :title="String(detail?.title ?? '')" :providers="searchProviders" />
          <PosterDetailFooter class="pd-foot" stacked :detail="detail" @refresh="emit('refresh', $event)" />
        </aside>
      </div>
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
  isolation: isolate;
}

/* ---- 舞台：一整条影院背景带，向下渐隐成实底 ---- */
.pd-stage {
  position: absolute;
  inset: 0 0 auto 0;
  z-index: -1;
  height: 340px;
  overflow: hidden;
  pointer-events: none;
}
.poster-detail-backdrop {
  position: absolute;
  inset: 0;
}
.poster-detail-backdrop img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: blur(42px) saturate(1.5);
  transform: scale(1.3);
  opacity: 0.72;
  animation: pd-stage-in 900ms var(--easing-out) both;
}
@keyframes pd-stage-in {
  from {
    opacity: 0;
    transform: scale(1.45);
  }
}
/* 强调色光晕：有封面时叠在虚化层上提亮左上，没封面时就是整条舞台 */
.pd-stage-aura {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(55% 85% at 14% 0%, color-mix(in srgb, var(--accent) 34%, transparent), transparent 70%),
    radial-gradient(45% 70% at 88% 6%, color-mix(in srgb, var(--accent-2) 22%, transparent), transparent 72%);
  mix-blend-mode: screen;
  opacity: 0.55;
}
.poster-detail-backdrop + .pd-stage-aura {
  opacity: 0.3;
}
/* 没封面：色晕就是整条舞台，调亮 */
.pd-stage-aura:first-child {
  background:
    radial-gradient(60% 95% at 12% 0%, color-mix(in srgb, var(--accent) 42%, transparent), transparent 72%),
    radial-gradient(50% 80% at 86% 0%, color-mix(in srgb, var(--accent-2) 30%, transparent), transparent 74%);
  mix-blend-mode: normal;
  opacity: 0.7;
}
.pd-stage::after {
  content: '';
  position: absolute;
  inset: 0;
  background:
    linear-gradient(180deg, color-mix(in srgb, var(--pd-sheet) 18%, transparent) 0%, transparent 28%),
    linear-gradient(180deg, transparent 30%, color-mix(in srgb, var(--pd-sheet) 72%, transparent) 70%, var(--pd-sheet) 100%);
}
:root[data-theme='light'] .poster-detail-backdrop img {
  opacity: 0.42;
}
:root[data-theme='light'] .pd-stage-aura {
  mix-blend-mode: normal;
  opacity: 0.4;
}

/* ---- 右上角：上一张 / 下一张 / 关闭 ---- */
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

/* ---- 两栏：左资料，右操作面板（浮在舞台上，滚动吸住） ---- */
.pd-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  column-gap: 36px;
  align-items: start;
  padding: 150px 40px 36px;
  animation: pd-content-in 420ms var(--easing-out) both;
}
.pd-layout.no-cover {
  padding-top: 112px;
}
@keyframes pd-content-in {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
}
.pd-main {
  min-width: 0;
}

/* hero：封面压在舞台下沿，身份信息和封面底对齐 */
.poster-detail-hero {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr);
  gap: 28px;
  align-items: end;
}
.poster-detail-hero.no-cover {
  grid-template-columns: minmax(0, 1fr);
}
.poster-detail-poster {
  display: block;
  width: 100%;
  aspect-ratio: 2 / 3;
  padding: 0;
  border-radius: 14px;
  overflow: hidden;
  cursor: zoom-in;
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.12),
    0 34px 70px -24px rgba(0, 0, 0, 0.85),
    0 0 60px -30px var(--accent-glow);
  transition: transform var(--motion) var(--easing-out);
}
.poster-detail-poster:hover {
  transform: translateY(-3px);
}
.poster-detail-poster :deep(.poster-image) {
  background: transparent;
}
:root[data-theme='light'] .poster-detail-poster {
  box-shadow:
    0 0 0 1px rgba(15, 23, 42, 0.08),
    0 30px 60px -28px rgba(15, 23, 42, 0.45);
}
.poster-detail-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-bottom: 4px;
}
.poster-detail-kicker {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-md);
  font-weight: 700;
  letter-spacing: 0.06em;
  font-variant-numeric: tabular-nums;
  color: var(--text-strong);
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
  font-size: 30px;
  line-height: 1.25;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text-strong);
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
/* 只用间距分隔：换行后行首不会挂一个孤零零的「·」 */
.poster-facts {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 16px;
  font-size: var(--fs-base);
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}
/* 评分做成发光小胶囊，日期 / 时长跟在后面 */
.poster-facts-star {
  height: 24px;
  margin-right: -4px;
  padding: 0 9px;
  display: inline-flex;
  align-items: center;
  border-radius: var(--radius-pill);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #fbbf24;
  background: rgba(251, 191, 36, 0.12);
  box-shadow:
    inset 0 0 0 1px rgba(251, 191, 36, 0.28),
    0 0 18px -6px rgba(251, 191, 36, 0.55);
}
:root[data-theme='light'] .poster-facts-star {
  color: #b45309;
  background: rgba(217, 119, 6, 0.1);
  box-shadow: inset 0 0 0 1px rgba(217, 119, 6, 0.25);
}
.poster-detail-loading {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}

/* 资料与预览：靠留白分段，不画通栏分隔线 */
.pd-main > .pd-body {
  margin-top: 34px;
}
.poster-previews {
  margin-top: 30px;
}
.poster-cap-row {
  display: flex;
  justify-content: space-between;
  margin-bottom: 10px;
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--text-faint);
}
/* 预览拼贴：6 列网格，主图 2×2，末行不满时拉宽补齐 */
.poster-preview-strip {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 10px;
}
.poster-preview-thumb {
  position: relative;
  grid-column: span 2;
  aspect-ratio: 16 / 9;
  padding: 0;
  border-radius: 11px;
  overflow: hidden;
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
}
.poster-preview-thumb.feature {
  grid-column: span 4;
  grid-row: span 2;
  aspect-ratio: auto;
}
.poster-preview-thumb.w3 {
  grid-column: span 3;
}
.poster-preview-thumb.w6 {
  grid-column: span 6;
  aspect-ratio: 21 / 9;
}
.poster-preview-thumb :deep(img) {
  transition: transform 500ms var(--easing-out);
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
  width: 44px;
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: rgba(10, 10, 12, 0.55);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.2);
}
.poster-preview-thumb.feature .poster-preview-play > span {
  width: 58px;
  height: 58px;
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
.poster-preview-more {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #fff;
  background: rgba(8, 9, 12, 0.55);
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}

/* ---- 操作面板：玻璃卡 + 强调色发丝边，主按钮带光 ---- */
.pd-rail {
  position: sticky;
  top: 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 18px;
  border-radius: 20px;
  background: color-mix(in srgb, var(--pd-sheet) 58%, transparent);
  backdrop-filter: blur(26px) saturate(1.5);
  -webkit-backdrop-filter: blur(26px) saturate(1.5);
  box-shadow:
    inset 0 0 0 1px rgba(255, 255, 255, 0.07),
    0 30px 70px -34px rgba(0, 0, 0, 0.85);
}
.pd-rail::before {
  content: '';
  position: absolute;
  inset: 0;
  padding: 1px;
  border-radius: inherit;
  background: linear-gradient(
    160deg,
    color-mix(in srgb, var(--accent) 60%, transparent),
    transparent 38%,
    transparent 72%,
    rgba(255, 255, 255, 0.14)
  );
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
  pointer-events: none;
}
:root[data-theme='light'] .pd-rail {
  background: color-mix(in srgb, #fff 72%, transparent);
  box-shadow:
    inset 0 0 0 1px rgba(15, 23, 42, 0.07),
    0 30px 60px -36px rgba(15, 23, 42, 0.4);
}
.poster-cta {
  width: 100%;
  height: 50px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 9px;
  border-radius: 14px;
  font-size: var(--fs-md);
  font-weight: 700;
  white-space: nowrap;
  color: #fff;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.28),
    0 16px 34px -14px var(--accent-glow),
    0 0 0 1px color-mix(in srgb, var(--accent) 40%, transparent);
  transition:
    transform var(--motion-fast) var(--easing),
    box-shadow var(--motion) var(--easing),
    filter var(--motion-fast) var(--easing);
}
.poster-cta:hover:not(:disabled) {
  transform: translateY(-1px);
  filter: brightness(1.06);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.32),
    0 22px 44px -14px var(--accent-glow),
    0 0 0 1px color-mix(in srgb, var(--accent) 55%, transparent);
}
.poster-cta:disabled {
  color: var(--text-faint);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
  cursor: not-allowed;
}
.poster-cta-note {
  margin-top: -4px;
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--text-faint);
}
.poster-cta-note.is-warn {
  color: var(--state-warning);
}
/* 版本 / 原帖：宽屏各占一行（版本按钮要写「1080P · 2 个版本」，半宽放不下）；窄屏并排 */
.pd-rail-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pd-rail-row > * {
  min-width: 0;
}
.pd-rail-row :deep(.pvp-toggle) {
  width: 100%;
  height: 42px;
  justify-content: center;
  padding: 0 12px;
}
/* 面板在弹层右侧，版本列表向左展开，不被弹层右边缘裁掉 */
.pd-rail-row :deep(.pvp-pop) {
  left: auto;
  right: 0;
}
.poster-ghost {
  height: 42px;
  padding: 0 14px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  border-radius: 12px;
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
.pd-rail > .pd-foot {
  margin-top: 4px;
  padding-top: 14px;
  border-top: 1px solid var(--divider);
}

@media (prefers-reduced-transparency: reduce) {
  .pd-action,
  .pd-rail,
  .poster-preview-play > span,
  .poster-preview-more {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
  }
  .pd-rail {
    background: var(--pd-sheet);
  }
  .poster-detail-backdrop {
    display: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .poster-detail-backdrop img,
  .pd-layout {
    animation: none;
  }
  .poster-detail-backdrop img {
    transform: none;
  }
}
/* 中等宽度：面板窄一点，封面小一点 */
@media (max-width: 1023px) {
  .pd-layout {
    grid-template-columns: minmax(0, 1fr) 260px;
    column-gap: 28px;
    padding-left: 28px;
    padding-right: 28px;
  }
  .poster-detail-hero {
    grid-template-columns: 168px minmax(0, 1fr);
    gap: 22px;
  }
  .poster-detail-title {
    font-size: 24px;
  }
}
/* 窄屏：底部抽屉，单栏。身份 → 操作面板 → 资料 → 预览（display: contents 摊平左栏，让面板插到身份后面） */
@media (max-width: 767px) {
  .pd-stage {
    height: 220px;
  }
  .pd-layout {
    grid-template-columns: minmax(0, 1fr);
    row-gap: 18px;
    padding: 92px 18px 24px;
  }
  .pd-layout.no-cover {
    padding-top: 72px;
  }
  .pd-main {
    display: contents;
  }
  .poster-detail-hero {
    order: 1;
    grid-template-columns: 108px minmax(0, 1fr);
    gap: 16px;
  }
  .pd-rail {
    order: 2;
    position: static;
    padding: 14px;
    border-radius: 16px;
  }
  .pd-rail-row {
    flex-direction: row;
  }
  .pd-rail-row > * {
    flex: 1 1 0;
  }
  .pd-main > .pd-body {
    order: 3;
    margin-top: 6px;
  }
  .poster-previews {
    order: 4;
    margin-top: 0;
  }
  .poster-detail-title {
    font-size: 19px;
    -webkit-line-clamp: 4;
    line-clamp: 4;
  }
  .poster-detail-kicker {
    font-size: var(--fs-base);
  }
  .poster-detail-info {
    gap: 8px;
  }
  .poster-preview-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .poster-preview-thumb,
  .poster-preview-thumb.w3,
  .poster-preview-thumb.w6 {
    grid-column: span 1;
    aspect-ratio: 16 / 9;
  }
  /* 主图独占一行，后面两两一行；只有一张、或主图后落单的最后一格拉满 */
  .poster-preview-thumb.feature,
  .poster-preview-thumb:only-child,
  .poster-preview-thumb.feature ~ .poster-preview-thumb:nth-child(even):last-child {
    grid-column: span 2;
    grid-row: auto;
    aspect-ratio: 16 / 9;
  }
}
</style>
