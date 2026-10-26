<script setup lang="ts">
// features/config/components/CfgTile.vue —— 一张设置卡片
// 结构：标题行（标题 + 徽标 + 右侧读数）→ 控件 → 说明。读数是当前取值的人话写法，用强调色放大。
// 字段组件在 CfgSection 里会自动套这层；面板里的自定义控件（扫码、时间窗口、渠道）直接用它。

interface Props {
  label: string
  labelFor?: string
  labelId?: string
  required?: boolean
  readout?: string
  readoutTone?: 'accent' | 'muted' | 'ok' | 'warn' | 'err'
  badge?: string
  badgeTone?: 'ok' | 'warn' | 'err' | 'idle' | 'accent'
  hint?: string
  hintId?: string
  wide?: boolean
  disabled?: boolean
}
withDefaults(defineProps<Props>(), {
  readout: '',
  readoutTone: 'accent',
  badge: '',
  badgeTone: 'idle',
  hint: '',
})
</script>

<template>
  <div class="cfg-tile" :class="{ wide, disabled }">
    <div class="cfg-tile-head">
      <component
        :is="labelFor ? 'label' : 'span'"
        :id="labelId"
        class="cfg-tile-label"
        :for="labelFor"
      >
        {{ label }}<span v-if="required" class="required" aria-hidden="true">*</span>
      </component>
      <span v-if="badge" class="cfg-tile-badge" :data-tone="badgeTone">{{ badge }}</span>
      <span v-if="readout || $slots.readout" class="cfg-tile-readout" :data-tone="readoutTone">
        <slot name="readout">{{ readout }}</slot>
      </span>
    </div>
    <div class="cfg-tile-body">
      <slot />
    </div>
    <slot name="below" />
    <p v-if="hint || $slots.hint" :id="hintId" class="cfg-tile-hint">
      <slot name="hint">{{ hint }}</slot>
    </p>
  </div>
</template>
