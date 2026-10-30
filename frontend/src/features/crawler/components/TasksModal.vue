<script setup lang="ts">
// features/crawler/components/TasksModal.vue —— 新建 / 编辑抓取任务
// 版式按任务本身的结构排：顶部一句话说明这个任务会做什么，下面依次是「抓哪里」（来源卡 + 各来源板块）、
// 「抓多少」（页数步进 + 标题关键词）、「什么时候抓」（频率分段）。外壳沿用通用 Modal，样式按 #taskModal 限定。

import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import Icon from '@/components/Icon.vue'
import Modal from '@/components/Modal.vue'
import { useCrawlerStore } from '../store'
import { sourceColor } from '../tasksPalette'
import { fmtFreq } from '../utils'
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

function setAllSections(source: string, all: boolean): void {
  form.value.sections_by_source = {
    ...form.value.sections_by_source,
    [source]: all ? [...(sectionsByCurrentSources.value[source] ?? [])] : [],
  }
}

function stepPageLimit(delta: number): void {
  pageLimitTouched.value = true
  const m = pageLimitMeta.value
  form.value.page_limit = Math.max(1, Math.min(m.max, (Number(form.value.page_limit) || m.default) + delta))
}

// 顶部一句话：这个任务会做什么（未选板块时规划器按默认板块抓，见 crawler/scheduler/planner.py）
const summary = computed(() => {
  const f = form.value
  if (!f.sources.length) return null
  // 板块名逐个不折行，只在名字之间换行（避免「4K原 / 版」这种断法）
  const scopes = f.sources.map((sid) => {
    const secs = f.sections_by_source[sid] ?? []
    const words = secs.length > 3 ? [...secs.slice(0, 3), `等 ${secs.length} 个板块`] : secs
    return { id: sid, label: sourceLabel(sid), color: sourceColor(sid), words: words.length ? words : ['默认板块'] }
  })
  return {
    when: f.freq === 'manual' ? '手动运行时' : fmtFreq(f.freq),
    scopes,
    pages: pageLimitMeta.value.supports ? `每次最多 ${f.page_limit || pageLimitMeta.value.default} 页` : '每次 1 页',
    filter: f.keywords.length ? `标题含 ${f.keywords.join(' / ')}` : '不过滤标题',
  }
})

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
    max-width="700px"
    :title="task ? '编辑任务' : '新建任务'"
    @close="emit('close')"
  >
    <section class="tm-summary" :style="{ '--c': summary?.scopes[0]?.color }" aria-live="polite">
      <div class="tm-eyebrow">这个任务会</div>
      <p v-if="summary" class="tm-sentence">
        <b>{{ summary.when }}</b>抓取
        <template v-for="(s, i) in summary.scopes" :key="s.id">
          <span v-if="i" class="tm-and">和</span>
          <span class="tm-src" :style="{ '--c': s.color }"><i></i>{{ s.label }}</span>的<b
            ><template v-for="(w, j) in s.words" :key="w"><template v-if="j">{{ w.startsWith('等 ') ? ' ' : '、' }}</template><span class="tm-word">{{ w }}</span></template></b
          >
        </template>
      </p>
      <p v-else class="tm-sentence is-empty">先选一个来源，这里会写出这个任务每次抓什么</p>
      <div v-if="summary" class="tm-facts">
        <span>{{ summary.pages }}</span>
        <span>{{ summary.filter }}</span>
      </div>
    </section>

    <div class="tm-field">
      <label class="tm-label" for="taskName">任务名称</label>
      <input v-model="form.name" class="tm-input" id="taskName" type="text" placeholder="例如：日常抓取国产新片" />
    </div>

    <div class="tm-field">
      <div class="tm-label">来源<span class="tm-label-hint">可多选</span></div>
      <div class="tm-sources" id="taskSources">
        <label
          v-for="s in sourcesList"
          :key="s.id"
          class="tm-source"
          :class="{ 'is-on': form.sources.includes(s.id) }"
          :style="{ '--c': sourceColor(s.id) }"
        >
          <input type="checkbox" :value="s.id" :checked="form.sources.includes(s.id)" @change="toggleSource(s.id)" />
          <span class="tm-source-dot" aria-hidden="true"></span>
          <span class="tm-source-name">{{ s.label }}</span>
          <span class="tm-source-meta">{{ (meta.sections_by_source?.[s.id] ?? []).length }} 个板块</span>
          <span class="tm-source-check" aria-hidden="true"><Icon name="check" :size="12" /></span>
        </label>
      </div>
    </div>

    <div class="tm-field">
      <div class="tm-label">板块<span class="tm-label-hint">不选就按来源的默认板块抓</span></div>
      <div id="taskSections" class="tm-sections">
        <div v-if="!form.sources.length" class="tm-empty">先在上面选来源</div>
        <div
          v-for="(sections, src) in sectionsByCurrentSources"
          v-else
          :key="src"
          class="tm-sec-block"
          :data-source="src"
          :style="{ '--c': sourceColor(String(src)) }"
        >
          <div class="tm-sec-head">
            <span class="tm-sec-src"><i aria-hidden="true"></i>{{ sourceLabel(String(src)) }}</span>
            <span class="tm-sec-count">已选 {{ (form.sections_by_source[src] ?? []).length }} / {{ sections.length }}</span>
            <span v-if="sections.length" class="tm-sec-acts">
              <button type="button" @click="setAllSections(String(src), true)">全选</button>
              <button type="button" @click="setAllSections(String(src), false)">清空</button>
            </span>
          </div>
          <div v-if="!sections.length" class="tm-empty">这个来源没有可选板块</div>
          <div v-else class="tm-chips">
            <label v-for="sec in sections" :key="sec" class="chip-check">
              <input
                type="checkbox"
                :value="sec"
                :data-source="src"
                :checked="isSectionChecked(String(src), sec)"
                @change="toggleSection(String(src), sec)"
              />
              <span><Icon class="chip-tick" name="check" :size="11" />{{ sec }}</span>
            </label>
          </div>
        </div>
      </div>
    </div>

    <div class="tm-row">
      <div class="tm-field">
        <label class="tm-label" for="taskPageLimit">每次抓几页</label>
        <div class="tm-stepper" :class="{ 'is-disabled': !pageLimitMeta.supports }">
          <button type="button" aria-label="少抓一页" :disabled="!pageLimitMeta.supports || form.page_limit <= 1" @click="stepPageLimit(-1)">−</button>
          <input
            v-model.number="form.page_limit"
            id="taskPageLimit"
            type="number"
            min="1"
            :max="pageLimitMeta.max"
            step="1"
            :disabled="!pageLimitMeta.supports"
            @input="onPageLimitInput"
          />
          <button type="button" aria-label="多抓一页" :disabled="!pageLimitMeta.supports || form.page_limit >= pageLimitMeta.max" @click="stepPageLimit(1)">+</button>
        </div>
        <div class="tm-hint" id="taskPageLimitHint">{{ pageLimitHint }}</div>
      </div>

      <div class="tm-field">
        <div class="tm-label">什么时候抓</div>
        <div class="tm-seg" role="radiogroup" aria-label="运行频率">
          <label v-for="f in FREQ_OPTIONS" :key="f.value" class="tm-seg-opt" :class="{ 'is-on': form.freq === f.value }" data-test="task-freq">
            <input type="radio" name="freq" :value="f.value" v-model="form.freq" />
            <span>{{ f.label }}</span>
          </label>
        </div>
      </div>
    </div>

    <div class="tm-field">
      <label class="tm-label" for="kwInput">标题关键词<span class="tm-label-hint">可选，标题含任一关键词才入库，留空不过滤</span></label>
      <div class="tm-kw">
        <span v-for="k in form.keywords" :key="k" class="kw-tag">
          {{ k }}
          <button type="button" class="kw-tag-x" :data-kw="k" :aria-label="`移除关键词 ${k}`" @click="removeKeyword(k)">×</button>
        </span>
        <input
          v-model="kwInput"
          class="kw-input"
          id="kwInput"
          type="text"
          :placeholder="form.keywords.length ? '继续添加' : '输入后按回车'"
          @keydown="onKwKeydown"
        />
      </div>
    </div>

    <template #footer>
      <div class="modal-footer-spread">
        <button v-if="task" class="btn btn-danger-ghost" id="btnDeleteTask" type="button" @click="onDelete">删除任务</button>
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

