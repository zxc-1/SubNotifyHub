<script setup lang="ts">
// features/crawler/components/PosterDetailModal.vue —— 详情弹层：单部影片双列完整视图
// 左列视觉（主封面 + 预览图画廊），右列影片资料 + rank，底部动作区（原帖 + 投递这部片）。
// 投递与卡片快投钮并存；批量/跨片动作不进详情页。番号/Emby/rank 由 BFF 透传，本组件只消费。

import { computed, ref, watch } from 'vue'
import Modal from '@/components/Modal.vue'
import PosterGallery from './PosterGallery.vue'
import PosterMetaList from './PosterMetaList.vue'
import type { PosterDetail } from '../api'
import { canDeliver, deliverLabel, primaryNumber, providerDisplayLabel } from '../utils'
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
  deliver: [requestedId: PosterDetail['id'], selectedArticleId: string]
  refresh: [id: PosterDetail['id']]
}>()

const toast = useToast()

// 番号 click-to-copy：走 navigator.clipboard（同 FieldSecret 模式），非安全上下文明确提示失败，不静默吞。
// 复制归一后的主番号（与眉标显示一致）：逗号双写串粘到外部站搜不出，用户要的是单个干净番号。
async function onCopyNumber(): Promise<void> {
  const num = primaryNumber(props.detail?.number)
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
// 番号眉标旁的 provider 展示名（javdb → JavDB）：有第三方来源才显示。
const providerLabel = computed(() => providerDisplayLabel(props.detail?.externalMeta?.provider))
// 番号眉标收敛显示：number 可能是逗号双写（HMN-831,HMN-00831）或过量前导零，
// 取首个并做前导零归一（镜像后端 numbering），只展示一个干净主番号。
// 复制也走同一归一主番号，保证显示与复制一致。
const displayNumber = computed(() => primaryNumber(props.detail?.number))
// 样片 URL：预览开关开启且通过 safe 复核才交给画廊作首格；否则空串，画廊不显示视频格。
const sampleVideoSrc = computed(() =>
  DEFAULT_PREVIEW_VIDEO_SETTINGS.sampleVideoEnabled
    ? safeExternalUrl(props.detail?.externalMeta?.sampleVideoUrl)
    : '',
)
type DeliveryCandidate = {
  article_id?: string | number
  item_id?: string | number
  magnet?: string
}

function candidateKey(candidate: DeliveryCandidate): string {
  return String(candidate.article_id ?? candidate.item_id ?? '').trim()
}

function candidateHasMagnet(candidate: DeliveryCandidate | null | undefined): boolean {
  return Boolean(String(candidate?.magnet ?? '').trim())
}

function deliveryCandidates(detail: PosterDetail | null): DeliveryCandidate[] {
  if (!detail) return []
  const byId = new Map<string, DeliveryCandidate>()
  const ownId = String(detail.id ?? '').trim()
  if (ownId) {
    byId.set(ownId, {
      article_id: ownId,
      magnet: typeof detail.magnet === 'string' ? detail.magnet : '',
    })
  }
  const ranked = Array.isArray(detail.rank?.candidates) ? detail.rank.candidates : []
  for (const raw of ranked) {
    const candidate = raw as DeliveryCandidate
    const id = candidateKey(candidate)
    if (!id) continue
    const previous = byId.get(id)
    const merged = { ...(previous ?? {}), ...candidate, article_id: id }
    // Some legacy detail responses omit magnet on the rank row even though
    // the requested article payload contains it; never erase a verified value.
    if (!candidateHasMagnet(candidate) && candidateHasMagnet(previous)) merged.magnet = previous?.magnet
    byId.set(id, merged)
  }
  return [...byId.values()]
}

function defaultDeliveryCandidateId(detail: PosterDetail | null): string {
  const candidates = deliveryCandidates(detail)
  if (!candidates.length) return ''
  const bestId = String(detail?.rank?.bestArticleId ?? '').trim()
  const best = candidates.find((candidate) => candidateKey(candidate) === bestId && candidateHasMagnet(candidate))
  if (best) return candidateKey(best)
  const firstAvailable = candidates.find(candidateHasMagnet)
  return firstAvailable ? candidateKey(firstAvailable) : ''
}

const selectedCandidate = computed(() => {
  const id = selectedArticleId.value
  return deliveryCandidates(props.detail).find((candidate) => candidateKey(candidate) === id) ?? null
})
const selectedCandidateHasMagnet = computed(() => candidateHasMagnet(selectedCandidate.value))
const deliverable = computed(
  () => Boolean(props.detail && canDeliver(props.detail) && selectedCandidateHasMagnet.value),
)
const deliverText = computed(() => (props.detail ? deliverLabel(props.detail) : '一键投递'))
// 原帖链接渲染前复核：危险协议（javascript:/data: 等）返回空串，不渲染可点击 <a>。
const safeLink = computed(() => safeExternalUrl(props.detail?.link))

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

function onCandidateSelect(articleId: string): void {
  const candidate = deliveryCandidates(props.detail).find((item) => candidateKey(item) === articleId)
  if (candidateHasMagnet(candidate)) selectedArticleId.value = articleId
}

function onDeliver(): void {
  if (props.detail && selectedArticleId.value && deliverable.value) {
    emit('deliver', props.detail.id, selectedArticleId.value)
  }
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
    fit-content
    @close="onClose"
  >
    <!-- 氛围背景层：主封面（本地同源代理）模糊放大压暗铺满弹层，营造景深；
         无封面则不渲染，降透明偏好下由 CSS 隐藏，回退纯玻璃底。 -->
    <div v-if="coverSrc" class="poster-detail-backdrop" aria-hidden="true">
      <img class="poster-detail-backdrop-img" :src="coverSrc" alt="" referrerpolicy="no-referrer" />
    </div>

    <button
      class="modal-close poster-modal-close"
      type="button"
      aria-label="关闭"
      data-test="poster-close"
      @click="onClose"
    >
      ×
    </button>

    <div class="poster-detail-body">
      <!-- 左列：视觉 —— 主图舞台 + 单行缩略图切换（封面/样片/预览共用同一舞台，整页不滚动） -->
      <div class="poster-detail-visual">
        <PosterGallery
          :cover="coverSrc"
          :images="previewUrls"
          :video-src="sampleVideoSrc"
          :video-poster="coverSrc"
          :video-volume="DEFAULT_PREVIEW_VIDEO_SETTINGS.videoVolume"
        />
      </div>

      <!-- 右列：身份区（番号 + 标题）在顶部，其下影片资料 + rank -->
      <div class="poster-detail-info">
        <!-- 身份区：番号 accent 眉标（+ provider）+ click-to-copy，其下 hero 标题；Emby 归右列本地状态行 -->
        <div class="poster-detail-head">
          <div class="poster-detail-kicker">
            <span class="poster-detail-number" data-test="poster-detail-number">
              {{ displayNumber || '番号未知' }}
            </span>
            <span v-if="providerLabel" class="poster-detail-provider">{{ providerLabel }}</span>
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

        <PosterMetaList
          :detail="detail"
          :search-providers="searchProviders"
          :selected-article-id="selectedArticleId"
          @select-candidate="onCandidateSelect"
          @refresh="emit('refresh', $event)"
        />
        <div v-if="loading && !detail?.desc" class="poster-detail-loading">加载详情中…</div>
        <p
          v-if="detail && canDeliver(detail) && !selectedCandidateHasMagnet"
          class="poster-detail-delivery-hint"
        >
          当前条目及同番号候选没有可投递磁力
        </p>

        <!-- 动作区归右列底部：margin-top:auto 把它顶到列底，与左列大封面底边对齐；
             资料稀疏（刚导入未补全）时右列被拉伸到封面高度，动作贴底而非在竖封旁留大片空白。 -->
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
      </div>
    </div>
  </Modal>
</template>

<style scoped>
/* 氛围背景层：主封面模糊放大压暗铺满弹层，营造景深。absolute 到 .modal（relative + overflow:hidden），
   随内容滚动固定不动；圆角继承弹层。降透明偏好下整层隐藏，回退纯玻璃底。 */
.poster-detail-backdrop {
  position: absolute;
  inset: 0;
  z-index: 0;
  overflow: hidden;
  border-radius: inherit;
  pointer-events: none;
}
.poster-detail-backdrop-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: blur(44px) saturate(1.25) brightness(0.55);
  transform: scale(1.18);
}
/* 压暗遮罩：底部更沉，让右列文字始终可读；accent 微染增强氛围一致性 */
.poster-detail-backdrop::after {
  content: '';
  position: absolute;
  inset: 0;
  background:
    radial-gradient(120% 90% at 20% 0%, transparent 0%, rgba(13, 14, 18, 0.55) 70%),
    linear-gradient(180deg, rgba(13, 14, 18, 0.45), rgba(13, 14, 18, 0.82));
}
@media (prefers-reduced-transparency: reduce) {
  .poster-detail-backdrop {
    display: none;
  }
}
.poster-detail-head {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
/* 番号 accent 眉标（kicker）：等宽字 + accent 色，其旁 provider 徽标与复制钮 */
.poster-detail-kicker {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.poster-detail-number {
  font-family: 'SF Mono', ui-monospace, monospace;
  font-weight: 700;
  font-size: var(--fs-md);
  letter-spacing: 0.04em;
  color: var(--accent-text);
}
.poster-detail-provider {
  font-size: var(--fs-xs);
  font-weight: 600;
  padding: 2px 8px;
  border-radius: var(--radius-pill, 999px);
  border: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.05);
  color: var(--muted);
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
  font-size: 24px;
  font-weight: 700;
  line-height: 1.28;
  letter-spacing: -0.01em;
  color: var(--text-strong);
}
/* 两列等高（stretch）：右列拉到与竖封海报同高，动作区借此贴到列底与海报底边对齐，
   避免竖封高而右列资料少时右侧留大片空白。整体滚动交给 Modal 的 .modal-body（90dvh 封顶）。
   左列取竖封画幅宽度（360px），右列占剩余空间。 */
.poster-detail-body {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: 360px 1fr;
  gap: 24px;
  padding: 24px 24px 20px;
  align-items: stretch;
}
.poster-detail-visual {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
/* 右列按内容自然收缩，不再自建滚动框：滚动交给 Modal 的 .modal-body（overflow-y:auto + 90dvh 封顶）
   整体滚动，避免右列锁死 62dvh 而左列小图下方留大片黑边。 */
.poster-detail-info {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.poster-detail-loading {
  font-size: var(--fs-base);
  color: var(--muted);
}
.poster-detail-delivery-hint {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
/* 动作区归右列底部：margin-top:auto 把它推到列底，与左列竖封海报底边对齐；
   资料少时上方留白由此吸收，不再在右侧堆黑边。窄屏（单列）时回归常规底部间距。 */
.poster-detail-actions {
  margin-top: auto;
  padding-top: 16px;
  display: flex;
  gap: 10px;
}
.poster-detail-actions .btn {
  flex: 1;
}
/* 主 CTA（投递）辉光 + hover 微抬：与幽灵态原帖钮拉开主次 */
.poster-detail-actions .btn-primary:not(:disabled) {
  box-shadow: var(--shadow-accent);
  transition:
    transform var(--motion-fast, 0.15s) var(--easing, ease),
    box-shadow var(--motion-fast, 0.15s) var(--easing, ease);
}
.poster-detail-actions .btn-primary:not(:disabled):hover {
  transform: translateY(-1px);
  box-shadow:
    var(--shadow-accent),
    0 10px 24px var(--accent-glow);
}
/* 圆形玻璃关闭钮（对齐 wall 卡片视觉语言），浮在氛围层之上 */
.poster-modal-close {
  position: absolute;
  top: 14px;
  right: 14px;
  z-index: 4;
  width: 34px;
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  line-height: 1;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: rgba(0, 0, 0, 0.42);
  color: #fff;
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  cursor: pointer;
  transition:
    background var(--motion-fast, 0.15s) var(--easing, ease),
    transform var(--motion-fast, 0.15s) var(--easing, ease);
}
.poster-modal-close:hover {
  background: rgba(0, 0, 0, 0.62);
  transform: scale(1.06);
}
@media (max-width: 640px) {
  .poster-detail-body {
    grid-template-columns: 1fr;
  }
}
/* 降动效兜底：关掉背景放大、hover 位移/缩放等非必要动效，仅保留状态色变化 */
@media (prefers-reduced-motion: reduce) {
  .poster-detail-backdrop-img {
    transform: none;
  }
  .poster-detail-actions .btn-primary:not(:disabled),
  .poster-modal-close {
    transition: none;
  }
  .poster-detail-actions .btn-primary:not(:disabled):hover {
    transform: none;
  }
  .poster-modal-close:hover {
    transform: none;
  }
}
</style>
