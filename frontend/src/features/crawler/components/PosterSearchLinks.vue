<script setup lang="ts">
// features/crawler/components/PosterSearchLinks.vue —— 外部站查找：降级为一行文字链接
// 番号优先、缺则按标题（文案写明「按标题查找」，避免误以为是精确匹配）；都没有则整行不渲染。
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
  return (
    value
      .split(/[,，、/|;；]+/)
      .map((part) => part.trim())
      .find((part) => part.length > 0) ?? ''
  )
}

const numberTerm = computed(() => firstNumberAlias(props.number || ''))
const term = computed(() => numberTerm.value || (props.title || '').trim())
const label = computed(() => (numberTerm.value ? '在其他站点查找' : '按标题查找'))

// providers 缺失（undefined）回退默认；显式空数组保持空（用户清空，隐藏查找行）。
const effectiveProviders = computed<SearchProvider[]>(() =>
  props.providers === undefined ? [...DEFAULT_SEARCH_PROVIDERS] : normalizeSearchProviders(props.providers),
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
    <span class="poster-search-label">{{ label }}</span>
    <a
      v-for="link in links"
      :key="link.name"
      class="poster-search-link"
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
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 14px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.poster-search-link {
  color: var(--muted);
  text-decoration: none;
}
.poster-search-link:hover {
  color: var(--text);
  text-decoration: underline;
  text-underline-offset: 3px;
}
</style>
