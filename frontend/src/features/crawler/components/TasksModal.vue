<script setup lang="ts">
// features/crawler/components/TasksModal.vue —— 旧版蓝本：static/admin_crawler/src/pages/tasks/modal.js
// 结构：.modal-overlay#taskModal > .modal.modal-md > [modal-header + modal-body + modal-footer.modal-footer-spread]

import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import Modal from '@/components/Modal.vue'
import { useCrawlerStore } from '../store'
import type { SourceMeta, Task, TaskFreq } from '../api'

interface Props {
  open: boolean
  task: Task | null
}
const props = defineProps<Props>()
const emit = defineEmits<{ close: []; saved: [] }>()

const store = useCrawlerStore()
const toast = useToast()
const { confirm } = useConfirm()
const { meta } = storeToRefs(store)

const FREQ_OPTIONS: Array<{ value: TaskFreq; label: string }> = [
  { value: 'hourly', label: '每小时' },
  { value: 'daily', label: '每天' },
  { value: 'weekly', label: '每周' },
  { value: 'manual', label: '仅手动' },
]

interface FormState {
  name: string
  sources: string[]
  sections_by_source: Record<string, string[]>
  keywords: string[]
  freq: TaskFreq
  page_limit: number
}

const empty: FormState = {
  name: '',
  sources: [],
  sections_by_source: {},
  keywords: [],
  freq: 'daily',
  page_limit: 1,
}

const form = ref<FormState>({ ...empty })
const kwInput = ref('')
const saving = ref(false)
// 新建任务的页数跟随来源默认值（后端 default_page_limit），用户改过页数或来源后不再自动覆盖
const pageLimitTouched = ref(false)
const sourcesTouched = ref(false)

function pageLimitFor(sourceIds: string[]): { max: number; default: number; supports: boolean; label: string } {
  const all = meta.value.sources ?? []
  const metas = sourceIds.map((s) => all.find((x) => x.id === s)).filter(Boolean) as SourceMeta[]
  const supported = metas.filter((s) => s.supports_page_limit)
  if (!supported.length) {
    return { max: 1, default: 1, supports: false, label: metas[0]?.label || sourceIds[0] || '' }
  }
  const max = Math.max(1, Math.min(...supported.map((s) => Number(s.max_page_limit ?? 1))))
  return {
    max,
    default: Math.max(1, Math.min(max, Number(supported[0].default_page_limit ?? 1))),
    supports: true,
    label: supported[0].label || supported[0].id || '',
  }
}

function defaultSources(): string[] {
  const def = (meta.value.defaults?.source as string) ?? ''
  return def ? [def] : []
}

function readForm(t: Task | null): FormState {
  if (!t) {
    const sources = defaultSources()
    return { ...empty, sources, page_limit: pageLimitFor(sources).default }
  }
  return {
    name: t.name,
    sources: [...(t.sources ?? [])],
    sections_by_source: { ...(t.sections_by_source as Record<string, string[]>) },
    keywords: [...(t.keywords ?? [])],
    freq: t.freq,
    page_limit: typeof t.page_limit === 'number' ? t.page_limit : 1,
  }
}

watch(
  () => [props.open, props.task],
  () => {
    if (props.open) {
      form.value = readForm(props.task)
      kwInput.value = ''
      pageLimitTouched.value = false
      sourcesTouched.value = false
    }
  },
  { immediate: true },
)

// 弹窗先于 meta 打开时（首次进入任务页、网络慢），meta 到了再补上默认来源
watch(
  () => meta.value.defaults?.source,
  () => {
    if (props.open && !props.task && !sourcesTouched.value && !form.value.sources.length) {
      form.value.sources = defaultSources()
    }
  },
)

const sourcesList = computed<SourceMeta[]>(() => meta.value.sources ?? [])
const sectionsByCurrentSources = computed<Record<string, string[]>>(() => {
  const out: Record<string, string[]> = {}
  for (const sid of form.value.sources) {
    out[sid] = meta.value.sections_by_source?.[sid] ?? []
  }
  return out
})

const pageLimitMeta = computed(() => pageLimitFor(form.value.sources))

const pageLimitHint = computed(() =>
  pageLimitMeta.value.supports
    ? `${pageLimitMeta.value.label || '当前来源'} 默认 ${pageLimitMeta.value.default} 页，最多 ${pageLimitMeta.value.max} 页。`
    : '当前来源不支持分页抓取，保存时固定为 1 页。',
)

