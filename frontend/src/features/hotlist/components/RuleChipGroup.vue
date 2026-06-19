<script setup lang="ts">
// components/RuleChipGroup.vue —— 把规则字典渲染成只读 chip 列表
// 旧版 DOM: .sub-card-rules > .rule-chip / .rule-chip.inherited
import { computed } from 'vue'
import type { AutoRules } from '../api'
import { summarizeRules } from '../utils'

interface Props {
  rules?: AutoRules | null
  inheritedFallback?: boolean
  inheritedLabel?: string
}

const props = withDefaults(defineProps<Props>(), {
  inheritedFallback: true,
  inheritedLabel: '继承默认 →',
})

const emit = defineEmits<{ inherited: [] }>()

const tags = computed(() => summarizeRules(props.rules))
</script>

<template>
  <div v-if="tags.length" class="sub-card-rules">
    <span v-for="(t, i) in tags" :key="i" class="rule-chip">{{ t }}</span>
  </div>
  <div v-else-if="inheritedFallback" class="sub-card-rules">
    <span
      class="rule-chip inherited"
      role="button"
      tabindex="0"
      @click="emit('inherited')"
      @keydown.enter="emit('inherited')"
      @keydown.space.prevent="emit('inherited')"
    >
      {{ inheritedLabel }}
    </span>
  </div>
</template>

<style scoped>
/* 规则 chip 私有样式（原 hotlist.css subCard 段「规则 chip」迁入，去 .legacy-page-hotlist 前缀）。
   .sub-card-rules / .rule-chip(+ .inherited / :hover) 均在本组件模板内；
   全局 token（--accent/--radius-pill/--border/--muted/--text/--border-strong/--motion-fast/--easing）继承正常。 */
.sub-card-rules {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  min-height: 22px;
}
.rule-chip {
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  background: color-mix(in srgb, var(--accent) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent) 28%, transparent);
  color: var(--accent-text);
  font-size: var(--fs-xs);
  line-height: 1.5;
}
.rule-chip.inherited {
  background: rgba(255, 255, 255, 0.04);
  border-color: var(--border);
  color: var(--muted);
  cursor: pointer;
  transition: all var(--motion-fast) var(--easing);
}
.rule-chip.inherited:hover {
  color: var(--text);
  border-color: var(--border-strong);
}
</style>
