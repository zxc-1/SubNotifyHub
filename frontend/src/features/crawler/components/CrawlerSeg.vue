<script setup lang="ts">
// features/crawler/components/CrawlerSeg.vue —— 分段控件：常用筛选直接外露，免去下拉的二次点击。
// 选中态是中性抬升（不用 accent），accent 留给当前 tab 与主按钮。

withDefaults(
  defineProps<{
    modelValue: string
    options: ReadonlyArray<{ value: string; label: string }>
    /** 分组的可访问名称 */
    label: string
    /** 组内前缀文字（如「Emby」），窄屏隐藏 */
    prefix?: string
    size?: 'md' | 'sm'
  }>(),
  { prefix: '', size: 'md' },
)
defineEmits<{ 'update:modelValue': [value: string] }>()
</script>

<template>
  <div class="seg" :class="`seg-${size}`" role="group" :aria-label="label">
    <span v-if="prefix" class="seg-prefix">{{ prefix }}</span>
    <button
      v-for="opt in options"
      :key="opt.value"
      type="button"
      :class="{ on: opt.value === modelValue }"
      :aria-pressed="opt.value === modelValue ? 'true' : 'false'"
      :data-value="opt.value"
      @click="$emit('update:modelValue', opt.value)"
    >
      {{ opt.label }}
    </button>
  </div>
</template>

<style scoped>
.seg {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border-radius: var(--radius-pill);
  background: var(--surface-1);
  border: 1px solid var(--border);
}
.seg-prefix {
  padding: 0 6px 0 9px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  white-space: nowrap;
}
.seg button {
  height: 32px;
  padding: 0 13px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  color: var(--muted);
  white-space: nowrap;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.seg-sm button {
  height: 26px;
  padding: 0 10px;
  font-size: var(--fs-sm);
}
.seg button:hover {
  color: var(--text);
}
.seg button.on {
  color: var(--text);
  font-weight: 600;
  background: var(--surface-3);
  box-shadow: inset 0 0 0 1px var(--border);
}
@media (max-width: 767px) {
  .seg-prefix {
    display: none;
  }
  .seg button {
    flex: 1;
    padding: 0 8px;
    font-size: var(--fs-sm);
  }
}
</style>
