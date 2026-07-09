<script setup lang="ts">
// features/crawler/components/PosterSearchLinks.vue —— 右列外部站搜索 chips
// 关于这一部影片的只读跳转：番号优先、缺则标题兜底、都无则整行不渲染。
// 安全渲染：<a target=_blank rel=noopener noreferrer>，绝不 innerHTML 拼外链。

import { computed } from 'vue'
import {
  DEFAULT_SEARCH_PROVIDERS,
  buildSearchUrl,
  normalizeSearchProviders,
  safeExternalUrl,
  type SearchProvider,
} from '../searchProviders'

interface Props {
  number?: string
  title?: string
  /** 可配置搜索站点；未传（undefined）回退默认，显式空数组视为清空、不渲染。 */
  providers?: SearchProvider[]
}
const props = withDefaults(defineProps<Props>(), { number: '', title: '' })

function firstNumberAlias(value: string): string {
  return value
    .split(/[,，、\/|;；]+/)
    .map((part) => part.trim())
    .find((part) => part.length > 0) ?? ''
}

const term = computed(() => firstNumberAlias(props.number || '') || (props.title || '').trim())

// providers 缺失（undefined）回退默认；显式空数组保持空（用户清空，隐藏搜索块）。
const effectiveProviders = computed<SearchProvider[]>(() =>
  props.providers === undefined
    ? [...DEFAULT_SEARCH_PROVIDERS]
    : normalizeSearchProviders(props.providers),
)

const links = computed(() => {
  if (!term.value) return []
  const out: Array<{ name: string; href: string }> = []
  for (const p of effectiveProviders.value) {
    const href = safeExternalUrl(buildSearchUrl(p.url, term.value))
    if (href) out.push({ name: p.name, href })
  }
  return out
})
</script>

<template>
  <div v-if="links.length" class="poster-search-links">
    <span class="poster-search-label">外部搜索</span>
    <a
      v-for="link in links"
      :key="link.name"
      class="poster-search-chip"
      :href="link.href"
      target="_blank"
      rel="noopener noreferrer"
    >
      {{ link.name }}
    </a>
  </div>
</template>

<style scoped>
.poster-search-links {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.poster-search-label {
  font-size: var(--fs-xs);
  color: var(--muted);
}
.poster-search-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  font-size: var(--fs-xs);
  border-radius: var(--radius-pill, 999px);
  border: 1px solid var(--border);
  color: var(--text);
  background: rgba(255, 255, 255, 0.04);
  text-decoration: none;
  transition: border-color var(--motion-fast, 0.15s) var(--easing, ease);
}
.poster-search-chip:hover {
  border-color: var(--accent);
}
</style>
