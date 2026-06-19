<script setup lang="ts">
// features/dedup/components/TemplatesGrid.vue —— 规则模板网格（应用 / 删除）
// 旧版蓝本：static/admin_dedup/src/pages/settings/templatesGrid.js

import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import CardShell from '@/components/CardShell.vue'
import { useDedupStore } from '../store'
import type { TemplateItem } from '../api'

const store = useDedupStore()
const toast = useToast()
const { confirm } = useConfirm()
const { settings } = storeToRefs(store)

const items = computed<TemplateItem[]>(() => settings.value.templates)
const activeName = computed(() => settings.value.active_template)

async function onApply(t: TemplateItem): Promise<void> {
  try {
    const r = await store.api.templates.setActive(t.name)
    toast.success(r.message || `已应用：${r.display_name ?? t.display_name ?? t.name}`)
    await store.loadTemplates()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用失败')
  }
}

async function onDelete(t: TemplateItem): Promise<void> {
  const ok = await confirm({
    title: `删除模板「${t.display_name || t.name}」？`,
    message: '该操作不可撤销。',
    okText: '删除',
    danger: true,
  })
  if (!ok) return
  try {
    await store.api.templates.remove(t.name)
    toast.success('模板已删除')
    await store.loadTemplates()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除失败')
  }
}

onMounted(() => {
  if (!items.value.length) void store.loadTemplates()
})
</script>

<template>
  <div class="templates-grid-card">
    <CardShell>
      <template #title>
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <polygon points="12 2 2 7 12 12 22 7 12 2" />
          <polyline points="2 17 12 22 22 17" />
          <polyline points="2 12 12 17 22 12" />
        </svg>
        <span>规则模板</span>
      </template>
      <template #actions>
        <button class="btn btn-ghost btn-sm" type="button" @click="store.loadTemplates()">
          刷新
        </button>
      </template>

      <div class="templates-grid" id="templatesGridList">
        <template v-if="!items.length">
          <div class="empty-state"><h3>暂无模板</h3></div>
        </template>
        <template v-else>
          <article
            v-for="t in items"
            :key="t.name"
            class="template-card"
            :class="{ 'is-active': t.name === activeName }"
            :data-name="t.name"
          >
            <div class="tc-head">
              <div class="tc-title">
                <span v-if="t.is_builtin" class="chip" title="内置">内置</span>
                <span v-else class="chip accent">自定义</span>
                <span class="tc-name">{{ t.display_name || t.name }}</span>
              </div>
              <span v-if="t.name === activeName" class="chip success" title="当前生效">当前</span>
            </div>
            <p class="tc-desc">{{ t.description || '—' }}</p>
            <div class="tc-actions">
              <button
                v-if="t.name === activeName"
                class="btn btn-secondary btn-xs"
                type="button"
                disabled
              >
                已生效
              </button>
              <button v-else class="btn btn-primary btn-xs" type="button" @click="onApply(t)">
                应用
              </button>
              <button
                v-if="!t.is_builtin"
                class="btn btn-ghost btn-xs"
                type="button"
                @click="onDelete(t)"
                aria-label="删除"
              >
                删除
              </button>
            </div>
          </article>
        </template>
      </div>
    </CardShell>
  </div>
</template>

<style scoped>
/* 规则模板网格私有样式（原 dedup.css settings 段 .templates-grid / .template-card* 迁入，去 .legacy-page-dedup 前缀）。
   .chip / .btn* / .empty-state 为共享原子，留全局。 */
.templates-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
}
.template-card {
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 12px 14px;
  background: var(--surface-2);
  transition: all var(--motion-fast) var(--easing);
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 132px;
}
.template-card:hover {
  border-color: var(--border-strong);
  transform: translateY(-1px);
  box-shadow: var(--shadow-sm);
}
.template-card.is-active {
  border-color: color-mix(in srgb, var(--accent) 50%, transparent);
  box-shadow:
    inset 0 2px 0 0 var(--accent),
    var(--shadow-sm);
}
.template-card .tc-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.template-card .tc-title {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.template-card .tc-name {
  font-weight: 600;
  color: var(--text);
  font-size: var(--fs-md);
}
.template-card .tc-desc {
  flex: 1;
  color: var(--muted);
  font-size: var(--fs-base);
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.template-card .tc-actions {
  display: flex;
  gap: 6px;
  justify-content: flex-end;
  margin-top: auto;
}
</style>
