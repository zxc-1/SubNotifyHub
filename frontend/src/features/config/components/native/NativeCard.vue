<script setup lang="ts">
// features/config/components/native/NativeCard.vue —— 集成总线面板里的原生媒体后端卡片（设计 6.6）
// 原生设置走 /api/media，各有自己的保存和版本号，保存即生效；面板底部的保存条只管 .env 字段。
// 所以原生部分一律放在这张卡片里，卡片头写明「原生媒体后端」，用户分得清哪些是哪边的设置。
// 读取中、读取失败由卡片统一显示；正文和底部的保存按钮由各卡片自己放。
import ErrorDetail from '@/features/media/components/ErrorDetail.vue'
import '@/features/media/media.css'
import './native.css'

interface Props {
  title: string
  desc?: string
  badge?: string
  badgeTone?: 'ok' | 'warn' | 'err' | 'idle' | 'accent' | 'strong'
  loading?: boolean
  /** 读取失败的错误（ApiError 等），交给 ErrorDetail 解释 */
  error?: unknown
}
withDefaults(defineProps<Props>(), {
  desc: '',
  badge: '',
  badgeTone: 'idle',
  loading: false,
})
defineEmits<{ retry: [] }>()
</script>

<template>
  <section class="cfg-card native-card">
    <header class="native-card-head">
      <div class="native-card-title">
        <span class="cfg-eyebrow">原生媒体后端</span>
        <h3>{{ title }}</h3>
        <p v-if="desc || $slots.desc" class="native-card-desc">
          <slot name="desc">{{ desc }}</slot>
        </p>
      </div>
      <span v-if="badge" class="cfg-badge" :data-tone="badgeTone">{{ badge }}</span>
      <div v-if="$slots.actions && !loading && !error" class="native-card-actions">
        <slot name="actions" />
      </div>
    </header>
    <p v-if="loading" class="native-card-state" role="status">正在读取…</p>
    <div v-else-if="error" class="native-card-state">
      <ErrorDetail :error="error" />
      <button
        type="button"
        class="btn btn-sm btn-secondary"
        data-action="reload"
        @click="$emit('retry')"
      >
        重新读取
      </button>
    </div>
    <template v-else>
      <div class="native-card-body"><slot /></div>
      <footer v-if="$slots.foot" class="native-card-foot"><slot name="foot" /></footer>
    </template>
  </section>
</template>

<style scoped>
.native-card {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 20px 22px;
}
.native-card-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}
.native-card-title {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1 1 260px;
  min-width: 0;
}
.native-card-title h3 {
  margin: 0;
  font-size: var(--fs-lg, 16px);
  font-weight: 700;
  color: var(--text-strong);
}
.native-card-desc {
  margin: 0;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.native-card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.native-card-state {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
  margin: 0;
  color: var(--muted);
  font-size: var(--fs-sm);
}
.native-card-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.native-card-foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}
@media (max-width: 600px) {
  .native-card {
    padding: 16px 14px;
  }
  .native-card-foot {
    justify-content: stretch;
  }
}
</style>
