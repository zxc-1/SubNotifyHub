<script setup lang="ts">
// features/config/components/RapidSourceFlow.vue —— Rapid 链路总览
// 分享来源 → 秒传优先（命中秒传 / 未命中普通上传）→ 115 网盘。
// 来源计数只在这里出现一次（头部不再重复胶囊）；115 目标状态由父级按已保存 Cookie + 健康检查推导。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import type { RapidProviderCapability } from '@/features/rapid/types'
import { providerLabel } from '@/features/rapid/utils'
import { isAnonymousReadable, sourceBrand, type TargetState } from '../rapidSourceMeta'

const props = defineProps<{
  providers: RapidProviderCapability[]
  loading: boolean
  target: TargetState
}>()
const emit = defineEmits<{ 'configure-target': [] }>()

const total = computed(() => props.providers.length)
const configured = computed(() => props.providers.filter((p) => p.configured).length)
const anonymousExtra = computed(
  () => props.providers.filter((p) => !p.configured && isAnonymousReadable(p.provider_id)).length,
)
const segments = computed(() =>
  props.providers.map((p) => {
    const name = (p.label || '').trim() || providerLabel(p.provider)
    return {
      id: p.provider_id,
      name,
      on: p.configured,
      color: sourceBrand(p.provider_id, name).from,
    }
  }),
)
const sourceNote = computed(() => {
  if (!total.value) return props.loading ? '读取中…' : '暂无来源数据'
  if (anonymousExtra.value) return `另有 ${anonymousExtra.value} 个可匿名读取`
  return '凭据在浏览分享时验证'
})
const targetCta = computed(() => {
  if (!props.target.ready) return '去配置'
  return props.target.tone === 'err' ? '去检查' : '管理'
})
</script>

