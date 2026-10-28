<script setup lang="ts">
// features/config/components/RapidGuideText.vue —— 获取说明里的一句话：反引号内容渲染成代码，控制台命令可一键复制
// 只用文本插值渲染（不走 v-html），说明文案里出现尖括号也只是文字。

import { computed } from 'vue'
import Icon from '@/components/Icon.vue'
import { useToast } from '@/composables/useToast'
import { guideSegments, isConsoleCommand } from '../rapidSourceGuides'

const props = defineProps<{ text: string }>()
const toast = useToast()
const segments = computed(() => guideSegments(props.text))

async function copy(command: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(command)
    toast.info('命令已复制')
  } catch {
    toast.error('复制失败：浏览器拒绝访问剪贴板')
  }
}
</script>

<template>
  <template v-for="(segment, index) in segments" :key="index">
    <span v-if="segment.code && isConsoleCommand(segment.text)" class="rapid-guide-command">
      <code>{{ segment.text }}</code>
      <button
        type="button"
        class="rapid-guide-copy"
        data-action="copy-command"
        aria-label="复制命令"
        @click="copy(segment.text)"
      >
        <Icon name="copy" :size="13" />
        复制
      </button>
    </span>
    <code v-else-if="segment.code" class="rapid-guide-code">{{ segment.text }}</code>
    <span v-else>{{ segment.text }}</span>
  </template>
</template>

<style scoped>
.rapid-guide-code,
.rapid-guide-command code {
  font-family: ui-monospace, 'SF Mono', 'Cascadia Mono', 'Roboto Mono', Menlo, monospace;
  font-size: 0.92em;
}
.rapid-guide-code {
  padding: 1px 6px;
  border-radius: 6px;
  color: var(--text);
  background: var(--surface-3);
  overflow-wrap: anywhere;
}
/* 命令单独成块：整段可一次选中，长命令在窄抽屉里折行。 */
.rapid-guide-command {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 8px;
  padding: 10px 10px 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-3);
}
.rapid-guide-command code {
  flex: 1;
  min-width: 0;
  color: var(--text);
  line-height: 1.55;
  word-break: break-all;
  user-select: all;
}
.rapid-guide-copy {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 26px;
  padding: 0 9px;
  border-radius: 8px;
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--border);
  transition:
    color var(--motion-fast) var(--easing),
    border-color var(--motion-fast) var(--easing);
}
.rapid-guide-copy:hover {
  color: var(--text-strong);
  border-color: var(--border-strong, var(--border));
}
.rapid-guide-copy:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
</style>
