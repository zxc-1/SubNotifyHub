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