<template>
  <div class="rapid-flow-wrap">
    <div class="rapid-flow">
      <div class="rapid-flow-node" data-step="source">
        <span class="rapid-flow-icon" aria-hidden="true">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <circle cx="18" cy="5" r="3" />
            <circle cx="6" cy="12" r="3" />
            <circle cx="18" cy="19" r="3" />
            <line x1="8.59" y1="13.51" x2="15.42" y2="17.49" />
            <line x1="15.41" y1="6.51" x2="8.59" y2="10.49" />
          </svg>
        </span>
        <span class="rapid-flow-label">分享来源</span>
        <span class="rapid-flow-figure">
          <span class="rapid-flow-value">{{ total ? configured : '—' }}</span>
          <span v-if="total" class="rapid-flow-unit">/ {{ total }} 已配置</span>
        </span>
        <span
          v-if="total"
          class="rapid-flow-meter"
          role="img"
          :aria-label="`已配置 ${configured} 个，共 ${total} 个来源`"
        >
          <i
            v-for="seg in segments"
            :key="seg.id"
            :class="{ 'is-on': seg.on }"
            :style="{ '--seg': seg.color }"
            :title="seg.name"
          />
        </span>
        <span class="rapid-flow-note" :class="{ 'is-pushed': !total }">{{ sourceNote }}</span>
      </div>

      <span class="rapid-flow-link" aria-hidden="true"><i /></span>

      <div class="rapid-flow-node is-engine" data-step="engine">
        <span class="rapid-flow-icon" aria-hidden="true">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
          </svg>
        </span>
        <span class="rapid-flow-label">传输策略</span>
        <span class="rapid-flow-figure">
          <span class="rapid-flow-value is-text">秒传优先</span>
        </span>
        <ul class="rapid-flow-paths">
          <li data-path="rapid"><i aria-hidden="true" />命中 · 秒传入库</li>
          <li data-path="upload"><i aria-hidden="true" />未命中 · 普通上传兜底</li>
        </ul>
      </div>

      <span class="rapid-flow-link" aria-hidden="true"><i /></span>

      <div class="rapid-flow-node" data-step="target" :data-tone="target.tone">
        <span class="rapid-flow-icon" aria-hidden="true">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z" />
          </svg>
        </span>
        <span class="rapid-flow-label">115 网盘</span>
        <span class="rapid-flow-figure">
          <span class="rapid-flow-dot" aria-hidden="true" />
          <span class="rapid-flow-value is-text">{{ target.label }}</span>
        </span>
        <button
          type="button"
          class="rapid-flow-cta"
          data-action="configure-target"
          :aria-label="`${targetCta} 115 网盘`"
          @click="emit('configure-target')"
        >
          {{ targetCta }}
          <Icon name="chevronRight" :size="13" :stroke-width="2.4" />
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 链路随所在容器宽度（而非视口）切换横排/竖排：rail + workspace 两栏时 workspace 本身就窄。 */
.rapid-flow-wrap {
  container-type: inline-size;
}
.rapid-flow {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 36px minmax(0, 1fr) 36px minmax(0, 1fr);
  align-items: stretch;
  padding: 14px;
  border-radius: 16px;
  border: 1px solid var(--border);
  background:
    radial-gradient(
      520px 160px at 50% 0%,
      color-mix(in srgb, var(--accent) 9%, transparent),
      transparent 72%
    ),
    color-mix(in srgb, var(--surface-2) 40%, transparent);
}
.rapid-flow-node {
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 14px 16px 16px;
  border-radius: 13px;
  background: var(--surface-2);
  border: 1px solid var(--border);
}
.rapid-flow-node.is-engine {
  border-color: color-mix(in srgb, var(--accent) 40%, var(--border));
  background:
    radial-gradient(
      260px 110px at 50% 0%,
      color-mix(in srgb, var(--accent) 14%, transparent),
      transparent 75%
    ),
    var(--surface-2);
  box-shadow: 0 10px 26px -16px var(--accent-glow);
}
.rapid-flow-icon {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  margin-bottom: 4px;
  border-radius: 9px;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.rapid-flow-icon svg {
  width: 16px;
  height: 16px;
}
.is-engine .rapid-flow-icon {
  color: var(--text-on-accent);
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 4px 12px -2px var(--accent-glow);
}
.rapid-flow-label {
  font-size: var(--fs-xs);
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--text-faint);
}
.rapid-flow-figure {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}
.rapid-flow-value {
  font-size: 26px;
  font-weight: 700;
  line-height: 1.1;
  letter-spacing: -0.02em;
  color: var(--text-strong);
}
.rapid-flow-value.is-text {
  font-size: 17px;
  letter-spacing: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rapid-flow-unit {
  font-size: var(--fs-sm);
  color: var(--muted);
  white-space: nowrap;
}
/* 来源计量条：一格一个来源，已配置的格子点亮为该来源品牌色。 */
.rapid-flow-meter {
  display: flex;
  gap: 3px;
  width: 100%;
  margin-top: auto;
  padding-top: 6px;
}
.rapid-flow-meter i {
  flex: 1 1 0;
  height: 6px;
  border-radius: 3px;
  background: color-mix(in srgb, var(--text) 10%, transparent);
  transition: background-color var(--motion) var(--easing);
}
.rapid-flow-meter i.is-on {
  background: linear-gradient(90deg, var(--seg), color-mix(in srgb, var(--seg) 70%, #fff));
  box-shadow: 0 0 8px -1px color-mix(in srgb, var(--seg) 70%, transparent);
}
.rapid-flow-note {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.rapid-flow-meter + .rapid-flow-note {
  margin-top: 2px;
}
.rapid-flow-note.is-pushed {
  margin-top: auto;
}

/* 传输策略：两条结果路径，命中走强调色，未命中走中性色。 */
.rapid-flow-paths {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
  margin-top: auto;
  padding-top: 6px;
}
/* 窄节点时允许换行而不是截断：两条路径是这一格的全部信息。
   keep-all 让中文只在空格处断行（不拆「同内容」这类词），balance 避免单字孤行。 */
.rapid-flow-paths li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--muted);
  word-break: keep-all;
  overflow-wrap: anywhere;
  text-wrap: balance;
}
.rapid-flow-paths i {
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  margin-top: 5px;
  border-radius: 50%;
  border: 2px solid var(--text-faint);
}
.rapid-flow-paths li[data-path='rapid'] {
  color: var(--text);
}
.rapid-flow-paths li[data-path='rapid'] i {
  border-color: var(--accent);
  background: var(--accent);
  box-shadow: 0 0 8px var(--accent-glow);
}
/* 115 目标：状态点 + 文案随 tone 变化，CTA 贴底。 */
.rapid-flow-node[data-step='target'] .rapid-flow-figure {
  align-items: center;
}
.rapid-flow-dot {
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--state-idle);
}
.rapid-flow-node[data-tone='ok'] .rapid-flow-dot {
  background: var(--state-success);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-success) 70%, transparent);
}
.rapid-flow-node[data-tone='warn'] .rapid-flow-dot {
  background: var(--state-warning);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-warning) 70%, transparent);
}
.rapid-flow-node[data-tone='err'] .rapid-flow-dot {
  background: var(--state-error);
}
.rapid-flow-node[data-tone='warn'] {
  border-color: color-mix(in srgb, var(--state-warning) 40%, var(--border));
}
.rapid-flow-node[data-tone='err'] {
  border-color: color-mix(in srgb, var(--state-error) 40%, var(--border));
}
.rapid-flow-cta {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin-top: auto;
  height: 28px;
  padding: 0 8px 0 12px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
  border: 1px solid var(--border-strong);
  transition:
    color var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing),
    background-color var(--motion-fast) var(--easing);
}
.rapid-flow-cta:hover {
  color: var(--text-strong);
  border-color: var(--accent);
}
.rapid-flow-cta:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-flow-node[data-tone='warn'] .rapid-flow-cta {
  color: var(--text-on-accent);
  border-color: transparent;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
}
/* 连接线：渐变实线 + 箭头 + 沿线移动的光点（reduced-motion 下由 config.css 全局停掉）。 */
.rapid-flow-link {
  position: relative;
  align-self: center;
  height: 2px;
  margin: 0 4px;
  border-radius: 1px;
  background: linear-gradient(
    90deg,
    color-mix(in srgb, var(--accent) 20%, transparent),
    color-mix(in srgb, var(--accent) 65%, transparent)
  );
}
.rapid-flow-link::after {
  content: '';
  position: absolute;
  right: -1px;
  top: 50%;
  width: 7px;
  height: 7px;
  border-top: 2px solid color-mix(in srgb, var(--accent) 75%, transparent);
  border-right: 2px solid color-mix(in srgb, var(--accent) 75%, transparent);
  transform: translateY(-50%) rotate(45deg);
}
.rapid-flow-link i {
  position: absolute;
  top: 50%;
  left: 0;
  width: 6px;
  height: 6px;
  margin-top: -3px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 10px 2px var(--accent-glow);
  animation: rapid-flow-travel 2.4s var(--easing) infinite;
}
.rapid-flow-link + .rapid-flow-node + .rapid-flow-link i {
  animation-delay: 1.2s;
}
@keyframes rapid-flow-travel {
  0% {
    left: 0;
    opacity: 0;
  }
  15% {
    opacity: 1;
  }
  85% {
    opacity: 1;
  }
  100% {
    left: calc(100% - 6px);
    opacity: 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .rapid-flow-link i {
    display: none;
  }
}

/* 容器窄时竖排：连接线转为竖向短线，箭头朝下。600px 以下三格横排时状态文案会被截断。 */
@container (max-width: 600px) {
  .rapid-flow {
    grid-template-columns: minmax(0, 1fr);
    padding: 10px;
  }
  .rapid-flow-link {
    justify-self: center;
    width: 2px;
    height: 22px;
    margin: 4px 0;
    background: linear-gradient(
      180deg,
      color-mix(in srgb, var(--accent) 20%, transparent),
      color-mix(in srgb, var(--accent) 65%, transparent)
    );
  }
  .rapid-flow-link::after {
    right: auto;
    left: 50%;
    top: auto;
    bottom: -1px;
    transform: translateX(-50%) rotate(135deg);
  }
  .rapid-flow-link i {
    display: none;
  }
}
</style>