<style>
/* 外壳：与海报详情同一套深底、大圆角、无分隔线的页眉页脚。按 #taskModal 限定，不影响其它弹窗。
   --tm-* 是随主题切换的面、线、输入框底色，scoped 段统一用它们。 */
#taskModal.modal-overlay {
  background: rgba(5, 6, 8, 0.64);
  backdrop-filter: blur(14px) saturate(1.1);
  -webkit-backdrop-filter: blur(14px) saturate(1.1);
}
#taskModal > .modal {
  --tm-sheet: #141519;
  --tm-surface: rgba(255, 255, 255, 0.035);
  --tm-line: rgba(255, 255, 255, 0.07);
  --tm-line-strong: rgba(255, 255, 255, 0.14);
  --tm-field: rgba(255, 255, 255, 0.05);
  border: 0;
  border-radius: 20px;
  background: var(--tm-sheet);
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.08),
    0 40px 120px -20px rgba(0, 0, 0, 0.85);
}
#taskModal > .modal > .modal-header {
  border-bottom: 0;
  padding: 20px 24px 6px;
}
#taskModal > .modal > .modal-header h3 {
  font-size: 18px;
  letter-spacing: -0.01em;
}
#taskModal > .modal > .modal-body {
  padding: 12px 24px 8px;
}
#taskModal > .modal > .modal-footer {
  border-top: 0;
  padding: 14px 24px 20px;
}
:root[data-theme='light'] #taskModal.modal-overlay {
  background: rgba(238, 241, 245, 0.62);
}
:root[data-theme='light'] #taskModal > .modal {
  --tm-sheet: #fbfbfd;
  --tm-surface: rgba(15, 23, 42, 0.03);
  --tm-line: rgba(15, 23, 42, 0.08);
  --tm-line-strong: rgba(15, 23, 42, 0.16);
  --tm-field: #fff;
  box-shadow:
    0 0 0 1px rgba(15, 23, 42, 0.08),
    0 40px 100px -30px rgba(15, 23, 42, 0.35);
}
@media (max-width: 767px) {
  #taskModal.modal-overlay {
    padding: 0;
    align-items: flex-end;
  }
  #taskModal > .modal {
    max-height: 94dvh;
    border-radius: 18px 18px 0 0;
  }
  #taskModal > .modal > .modal-header,
  #taskModal > .modal > .modal-body,
  #taskModal > .modal > .modal-footer {
    padding-left: 18px;
    padding-right: 18px;
  }
}
@media (prefers-reduced-transparency: reduce) {
  #taskModal.modal-overlay {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
    background: rgba(5, 6, 8, 0.9);
  }
}
</style>