watch(pageLimitMeta, (m) => {
  if (!m.supports) form.value.page_limit = 1
  else if (!props.task && !pageLimitTouched.value) form.value.page_limit = m.default
  else form.value.page_limit = Math.max(1, Math.min(m.max, form.value.page_limit || m.default))
})

function onPageLimitInput(): void {
  pageLimitTouched.value = true
}

function sourceLabel(id: string): string {
  return sourcesList.value.find((x) => x.id === id)?.label || id
}

function toggleSource(id: string): void {
  sourcesTouched.value = true
  const set = new Set(form.value.sources)
  if (set.has(id)) {
    set.delete(id)
    delete form.value.sections_by_source[id]
  } else {
    set.add(id)
  }
  form.value.sources = Array.from(set)
}

function isSectionChecked(source: string, section: string): boolean {
  return (form.value.sections_by_source[source] ?? []).includes(section)
}

function toggleSection(source: string, section: string): void {
  const cur = new Set(form.value.sections_by_source[source] ?? [])
  if (cur.has(section)) cur.delete(section)
  else cur.add(section)
  form.value.sections_by_source = {
    ...form.value.sections_by_source,
    [source]: Array.from(cur),
  }
}

function onKwKeydown(e: KeyboardEvent): void {
  if (e.key !== 'Enter') return
  e.preventDefault()
  const k = kwInput.value.trim()
  if (!k || form.value.keywords.includes(k)) {
    kwInput.value = ''
    return
  }
  form.value.keywords = [...form.value.keywords, k]
  kwInput.value = ''
}

function removeKeyword(k: string): void {
  form.value.keywords = form.value.keywords.filter((x) => x !== k)
}

async function onSave(): Promise<void> {
  const name = form.value.name.trim()
  if (!name) {
    toast.error('请输入任务名称')
    return
  }
  if (!form.value.sources.length) {
    toast.error('请至少选择一个来源')
    return
  }
  saving.value = true
  try {
    const payload = {
      id: props.task?.id,
      name,
      sources: form.value.sources,
      sections_by_source: form.value.sections_by_source,
      keywords: form.value.keywords.slice(),
      page_limit: form.value.page_limit,
      freq: form.value.freq,
    } as unknown as Task
    const r = await store.upsertTask(payload)
    if (r.ok) {
      toast.success(props.task ? '已更新任务' : '已创建任务')
      emit('saved')
      emit('close')
    } else {
      toast.error(`保存失败：${r.detail ?? ''}`)
    }
  } finally {
    saving.value = false
  }
}

async function onDelete(): Promise<void> {
  if (!props.task) return
  const ok = await confirm({
    title: '确认删除这个任务？',
    message: '此操作不可撤销。',
    okText: '删除',
    danger: true,
  })
  if (!ok) return
  const r = await store.deleteTask(props.task.id)
  if (r.ok) {
    toast.success('已删除任务')
    emit('saved')
    emit('close')
  } else {
    toast.error(`删除失败：${r.detail ?? ''}`)
  }
}
</script>

