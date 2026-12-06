<script setup lang="ts">
// features/subscriptions/smartDirs/SmartDirsPage.vue —— 订阅·智能目录 /admin/subscriptions/smart-dirs（设计 6.2）
// TMDB 智能目录：按作品的 TMDB 信息把文件放进不同目录。设计里放在「设置」里，
// 这里单独一页：它整表保存（legacy-rules），和设置页底部的保存条是两套保存，放在一起容易以为一起存。
// 订阅、整理、分享转存都按这些规则分类，所以订阅还归 MediaHelp 管时也能改（只写明 MediaHelp 的订阅用它自己的）。
import { computed, onMounted, ref, watch } from 'vue'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { codeTitle } from '@/api/media/errors'
import MediaShell from '@/features/media/components/MediaShell.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import NativeUnavailable from '@/features/tasks/components/NativeUnavailable.vue'
import { useToast } from '@/composables/useToast'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import SmartDirEditor from './components/SmartDirEditor.vue'
import {
  MAX_SMART_DIRS,
  MEDIA_KINDS,
  MEDIA_LABELS,
  conditionSummary,
  dictionariesFor,
  displayOrder,
  sizeText,
  templateText,
  templatesOf,
  titleStyleLabel,
  type MediaKind,
  type SmartDirEntry,
} from './smartDirs'
import { useSmartDirs } from './useSmartDirs'
import '../subscriptions.css'

const caps = useMediaCapabilities()
const toast = useToast()
const {
  loading,
  loadError,
  diverged,
  revision,
  entries,
  reference,
  dictionaries,
  saving,
  saveError,
  pending,
  warnings,
  load,
  loadDictionaries,
  saveRule,
  removeRule,
  importText,
  startOver,
  resend,
  dismiss,
  exportFile,
} = useSmartDirs()
onMounted(() => void caps.load())
const feature = computed(() => caps.feature('organization'))
const ready = computed(() => caps.available && feature.value.available)
watch(
  ready,
  (ok) => {
    if (!ok) return
    void load()
    loadDictionaries()
  },
  { immediate: true },
)
const featureReason = computed(() => {
  const reason = feature.value.reason
  return reason ? (codeTitle(reason) ?? reason) : '原生整理暂时不可用。'
})

const ordered = computed(() => displayOrder(entries.value))
const full = computed(() => entries.value.length >= MAX_SMART_DIRS)
const editable = computed(() => revision.value !== null && !saving.value)

// ---- 列表上的说明 ----
function valueLabel(field: string, value: string): string {
  for (const name of dictionariesFor(field, MEDIA_KINDS)) {
    const hit = dictionaries[name]?.options.find((o) => o.value === value)
    if (hit) return hit.label
  }
  return value
}
const mediaOf = (e: SmartDirEntry): MediaKind[] =>
  MEDIA_KINDS.filter((m) => Array.isArray(e.dir.media_types) && e.dir.media_types.includes(m))
const pathOf = (e: SmartDirEntry) => (typeof e.dir.path === 'string' ? e.dir.path : '')
const styleOf = (e: SmartDirEntry) =>
  typeof e.dir.title_style === 'string' && e.dir.title_style ? e.dir.title_style : 'simple'

function namingOf(e: SmartDirEntry): string {
  const templates = templatesOf(e.dir)
  return [
    `作品目录 ${titleStyleLabel(styleOf(e))}`,
    ...mediaOf(e).map((m) => `${MEDIA_LABELS[m]}文件 ${templateText(templates[m], m)}`),
  ].join(' · ')
}

// ---- 编辑 ----
const editor = ref<{ open: boolean; entry: SmartDirEntry | null }>({ open: false, entry: null })

function openEditor(entry: SmartDirEntry | null): void {
  saveError.value = null
  editor.value = { open: true, entry }
}

async function onSave(next: SmartDirEntry): Promise<void> {
  const outcome = await saveRule(editor.value.entry, next)
  // 失败时抽屉留着，原因写在底栏；没收到结果时由页面顶部的提示接手
  if (outcome !== 'failed') editor.value = { ...editor.value, open: false }
}

