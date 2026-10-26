<script setup lang="ts">
// features/config/components/CfgFlow.vue —— 面板顶部的概览链路
// 2–4 个节点按真实的处理顺序排开（例如 Emby 推送 → 等横图 → 发通知），节点之间是带光点的连接线。
// 每个节点：图标、标签、大号读数（或一句状态）、两三行说明；节点底部可以放一个跳转按钮。
// 节点的额外内容（计量条、头像）用具名插槽 node-<key>。

import BrandMark, { type BrandName } from './BrandMark.vue'

export interface FlowNode {
  key: string
  label: string
  // 内联 SVG 字符串；brand 优先
  icon?: string
  brand?: BrandName
  value: string
  unit?: string
  // 数值用大号字；状态句用 text（较小、单行省略）
  text?: boolean
  tone?: 'ok' | 'warn' | 'err' | 'idle'
  // 链路里最关键的一格：强调色描边和发光
  focus?: boolean
  lines?: Array<{ text: string; tone?: 'ok' | 'warn' | 'err' | 'idle' | 'accent' }>
  cta?: string
}

const props = defineProps<{ nodes: FlowNode[]; label: string }>()
const emit = defineEmits<{ cta: [key: string] }>()

function columns(): string {
  return props.nodes.map(() => 'minmax(0, 1fr)').join(' 36px ')
}
</script>

<template>
  <div class="cfg-flow-wrap">
    <ol class="cfg-flow" :style="{ gridTemplateColumns: columns() }" :aria-label="label">
      <template v-for="(n, i) in nodes" :key="n.key">
        <li v-if="i > 0" class="cfg-flow-link" aria-hidden="true"><i /></li>
        <li
          class="cfg-flow-node"
          :class="{ 'is-focus': n.focus }"
          :data-node="n.key"
          :data-tone="n.tone"
        >
          <span class="cfg-flow-icon" :class="{ 'is-brand': !!n.brand }" aria-hidden="true">
            <BrandMark v-if="n.brand" :name="n.brand" />
            <span v-else class="cfg-flow-glyph" v-html="n.icon" />
          </span>
          <span class="cfg-flow-label">{{ n.label }}</span>
          <span class="cfg-flow-figure">
            <span v-if="n.tone" class="cfg-flow-dot" />
            <span
              class="cfg-flow-value"
              :class="{ 'is-text': n.text }"
              :title="n.text ? n.value : undefined"
              >{{ n.value }}</span
            >
            <span v-if="n.unit" class="cfg-flow-unit">{{ n.unit }}</span>
          </span>
          <slot :name="`node-${n.key}`" />
          <ul v-if="n.lines?.length" class="cfg-flow-lines">
            <li v-for="(l, j) in n.lines" :key="j" :data-tone="l.tone">{{ l.text }}</li>
          </ul>
          <button v-if="n.cta" type="button" class="cfg-flow-cta" @click="emit('cta', n.key)">
            {{ n.cta }}
            <svg
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.4"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <polyline points="9 18 15 12 9 6" />
            </svg>
          </button>
        </li>
      </template>
    </ol>
  </div>
</template>

