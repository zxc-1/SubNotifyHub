<script setup lang="ts">
// features/config/components/CfgSection.vue —— 面板里的一个分区
// 标题沿用面板通用的 .svc-section-title（强调色短线 + 字距），内容是两列的设置卡片网格。
// collapsible 时是 <details class="svc-section">：summary 里是标题和取值摘要，不展开也能看出配了什么。
// 分区里的字段会渲染成设置卡片（见 layout.ts）。

import { provideTileLayout } from '../layout'

interface Props {
  title: string
  meta?: string
  desc?: string
  footnote?: string
  collapsible?: boolean
  open?: boolean
}
withDefaults(defineProps<Props>(), {
  meta: '',
  desc: '',
  footnote: '',
  collapsible: false,
  open: false,
})

provideTileLayout()
</script>

<template>
  <details v-if="collapsible" class="svc-section cfg-section" :open="open">
    <summary>
      <span class="cfg-section-name">{{ title }}</span>
      <span v-if="meta" class="cfg-section-meta">{{ meta }}</span>
    </summary>
    <p v-if="desc || $slots.desc" class="cfg-section-desc">
      <slot name="desc">{{ desc }}</slot>
    </p>
    <div class="cfg-tiles"><slot /></div>
    <div v-if="footnote || $slots.footnote" class="cfg-section-foot">
      <slot name="footnote">{{ footnote }}</slot>
    </div>
  </details>
  <section v-else class="svc-section cfg-section">
    <div class="svc-section-head">
      <span class="svc-section-title">{{ title }}</span>
      <span v-if="meta" class="svc-section-meta">{{ meta }}</span>
      <div v-if="$slots.actions" class="cfg-section-actions"><slot name="actions" /></div>
    </div>
    <p v-if="desc || $slots.desc" class="cfg-section-desc">
      <slot name="desc">{{ desc }}</slot>
    </p>
    <div class="cfg-tiles"><slot /></div>
    <div v-if="footnote || $slots.footnote" class="cfg-section-foot">
      <slot name="footnote">{{ footnote }}</slot>
    </div>
  </section>
</template>