async function onRemove(entry: SmartDirEntry): Promise<void> {
  const outcome = await removeRule(entry)
  if (outcome === 'failed') toast.error(saveError.value ?? '删除失败')
}

// ---- 导入 ----
const fileInput = ref<HTMLInputElement | null>(null)

async function onFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) await importText(file.name, await file.text())
}
</script>

<template>
  <main class="m-page subs-page">
    <div class="m-page-inner">
      <MediaShell />

      <NativeUnavailable v-if="caps.status === 'unavailable'" name="智能目录" />
      <LoadingCard v-else-if="!caps.available" message="正在检查原生媒体后端…" />
      <EmptyState
        v-else-if="!feature.available"
        data-test="feature-unavailable"
        icon="alert"
        title="整理暂时不可用"
        :description="featureReason"
      >
        <button type="button" class="m-btn m-btn-sm m-btn-glass" @click="caps.refresh()">
          重新检查
        </button>
      </EmptyState>
      <template v-else>
        <header class="sdp-head">
          <div class="sdp-intro">
            <h2 class="sdp-title">TMDB 智能目录</h2>
            <p class="sdp-lead">
              按作品的 TMDB
              信息把文件放进不同目录：从上往下试，第一条条件全符合的规则决定放哪；都不符合时放在订阅的目标目录下。
            </p>
          </div>
          <div class="sdp-actions">
            <input
              ref="fileInput"
              type="file"
              accept=".json,application/json"
              hidden
              data-test="import-file"
              @change="onFile"
            />
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="import"
              :disabled="saving || (revision === null && !diverged)"
              @click="fileInput?.click()"
            >
              <Icon name="import" :size="14" />导入
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="export"
              :disabled="revision === null"
              @click="exportFile()"
            >
              <Icon name="export" :size="14" />导出
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-primary"
              data-action="add"
              :disabled="!editable || full"
              :title="full ? `最多 ${MAX_SMART_DIRS} 条` : undefined"
              @click="openEditor(null)"
            >
              <Icon name="plus" :size="14" />新增规则
            </button>
          </div>
        </header>

        <p v-if="caps.subscriptionBackend === 'mediahelp'" class="subs-note" role="status">
          <Icon name="shield" :size="15" />订阅还由 MediaHelp 管理，MediaHelp
          的订阅按它自己的智能目录；这里的规则用在原生的整理和分享转存上。
        </p>
        <UnknownOutcome
          v-if="pending"
          :description="pending.intent.description"
          can-resend
          :busy="saving"
          @resend="resend()"
          @dismiss="dismiss()"
        />
        <ul v-if="warnings.length > 0" class="sdp-warnings" role="status" data-test="warnings">
          <li v-for="w in warnings" :key="`${w.directory}:${w.field}`">
            「{{ w.directory }}」的 {{ w.field }} 用的模板要再看一下
          </li>
        </ul>
        <LoadingCard v-if="loading" message="正在读取智能目录…" />
        <div v-else-if="loadError" data-test="load-error">
          <ErrorCard
            title="智能目录没读到"
            :message="loadError.message || loadError.title"
            :retry="() => void load()"
          />
        </div>
        <section v-else-if="diverged" class="m-card sdp-diverged" data-test="diverged" role="alert">
          <h3 class="sdp-diverged-title">智能目录读不出来</h3>
          <p>{{ diverged.message }}</p>
          <p>
            现在的 {{ diverged.count }}
            条整理规则是在别处直接改的，不能用这张表单编辑。可以导入一份 MediaHelp
            的智能目录文件，或者清空后在这里重新添加。
          </p>
          <div class="sdp-diverged-actions">
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              :disabled="saving"
              @click="fileInput?.click()"
            >
              导入文件
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-danger"
              data-action="start-over"
              :disabled="saving"
              @click="startOver()"
            >
              清空重来
            </button>
          </div>
        </section>
        <EmptyState
          v-else-if="entries.length === 0"
          data-test="empty"
          icon="folder"
          title="还没有智能目录"
          description="订阅的文件都放在目标目录下，不按 TMDB 信息分类。"
        >
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-primary"
            :disabled="!editable"
            @click="openEditor(null)"
          >
            新增规则
          </button>
        </EmptyState>
        <ol v-else class="sdp-list">
          <li v-for="(e, i) in ordered" :key="e.name" class="sdp-rule m-card" :data-rule="e.name">
            <span class="sdp-rank" :aria-label="`第 ${i + 1} 个试`">{{ i + 1 }}</span>
            <div class="sdp-main">
              <div class="sdp-line">
                <strong class="sdp-name">{{ e.name }}</strong>
                <span v-for="m in mediaOf(e)" :key="m" class="sdp-chip">{{ MEDIA_LABELS[m] }}</span>
                <span class="sdp-priority">优先级 {{ e.dir.priority }}</span>
              </div>
              <p class="sdp-path">
                <Icon name="folder" :size="14" />{{ pathOf(e) }}
                <span v-if="pathOf(e).startsWith('/')" class="sdp-dim">（从网盘根目录算）</span>
              </p>
              <p class="sdp-conditions" data-test="conditions">
                {{
                  conditionSummary(e.dir, valueLabel).join(' · ') || '没有条件：所有作品都用这条'
                }}
              </p>
              <p class="sdp-dim" data-test="naming">
                {{ namingOf(e)
                }}<template v-if="sizeText(e.dir)"> · 大小 {{ sizeText(e.dir) }}</template>
              </p>
            </div>
            <div class="sdp-row-actions">
              <button
                type="button"
                class="m-btn m-btn-sm m-btn-glass"
                data-action="edit"
                :disabled="!editable"
                @click="openEditor(e)"
              >
                <Icon name="edit" :size="14" />编辑
              </button>
              <button
                type="button"
                class="m-btn m-btn-sm m-btn-ghost"
                data-action="remove"
                :aria-label="`删除「${e.name}」`"
                :disabled="!editable"
                @click="onRemove(e)"
              >
                <Icon name="trash" :size="14" />
              </button>
            </div>
          </li>
        </ol>

        <SmartDirEditor
          v-if="reference"
          :open="editor.open"
          :entry="editor.entry"
          :entries="entries"
          :reference="reference"
          :dictionaries="dictionaries"
          :busy="saving"
          :error="saveError"
          @close="editor = { ...editor, open: false }"
          @save="onSave"
        />
      </template>
    </div>
  </main>
