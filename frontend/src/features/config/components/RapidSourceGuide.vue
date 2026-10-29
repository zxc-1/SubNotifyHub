<script setup lang="ts">
// features/config/components/RapidSourceGuide.vue —— 手动填写页的「如何获取」折叠说明
// 未配置时默认展开；可扫码的来源先提示扫码更省事，手动步骤作为兜底。

import { computed } from 'vue'
import type { ManualGuide } from '../rapidSourceGuides'
import RapidGuideText from './RapidGuideText.vue'

const props = defineProps<{ guide: ManualGuide; open: boolean; hasQr?: boolean }>()
const host = computed(() => new URL(props.guide.site).hostname)
</script>

<template>
  <details class="rapid-guide" :open="open">
    <summary>
      <span class="rapid-guide-badge" aria-hidden="true">?</span>
      如何获取
      <span class="rapid-guide-sub">用电脑浏览器</span>
    </summary>
    <div class="rapid-guide-body">
      <p v-if="hasQr" class="rapid-guide-tip" data-test="qr-tip">
        扫码登录更省事：切到上方「扫码登录」即可自动保存。想手动维护时按下面的步骤获取。
      </p>
      <ol class="rapid-guide-steps" role="list">
        <li v-for="(step, index) in guide.steps" :key="index">
          <span class="rapid-guide-num" aria-hidden="true">{{ index + 1 }}</span>
          <p><RapidGuideText :text="step" /></p>
        </li>
      </ol>
      <p v-if="guide.check" class="rapid-guide-check">
        <svg
          width="13"
          height="13"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.4"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M5 13l4 4L19 7" />
        </svg>
        <span><RapidGuideText :text="guide.check" /></span>
      </p>
      <p v-if="guide.note" class="rapid-guide-note"><RapidGuideText :text="guide.note" /></p>
      <a
        class="rapid-guide-site"
        data-action="open-site"
        :href="guide.site"
        target="_blank"
        rel="noopener noreferrer"
      >
        打开 {{ host }}
        <svg
          width="12"
          height="12"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M14 4h6v6" />
          <path d="M20 4l-9 9" />
          <path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5" />
        </svg>
      </a>
    </div>
  </details>
</template>

<style scoped>
.rapid-guide {
  border-radius: 12px;
  border: 1px solid var(--border);
  background: color-mix(in srgb, var(--surface-2) 50%, transparent);
}
.rapid-guide > summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  list-style: none;
  cursor: pointer;
  user-select: none;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
  border-radius: 12px;
}
.rapid-guide > summary::-webkit-details-marker {
  display: none;
}
.rapid-guide > summary::after {
  content: '';
  margin-left: auto;
  width: 7px;
  height: 7px;
  border-right: 1.5px solid currentColor;
  border-bottom: 1.5px solid currentColor;
  transform: rotate(45deg);
  opacity: 0.7;
  transition: transform var(--motion-fast) var(--easing);
}
.rapid-guide[open] > summary::after {
  transform: rotate(-135deg);
}
.rapid-guide[open] > summary {
  border-bottom: 1px solid var(--border);
  border-radius: 12px 12px 0 0;
}
.rapid-guide > summary:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.rapid-guide-badge {
  display: inline-grid;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  font-size: 11px;
  font-weight: 700;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 16%, transparent);
}
.rapid-guide-sub {
  font-weight: 500;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.rapid-guide-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px;
  font-size: var(--fs-sm);
  line-height: 1.65;
  color: var(--muted);
}
.rapid-guide-tip {
  padding: 9px 12px;
  border-radius: 10px;
  color: var(--accent-text);
  background: color-mix(in srgb, var(--accent) 10%, transparent);
}
.rapid-guide-steps {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.rapid-guide-steps > li {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  gap: 10px;
  align-items: start;
}
.rapid-guide-num {
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 22px;
  margin-top: 1px;
  border-radius: 50%;
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--text);
  background: var(--surface-3);
}
.rapid-guide-steps p {
  min-width: 0;
  text-wrap: pretty;
}
.rapid-guide-check {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  color: var(--text);
}
.rapid-guide-check > svg {
  flex: none;
  margin-top: 4px;
  color: var(--state-ok, var(--accent));
}
.rapid-guide-note {
  color: var(--text-faint);
}
.rapid-guide-site {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 12px;
  border-radius: 9px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--accent-text);
  border: 1px solid color-mix(in srgb, var(--accent) 30%, var(--border));
  text-decoration: none;
  transition: background-color var(--motion-fast) var(--easing);
}
.rapid-guide-site:hover {
  background: color-mix(in srgb, var(--accent) 10%, transparent);
}
.rapid-guide-site:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
</style>