<template>
  <Modal
    :open="open"
    id="taskModal"
    feature="crawler"
    :title="task ? '编辑任务' : '新建任务'"
    @close="emit('close')"
  >
    <div class="form-group">
      <label class="form-label" for="taskName">任务名称</label>
      <input
        v-model="form.name"
        class="form-input"
        id="taskName"
        type="text"
        placeholder="例如：日常抓取国产新片"
      />
    </div>

    <div class="form-group">
      <label class="form-label">来源</label>
      <div class="chip-group" id="taskSources">
        <label v-for="s in sourcesList" :key="s.id" class="chip-check">
          <input
            type="checkbox"
            :value="s.id"
            :checked="form.sources.includes(s.id)"
            @change="toggleSource(s.id)"
          />
          <span>{{ s.label }}</span>
        </label>
      </div>
    </div>

    <div class="form-group">
      <label class="form-label">板块</label>
      <div class="chip-group" id="taskSections">
        <div v-if="!form.sources.length" class="form-hint">请先选择来源</div>
        <template v-else>
          <div
            v-for="(sections, src) in sectionsByCurrentSources"
            :key="src"
            class="source-section-block"
            :data-source="src"
          >
            <div class="form-label">{{ sourceLabel(String(src)) }}</div>
            <div v-if="!sections.length" class="form-hint">当前来源暂无可选板块</div>
            <div v-else class="chip-group">
              <label v-for="sec in sections" :key="sec" class="chip-check">
                <input
                  type="checkbox"
                  :value="sec"
                  :data-source="src"
                  :checked="isSectionChecked(String(src), sec)"
                  @change="toggleSection(String(src), sec)"
                />
                <span>{{ sec }}</span>
              </label>
            </div>
          </div>
        </template>
      </div>
    </div>

    <div class="form-group">
      <label class="form-label" for="taskPageLimit">抓取页数</label>
      <input
        v-model.number="form.page_limit"
        class="form-input"
        id="taskPageLimit"
        type="number"
        min="1"
        :max="pageLimitMeta.max"
        step="1"
        :disabled="!pageLimitMeta.supports"
        @input="onPageLimitInput"
      />
      <div class="form-hint" id="taskPageLimitHint">{{ pageLimitHint }}</div>
    </div>

    <div class="form-group">
      <label class="form-label" for="kwInput">关键词（可选）</label>
      <div class="kw-input-wrap">
        <div class="kw-tags" id="kwTags">
          <span v-for="k in form.keywords" :key="k" class="kw-tag">
            #{{ k }}
            <button
              type="button"
              class="kw-tag-x"
              :data-kw="k"
              :aria-label="`移除关键词 ${k}`"
              @click="removeKeyword(k)"
            >
              ×
            </button>
          </span>
        </div>
        <input
          v-model="kwInput"
          class="form-input kw-input"
          id="kwInput"
          type="text"
          placeholder="输入关键词后按回车"
          @keydown="onKwKeydown"
        />
      </div>
    </div>

    <div class="form-group">
      <label class="form-label">运行频率</label>
      <div class="radio-group">
        <label v-for="f in FREQ_OPTIONS" :key="f.value" class="radio-option">
          <input type="radio" name="freq" :value="f.value" v-model="form.freq" />
          <span>{{ f.label }}</span>
        </label>
      </div>
    </div>

    <template #footer>
      <div class="modal-footer-spread">
        <button
          v-if="task"
          class="btn btn-danger-ghost"
          id="btnDeleteTask"
          type="button"
          @click="onDelete"
        >
          删除
        </button>
        <span v-else style="display: none"></span>
        <div class="modal-footer-right">
          <button class="btn btn-secondary" type="button" @click="emit('close')">取消</button>
          <button
            class="btn btn-primary"
            id="btnSaveTask"
            type="button"
            :disabled="saving"
            @click="onSave"
          >
            {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </template>
  </Modal>
</template>

<style scoped>
/* 任务编辑弹层私有样式（从 crawler.css forms/modals 段迁入，去 .legacy-page-crawler 前缀）。
   .chip-group/.chip-check 来源&分区多选 + .kw-* 关键词标签 + .modal-footer 对齐变体。
   .modal/.modal-header|body|footer 容器与 .radio-* / .form-* 原子仍由 crawler.css 全局提供（多组件共享）。 */
.chip-group {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.chip-check {
  cursor: pointer;
  user-select: none;
}
.chip-check input {
  display: none;
}
.chip-check span {
  display: inline-block;
  padding: 7px 14px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  color: var(--muted);
  transition: all var(--motion-fast) var(--easing);
}
.chip-check:hover span {
  border-color: rgba(255, 255, 255, 0.2);
  color: var(--text);
}
.chip-check input:checked + span {
  background: color-mix(in srgb, var(--accent) 18%, transparent);
  border-color: var(--accent);
  color: var(--accent-text);
}
.kw-input-wrap {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.kw-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.kw-tags:empty {
  display: none;
}
.kw-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  background: color-mix(in srgb, var(--accent-2) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent-2) 30%, transparent);
  border-radius: var(--radius-pill);
  font-size: var(--fs-sm);
  color: #f5c542;
}
.kw-tag-x {
  cursor: pointer;
  font-size: var(--fs-md);
  line-height: 1;
  opacity: 0.7;
  background: transparent;
  border: none;
  padding: 2px;
  margin: -2px -2px -2px 0;
  color: inherit;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 4px;
}
.kw-tag-x:hover {
  opacity: 1;
}
.kw-tag-x:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
  opacity: 1;
}
/* footer 插槽内的两端对齐布局：左删除、右取消/保存。基座 .modal-footer 默认右对齐，
   这里用一个铺满宽度的 flex 行覆盖。 */
.modal-footer-spread {
  display: flex;
  width: 100%;
  justify-content: space-between;
  align-items: center;
}
.modal-footer-right {
  display: flex;
  gap: 10px;
}
</style>
