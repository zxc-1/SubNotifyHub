<script setup lang="ts">
// features/config/components/CfgGroup.vue —— 一组设置（卡片）
// 标题行 + 设置行，行与行之间用细线分隔；footnote 是卡片底部的小字补充说明。
// collapsible 时是 <details>：summary 里只放标题和右侧的取值摘要，不展开也能看出配了什么；
// 说明文字放在展开后的第一行，避免混进 summary 的文本。

import { provideRowLayout } from '../layout'

interface Props {
  title: string
  desc?: string
  meta?: string
  collapsible?: boolean
  open?: boolean
  footnote?: string
}
withDefaults(defineProps<Props>(), {
  desc: '',
  meta: '',
  collapsible: false,
  open: false,
  footnote: '',
})

provideRowLayout()
</script>

<template>
  <details v-if="collapsible" class="cfg-group" :open="open">
    <summary class="cfg-group-head">
      <span class="cfg-group-title">{{ title }}</span>
      <span v-if="meta" class="cfg-group-meta">{{ meta }}</span>
    </summary>
    <div class="cfg-group-body">
      <p v-if="desc || $slots.desc" class="cfg-group-desc">
        <slot name="desc">{{ desc }}</slot>
      </p>
      <slot />
      <div v-if="footnote || $slots.footnote" class="cfg-group-foot">
        <slot name="footnote">{{ footnote }}</slot>
      </div>
    </div>
  </details>
  <section v-else class="cfg-group">
    <header class="cfg-group-head">
      <h3 class="cfg-group-title">{{ title }}</h3>
      <span v-if="meta" class="cfg-group-meta">{{ meta }}</span>
      <div v-if="$slots.actions" class="cfg-group-actions"><slot name="actions" /></div>
    </header>
    <div class="cfg-group-body">
      <p v-if="desc || $slots.desc" class="cfg-group-desc">
        <slot name="desc">{{ desc }}</slot>
      </p>
      <slot />
      <div v-if="footnote || $slots.footnote" class="cfg-group-foot">
        <slot name="footnote">{{ footnote }}</slot>
      </div>
    </div>
  </section>
</template>
