<script setup lang="ts">
// features/config/components/CfgSection.vue —— 面板里的次要分区（低频设置）
// 标题沿用面板通用的 .svc-section-title；内容是两列表单（.cfg-form）。
// collapsible 时是一张可折叠的卡片 <details class="svc-section">：summary 里只有图标、标题和取值摘要，
// 测试按 summary 的文字定位分区，所以图标不能带文字。
// 每个面板的主体由面板自己设计，这里只承接那些不值得单独设计的设置。

interface Props {
  title: string
  // ICON 里的一枚线性图标（SVG 字符串），只在折叠卡片的标题前显示
  icon?: string
  meta?: string
  desc?: string
  footnote?: string
  collapsible?: boolean
  open?: boolean
}
withDefaults(defineProps<Props>(), {
  icon: '',
  meta: '',
  desc: '',
  footnote: '',
  collapsible: false,
  open: false,
})
</script>

<template>
  <details v-if="collapsible" class="svc-section cfg-section" :open="open">
    <summary>
      <span v-if="icon" class="cfg-section-icon" aria-hidden="true" v-html="icon" />
      <span class="cfg-section-name">{{ title }}</span>
      <span v-if="meta" class="cfg-section-meta">{{ meta }}</span>
    </summary>
    <div class="cfg-section-body">
      <p v-if="desc || $slots.desc" class="cfg-section-desc">
        <slot name="desc">{{ desc }}</slot>
      </p>
      <div class="cfg-form"><slot /></div>
      <div v-if="footnote || $slots.footnote" class="cfg-section-foot">
        <slot name="footnote">{{ footnote }}</slot>
      </div>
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
    <div class="cfg-form"><slot /></div>
    <div v-if="footnote || $slots.footnote" class="cfg-section-foot">
      <slot name="footnote">{{ footnote }}</slot>
    </div>
  </section>
</template>
