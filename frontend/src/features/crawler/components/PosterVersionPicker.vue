<script setup lang="ts">
// features/crawler/components/PosterVersionPicker.vue —— 同番号版本选择：紧贴投递按钮的弹出单选
// 投递的是「哪一个版本」，所以选择放在 CTA 旁边，而不是页面底部的长面板。
// Esc 只收起弹层：在 window 捕获阶段拦截，早于详情弹层 useDialogA11y 在 document 捕获阶段的关闭监听。

import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import {
  candidateHasMagnet,
  candidateKey,
  versionReasonText,
  versionShortLabel,
  type DeliveryCandidate,
} from '../candidates'

const props = defineProps<{
  candidates: DeliveryCandidate[]
  selectedId: string
}>()
const emit = defineEmits<{ select: [articleId: string] }>()

const open = ref(false)
const root = ref<HTMLElement | null>(null)

const selected = computed(() => props.candidates.find((c) => candidateKey(c) === props.selectedId) ?? null)
const summary = computed(() => versionShortLabel(selected.value) || (selected.value ? '默认版本' : '选择版本'))

function scoreText(c: DeliveryCandidate): string {
  return c.score == null ? '当前' : String(Math.round(Number(c.score)))
}

function pick(c: DeliveryCandidate): void {
  if (!candidateHasMagnet(c)) return
  emit('select', candidateKey(c))
  open.value = false
}

function onKeydown(e: KeyboardEvent): void {
  if (e.key !== 'Escape') return
  e.stopPropagation()
  e.preventDefault()
  open.value = false
}

function onPointerDown(e: Event): void {
  if (root.value && !root.value.contains(e.target as Node)) open.value = false
}

watch(open, (v) => {
  if (typeof window === 'undefined') return
  if (v) {
    window.addEventListener('keydown', onKeydown, true)
    window.addEventListener('pointerdown', onPointerDown, true)
  } else {
    window.removeEventListener('keydown', onKeydown, true)
    window.removeEventListener('pointerdown', onPointerDown, true)
  }
})

onBeforeUnmount(() => {
  if (typeof window === 'undefined') return
  window.removeEventListener('keydown', onKeydown, true)
  window.removeEventListener('pointerdown', onPointerDown, true)
})
</script>

<template>
  <div ref="root" class="pvp">
    <button
      type="button"
      class="pvp-toggle"
      data-test="version-toggle"
      aria-haspopup="true"
      :aria-expanded="open ? 'true' : 'false'"
      @click="open = !open"
    >
      {{ summary }}
      <small>{{ candidates.length }} 个版本</small>
      <Icon name="caret" :size="14" />
    </button>
    <div v-if="open" class="pvp-pop" role="radiogroup" aria-label="投递版本" data-test="candidate-picker">
      <div class="pvp-head">同番号 {{ candidates.length }} 个版本</div>
      <button
        v-for="c in candidates"
        :key="candidateKey(c)"
        type="button"
        role="radio"
        class="pvp-row"
        :class="{ on: candidateKey(c) === selectedId }"
        :aria-checked="candidateKey(c) === selectedId ? 'true' : 'false'"
        :disabled="!candidateHasMagnet(c)"
        :data-test="`candidate-${candidateKey(c)}`"
        @click="pick(c)"
      >
        <span class="pvp-radio" aria-hidden="true"></span>
        <b>{{ c.title || candidateKey(c) }}</b>
        <span class="pvp-score">{{ scoreText(c) }}</span>
        <small>{{ versionReasonText(c) }}</small>
      </button>
    </div>
  </div>
</template>

<style scoped>
.pvp {
  position: relative;
}
.pvp-toggle {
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
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
  transition: background var(--motion-fast) var(--easing);
}
.pvp-toggle:hover {
  background: var(--surface-3);
}
.pvp-toggle small {
  font-size: var(--fs-sm);
  font-weight: 500;
  color: var(--muted);
}
.pvp-pop {
  position: absolute;
  top: calc(100% + 8px);
  left: 0;
  z-index: 5;
  width: 400px;
  max-width: calc(100vw - 36px);
  padding: 6px;
  border-radius: 14px;
  background: rgba(28, 29, 34, 0.97);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.1),
    0 24px 60px -12px rgba(0, 0, 0, 0.75);
}
:root[data-theme='light'] .pvp-pop {
  background: rgba(255, 255, 255, 0.98);
  box-shadow:
    0 0 0 1px rgba(15, 23, 42, 0.1),
    0 24px 60px -16px rgba(15, 23, 42, 0.35);
}
.pvp-head {
  padding: 8px 10px 6px;
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--text-faint);
}
.pvp-row {
  width: 100%;
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr) auto;
  align-items: center;
  gap: 2px 10px;
  padding: 9px 10px;
  border-radius: 9px;
  text-align: left;
  color: inherit;
}
.pvp-row:hover:not(:disabled) {
  background: var(--surface-2);
}
.pvp-row:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.pvp-row:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}
.pvp-radio {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  box-shadow: inset 0 0 0 1.5px var(--border-strong);
}
.pvp-row.on .pvp-radio {
  box-shadow: inset 0 0 0 5px var(--text);
}
.pvp-row b {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pvp-row small {
  grid-column: 2;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pvp-score {
  grid-row: 1 / span 2;
  grid-column: 3;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
@media (max-width: 767px) {
  .pvp-toggle {
    width: 100%;
    justify-content: center;
  }
  .pvp-toggle small {
    display: none;
  }
}
</style>