<style scoped>
/* 链路随所在容器宽度切换横排/竖排：rail + 面板两栏时面板本身就窄。 */
.cfg-flow-wrap {
  container-type: inline-size;
}
.cfg-flow {
  display: grid;
  align-items: stretch;
  padding: 14px;
  list-style: none;
  border-radius: 16px;
  border: 1px solid var(--border);
  background:
    radial-gradient(
      560px 170px at 50% 0%,
      color-mix(in srgb, var(--accent) 9%, transparent),
      transparent 72%
    ),
    color-mix(in srgb, var(--surface-2) 40%, transparent);
}
.cfg-flow-node {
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
.cfg-flow-node.is-focus {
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
.cfg-flow-node[data-tone='warn'] {
  border-color: color-mix(in srgb, var(--state-warning) 40%, var(--border));
}
.cfg-flow-node[data-tone='err'] {
  border-color: color-mix(in srgb, var(--state-error) 40%, var(--border));
}
.cfg-flow-icon {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  margin-bottom: 4px;
  border-radius: 9px;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.cfg-flow-icon.is-brand {
  background: var(--surface-3);
  box-shadow: inset 0 0 0 1px var(--border);
}
.cfg-flow-glyph {
  display: inline-flex;
}
.cfg-flow-glyph :deep(svg) {
  width: 16px;
  height: 16px;
}
.is-focus .cfg-flow-icon:not(.is-brand) {
  color: var(--text-on-accent);
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 4px 12px -2px var(--accent-glow);
}
.cfg-flow-label {
  font-size: var(--fs-xs);
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--text-faint);
}
.cfg-flow-figure {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}
.cfg-flow-value {
  font-size: 26px;
  font-weight: 700;
  line-height: 1.1;
  letter-spacing: -0.02em;
  color: var(--text-strong);
  font-variant-numeric: tabular-nums;
}
.cfg-flow-value.is-text {
  font-size: 17px;
  letter-spacing: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cfg-flow-unit {
  font-size: var(--fs-sm);
  color: var(--muted);
  white-space: nowrap;
}
.cfg-flow-node[data-tone] .cfg-flow-figure {
  align-items: center;
}
.cfg-flow-dot {
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--state-idle);
}
.cfg-flow-node[data-tone='ok'] .cfg-flow-dot {
  background: var(--state-success);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-success) 70%, transparent);
}
.cfg-flow-node[data-tone='warn'] .cfg-flow-dot {
  background: var(--state-warning);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-warning) 70%, transparent);
}
.cfg-flow-node[data-tone='err'] .cfg-flow-dot {
  background: var(--state-error);
}
/* 说明行：圆点 + 一句话；强调色的点表示「这一条正在生效」。 */
.cfg-flow-lines {
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 5px;
  width: 100%;
  margin-top: auto;
  padding-top: 6px;
}
.cfg-flow-lines li {
  position: relative;
  padding-left: 16px;
  font-size: var(--fs-sm);
  line-height: 1.5;
  color: var(--muted);
  word-break: keep-all;
  overflow-wrap: anywhere;
}
.cfg-flow-lines li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 6px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  border: 2px solid var(--text-faint);
  box-sizing: border-box;
}
.cfg-flow-lines li[data-tone='accent'] {
  color: var(--text);
}
.cfg-flow-lines li[data-tone='accent']::before {
  border-color: var(--accent);
  background: var(--accent);
  box-shadow: 0 0 8px var(--accent-glow);
}
.cfg-flow-lines li[data-tone='ok']::before {
  border-color: var(--state-success);
  background: var(--state-success);
}
.cfg-flow-lines li[data-tone='warn'] {
  color: var(--state-warning);
}
.cfg-flow-lines li[data-tone='warn']::before {
  border-color: var(--state-warning);
}
.cfg-flow-lines li[data-tone='err'] {
  color: var(--state-error);
}
.cfg-flow-lines li[data-tone='err']::before {
  border-color: var(--state-error);
}
.cfg-flow-cta {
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
    border-color var(--motion-fast) var(--easing);
}
.cfg-flow-lines + .cfg-flow-cta {
  margin-top: 6px;
}
.cfg-flow-cta:hover {
  color: var(--text-strong);
  border-color: var(--accent);
}
.cfg-flow-cta:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.cfg-flow-node[data-tone='warn'] .cfg-flow-cta,
.cfg-flow-node[data-tone='err'] .cfg-flow-cta {
  color: var(--text-on-accent);
  border-color: transparent;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
}
/* 连接线：渐变实线 + 箭头 + 沿线移动的光点 */
.cfg-flow-link {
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
.cfg-flow-link::after {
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
.cfg-flow-link i {
  position: absolute;
  top: 50%;
  left: 0;
  width: 6px;
  height: 6px;
  margin-top: -3px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 10px 2px var(--accent-glow);
  animation: cfg-flow-travel 2.4s var(--easing) infinite;
}
.cfg-flow-link:nth-child(4) i {
  animation-delay: 0.8s;
}
.cfg-flow-link:nth-child(6) i {
  animation-delay: 1.6s;
}
@keyframes cfg-flow-travel {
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
  .cfg-flow-link i {
    display: none;
  }
}
/* 容器窄时竖排：连接线转为竖向短线，箭头朝下。 */
@container (max-width: 640px) {
  .cfg-flow {
    grid-template-columns: minmax(0, 1fr) !important;
    padding: 10px;
  }
  .cfg-flow-link {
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
  .cfg-flow-link::after {
    right: auto;
    left: 50%;
    top: auto;
    bottom: -1px;
    transform: translateX(-50%) rotate(135deg);
  }
  .cfg-flow-link i {
    display: none;
  }
}
</style>
