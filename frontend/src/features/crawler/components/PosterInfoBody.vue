<script setup lang="ts">
// features/crawler/components/PosterInfoBody.vue —— 详情资料两栏
// 左：简介（超过 3 行折叠，第三方简介缺失时回退本地 desc）· 演员 · 标签（本地在前，第三方只补充）
// 右：长尾资料 导演 / 片商 / 发行商 / 系列 / 资料页。番号、评分、发行、时长归 hero；来源、板块、TID 归页脚。
// 单字段缺失整行不显示；两栏都空时整块不渲染。

import { computed, nextTick, onMounted, ref, watch } from 'vue'
import Icon from '@/components/Icon.vue'
import type { PosterDetail } from '../api'
import { providerDisplayLabel } from '../utils'
import { safeExternalUrl } from '../searchProviders'

const props = defineProps<{ detail: PosterDetail | null }>()

const ext = computed(() => props.detail?.externalMeta ?? null)

function uniqText(...lists: Array<unknown[] | undefined>): string[] {
  const out: string[] = []
  for (const list of lists) {
    if (!Array.isArray(list)) continue
    for (const item of list) {
      const text = String(item ?? '').trim()
      if (text && !out.includes(text)) out.push(text)
    }
  }
  return out
}

const summary = computed(() => String(ext.value?.summary || props.detail?.desc || '').trim())
const actors = computed(() => uniqText(ext.value?.actors))
const tags = computed(() => uniqText(props.detail?.tags, ext.value?.tags))

type Fact = { k: string; v: string; href?: string }
const facts = computed<Fact[]>(() => {
  const e = ext.value
  if (!e) return []
  const out: Fact[] = []
  if (e.director) out.push({ k: '导演', v: String(e.director) })
  if (e.studio) out.push({ k: '片商', v: String(e.studio) })
  if (e.label) out.push({ k: '发行商', v: String(e.label) })
  if (e.series) out.push({ k: '系列', v: String(e.series) })
  const href = safeExternalUrl(String(e.providerUrl || '').trim())
  if (href) out.push({ k: '资料页', v: providerDisplayLabel(e.provider) || '第三方资料页', href })
  return out
})

const hasLeft = computed(() => Boolean(summary.value) || actors.value.length > 0 || tags.value.length > 0)
const hasRight = computed(() => facts.value.length > 0)

// 简介折叠：渲染后量一次真实高度，超出 3 行才给「展开」。
const summaryEl = ref<HTMLElement | null>(null)
const expanded = ref(false)
const clamped = ref(false)
function measure(): void {
  const el = summaryEl.value
  clamped.value = Boolean(el && el.scrollHeight > el.clientHeight + 1)
}
watch(summary, async () => {
  expanded.value = false
  await nextTick()
  measure()
})
onMounted(measure)
</script>

<template>
  <section v-if="hasLeft || hasRight" class="poster-info" :class="{ 'is-single': !hasRight || !hasLeft }">
    <div v-if="hasLeft" class="poster-info-main">
      <template v-if="summary">
        <p ref="summaryEl" class="poster-summary" :class="{ 'is-open': expanded }">{{ summary }}</p>
        <button v-if="clamped || expanded" type="button" class="poster-more" @click="expanded = !expanded">
          {{ expanded ? '收起' : '展开' }}
        </button>
      </template>
      <template v-if="actors.length">
        <div class="poster-cap">演员</div>
        <div class="poster-cast">
          <span v-for="a in actors" :key="a" class="poster-actor-chip">{{ a }}</span>
        </div>
      </template>
      <template v-if="tags.length">
        <div class="poster-cap">标签</div>
        <div class="poster-tags">
          <span v-for="t in tags" :key="t" class="poster-tag-chip">{{ t }}</span>
        </div>
      </template>
    </div>
    <dl v-if="hasRight" class="poster-meta-rows">
      <template v-for="f in facts" :key="f.k">
        <dt>{{ f.k }}</dt>
        <dd>
          <a v-if="f.href" :href="f.href" target="_blank" rel="noopener noreferrer">
            {{ f.v }} <Icon name="external" :size="12" />
          </a>
          <template v-else>{{ f.v }}</template>
        </dd>
      </template>
    </dl>
  </section>
</template>

<style scoped>
.poster-info {
  display: grid;
  grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr);
  gap: 40px;
}
.poster-info.is-single {
  grid-template-columns: minmax(0, 1fr);
}
.poster-summary {
  font-size: var(--fs-md);
  line-height: 1.75;
  color: var(--muted);
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.poster-summary.is-open {
  display: block;
  -webkit-line-clamp: unset;
  line-clamp: unset;
}
.poster-more {
  margin-top: 4px;
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text);
}
.poster-cap {
  margin: 20px 0 8px;
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--text-faint);
}
.poster-info-main > .poster-cap:first-child {
  margin-top: 0;
}
.poster-cast {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  font-size: var(--fs-md);
  color: var(--text);
}
.poster-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.poster-tag-chip {
  height: 26px;
  padding: 0 10px;
  display: inline-flex;
  align-items: center;
  border-radius: 7px;
  font-size: var(--fs-sm);
  color: var(--muted);
  background: var(--surface-2);
}
.poster-meta-rows {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 12px 18px;
  align-content: start;
  font-size: var(--fs-base);
}
.poster-meta-rows dt {
  color: var(--text-faint);
}
.poster-meta-rows dd {
  color: var(--text);
  overflow-wrap: anywhere;
}
.poster-meta-rows a {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--text);
  text-decoration: underline;
  text-decoration-color: var(--border-strong);
  text-underline-offset: 3px;
}
@media (max-width: 767px) {
  .poster-info {
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
  }
}
</style>