</template>

<style scoped>
.sdp-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px 24px;
  margin: 16px 0 14px;
}
.sdp-intro {
  min-width: 0;
  max-width: 720px;
}
.sdp-title {
  margin: 0 0 4px;
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--m-text);
}
.sdp-lead {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
.sdp-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.sdp-warnings {
  margin: 0 0 12px;
  padding: 8px 12px 8px 28px;
  border-radius: var(--radius-md);
  font-size: var(--fs-sm);
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 8%, transparent);
}
.sdp-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.sdp-rule {
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr) auto;
  align-items: start;
  gap: 12px;
  padding: 14px 16px;
}
.sdp-rank {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  font-size: var(--fs-sm);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.sdp-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.sdp-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}
.sdp-name {
  font-size: var(--fs-base);
  color: var(--m-text);
  overflow-wrap: anywhere;
}
.sdp-chip {
  padding: 1px 8px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  color: var(--m-text-2);
  background: var(--m-fill-2);
}
.sdp-priority,
.sdp-dim {
  font-size: var(--fs-xs);
  color: var(--m-text-3);
}
.sdp-path,
.sdp-conditions,
.sdp-main > .sdp-dim {
  margin: 0;
  overflow-wrap: anywhere;
}
.sdp-path {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-sm);
  color: var(--m-text);
}
.sdp-conditions {
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sdp-row-actions {
  display: flex;
  gap: 6px;
}
.sdp-diverged {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 18px 20px;
  font-size: var(--fs-sm);
  color: var(--m-text-2);
}
.sdp-diverged p {
  margin: 0;
}
.sdp-diverged-title {
  margin: 0;
  font-size: var(--fs-base);
  color: var(--m-text);
}
.sdp-diverged-actions {
  display: flex;
  gap: 8px;
  margin-top: 4px;
}
@media (max-width: 768px) {
  .sdp-rule {
    grid-template-columns: 28px minmax(0, 1fr);
  }
  .sdp-row-actions {
    grid-column: 2;
  }
}
</style>