<style scoped>
/* 顶部一句话：来源色晕 + 发丝边，和任务卡同一套光感 */
.tm-summary {
  --c: var(--accent);
  position: relative;
  padding: 16px 18px 14px;
  margin-bottom: 20px;
  border-radius: 16px;
  border: 1px solid transparent;
  background:
    radial-gradient(220px 90px at 0% 0%, color-mix(in srgb, var(--c) var(--tm-glow, 13%), transparent), transparent 80%) padding-box,
    var(--tm-summary-bg, linear-gradient(180deg, var(--tm-surface), var(--tm-surface))) padding-box,
    linear-gradient(135deg, color-mix(in srgb, var(--c) var(--tm-edge, 45%), transparent), var(--tm-line) 28%, var(--tm-line)) border-box;
  transition: background var(--motion-base) var(--easing);
}
:root[data-theme='light'] .tm-summary {
  --tm-glow: 8%;
  --tm-edge: 35%;
  --tm-summary-bg: linear-gradient(180deg, #fff, #fafbfd);
  box-shadow: 0 16px 36px -28px rgba(15, 23, 42, 0.35);
}
.tm-word {
  display: inline-block;
  white-space: nowrap;
}
.tm-eyebrow {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.12em;
  color: var(--text-faint);
  margin-bottom: 6px;
}
.tm-sentence {
  font-size: 15px;
  line-height: 1.75;
  color: var(--text-secondary, var(--muted));
}
.tm-sentence b {
  color: var(--text);
  font-weight: 600;
  margin: 0 3px;
}
.tm-sentence.is-empty {
  color: var(--text-faint);
}
.tm-src {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 0 3px;
  padding: 1px 9px;
  border-radius: 999px;
  font-weight: 600;
  color: var(--text);
  background: color-mix(in srgb, var(--c) 16%, transparent);
}
.tm-src i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--c);
  box-shadow: 0 0 8px var(--c);
}
.tm-and {
  margin: 0 2px;
}
.tm-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}
.tm-facts span {
  font-size: 12px;
  color: var(--muted);
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--tm-field);
  box-shadow: inset 0 0 0 1px var(--tm-line);
}
.tm-field {
  margin-bottom: 20px;
  min-width: 0;
}
.tm-label {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
  margin-bottom: 8px;
}
.tm-label-hint {
  font-size: 12px;
  font-weight: 400;
  color: var(--text-faint);
}
.tm-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--text-faint);
}
.tm-input {
  width: 100%;
  height: 42px;
  padding: 0 14px;
  border-radius: 12px;
  border: 0;
  background: var(--tm-field);
  box-shadow: inset 0 0 0 1px var(--tm-line);
  color: var(--text);
  font-size: 14px;
  transition: box-shadow var(--motion-fast) var(--easing);
}
.tm-input:focus {
  outline: none;
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--accent) 70%, transparent),
    0 0 0 4px color-mix(in srgb, var(--accent) 14%, transparent);
}
/* 来源卡：选中时来源色描边 + 角落色晕 */
.tm-sources {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
}
.tm-source {
  --c: var(--accent);
  position: relative;
  display: grid;
  grid-template-columns: auto 1fr;
  column-gap: 10px;
  row-gap: 2px;
  align-items: center;
  padding: 12px 14px;
  border-radius: 14px;
  cursor: pointer;
  user-select: none;
  background: var(--tm-surface);
  box-shadow: inset 0 0 0 1px var(--tm-line);
  transition:
    box-shadow var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.tm-source input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.tm-source:hover {
  box-shadow: inset 0 0 0 1px var(--tm-line-strong);
}
.tm-source.is-on {
  background:
    radial-gradient(160px 80px at 0% 0%, color-mix(in srgb, var(--c) 20%, transparent), transparent 75%),
    var(--tm-surface);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 60%, transparent);
}
.tm-source:focus-within {
  outline: 2px solid color-mix(in srgb, var(--c) 70%, transparent);
  outline-offset: 2px;
}
.tm-source-dot {
  grid-row: span 2;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--c);
  box-shadow: 0 0 10px color-mix(in srgb, var(--c) 70%, transparent);
}
.tm-source-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.tm-source-meta {
  font-size: 12px;
  color: var(--text-faint);
}
.tm-source-check {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 18px;
  height: 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  color: #0d0e12;
  background: var(--c);
  opacity: 0;
  transform: scale(0.6);
  transition:
    opacity var(--motion-fast) var(--easing),
    transform var(--motion-fast) var(--easing);
}
.tm-source.is-on .tm-source-check {
  opacity: 1;
  transform: none;
}
/* 板块：按来源分块，块头带已选计数与全选 / 清空 */
.tm-sections {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.tm-sec-block {
  --c: var(--accent);
  padding: 12px 14px 14px;
  border-radius: 14px;
  background: var(--tm-surface);
  box-shadow: inset 0 0 0 1px var(--tm-line);
}
.tm-sec-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  font-size: 12px;
}
.tm-sec-src {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.tm-sec-src i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--c);
}
.tm-sec-count {
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.tm-sec-acts {
  margin-left: auto;
  display: flex;
  gap: 2px;
}
.tm-sec-acts button {
  padding: 3px 8px;
  border-radius: 8px;
  color: var(--muted);
  background: transparent;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.tm-sec-acts button:hover {
  color: var(--text);
  background: var(--tm-field);
}
.tm-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip-check {
  cursor: pointer;
  user-select: none;
}
.chip-check input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.chip-check span {
  display: inline-flex;
  align-items: center;
  gap: 0;
  padding: 6px 12px;
  border-radius: 999px;
  font-size: 13px;
  color: var(--muted);
  background: var(--tm-field);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing),
    gap var(--motion-fast) var(--easing);
}
.chip-check:hover span {
  color: var(--text);
}
.chip-check input:checked + span {
  gap: 5px;
  color: var(--text);
  background: color-mix(in srgb, var(--c) 20%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 55%, transparent);
}
.chip-check input:focus-visible + span {
  outline: 2px solid color-mix(in srgb, var(--c) 70%, transparent);
  outline-offset: 2px;
}
.chip-tick {
  width: 0;
  opacity: 0;
  color: var(--c);
  transition:
    width var(--motion-fast) var(--easing),
    opacity var(--motion-fast) var(--easing);
}
.chip-check input:checked + span .chip-tick {
  width: 11px;
  opacity: 1;
}
.tm-empty {
  padding: 14px;
  border-radius: 12px;
  font-size: 13px;
  color: var(--text-faint);
  text-align: center;
  background: var(--tm-surface);
}
.tm-row {
  display: grid;
  grid-template-columns: minmax(0, 200px) minmax(0, 1fr);
  gap: 16px;
}
.tm-stepper {
  display: flex;
  align-items: center;
  height: 42px;
  border-radius: 12px;
  background: var(--tm-field);
  box-shadow: inset 0 0 0 1px var(--tm-line);
  overflow: hidden;
}
.tm-stepper button {
  width: 40px;
  height: 100%;
  flex: none;
  font-size: 18px;
  color: var(--muted);
  background: transparent;
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.tm-stepper button:hover:not(:disabled) {
  color: var(--text);
  background: var(--tm-surface);
}
.tm-stepper button:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.tm-stepper input {
  flex: 1;
  min-width: 0;
  height: 100%;
  border: 0;
  background: transparent;
  text-align: center;
  font-size: 17px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text);
  appearance: textfield;
  -moz-appearance: textfield;
}
.tm-stepper input::-webkit-outer-spin-button,
.tm-stepper input::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.tm-stepper input:focus {
  outline: none;
}
.tm-stepper:focus-within {
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--accent) 70%, transparent),
    0 0 0 4px color-mix(in srgb, var(--accent) 14%, transparent);
}
.tm-stepper.is-disabled {
  opacity: 0.55;
}
.tm-kw {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-height: 42px;
  padding: 6px 10px;
  border-radius: 12px;
  background: var(--tm-field);
  box-shadow: inset 0 0 0 1px var(--tm-line);
}
.tm-kw:focus-within {
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--accent) 70%, transparent),
    0 0 0 4px color-mix(in srgb, var(--accent) 14%, transparent);
}
.kw-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 4px 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text);
  background: color-mix(in srgb, #fbbf24 18%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, #fbbf24 40%, transparent);
}
.kw-tag-x {
  width: 18px;
  height: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  font-size: 14px;
  line-height: 1;
  color: var(--muted);
  background: transparent;
}
.kw-tag-x:hover,
.kw-tag-x:focus-visible {
  color: var(--text);
  background: var(--tm-surface);
  outline: none;
}
.kw-input {
  flex: 1;
  min-width: 90px;
  height: 28px;
  border: 0;
  background: transparent;
  color: var(--text);
  font-size: 14px;
}
.kw-input:focus {
  outline: none;
}
/* 频率：分段控件，选中段是一块发光的实底 */
.tm-seg {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 4px;
  padding: 4px;
  border-radius: 14px;
  background: var(--tm-field);
  box-shadow: inset 0 0 0 1px var(--tm-line);
}
.tm-seg-opt {
  position: relative;
  cursor: pointer;
  user-select: none;
}
.tm-seg-opt input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}
.tm-seg-opt span {
  display: block;
  padding: 9px 0;
  border-radius: 10px;
  text-align: center;
  font-size: 13px;
  color: var(--muted);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.tm-seg-opt:hover span {
  color: var(--text);
}
.tm-seg-opt.is-on span {
  color: #0d0e12;
  font-weight: 600;
  background: linear-gradient(180deg, var(--accent-2, #ffb347), var(--accent));
  box-shadow: 0 6px 18px -6px color-mix(in srgb, var(--accent) 70%, transparent);
}
.tm-seg-opt input:focus-visible + span {
  outline: 2px solid color-mix(in srgb, var(--accent) 70%, transparent);
  outline-offset: 2px;
}
/* 页脚：删除靠左，取消 / 保存靠右；没有删除按钮时右组靠 margin-left:auto 仍贴右 */
.modal-footer-spread {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
}
.modal-footer-right {
  margin-left: auto;
  display: flex;
  gap: 10px;
}
@media (max-width: 767px) {
  .tm-row {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }
  .tm-sources {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .tm-seg-opt span {
    padding: 9px 2px;
  }
}
</style>
