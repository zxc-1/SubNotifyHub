// features/crawler/searchProviders.ts —— 外部站搜索 provider 常量
// 结构沿用 userscript 的 setting.list：[name, urlTemplate]，urlTemplate 用 %s 占位。
// 首版为前端常量，后续可迁到 settings.load/save 做可配置化。

export interface SearchProvider {
  name: string
  /** URL 模板，%s 处替换为已编码的搜索词（番号优先，缺则标题） */
  url: string
}

export const SEARCH_PROVIDERS: readonly SearchProvider[] = [
  { name: 'JavDB', url: 'https://javdb.com/search?q=%s&f=all' },
  { name: 'JavBus', url: 'https://www.javbus.com/search/%s' },
  { name: 'JavLib', url: 'https://www.javlibrary.com/cn/vl_searchbyid.php?keyword=%s' },
  { name: 'missav', url: 'https://missav.com/search/%s' },
] as const

/** 用已编码搜索词填充模板；term 必须为原始词，本函数负责 encodeURIComponent。 */
export function buildSearchUrl(template: string, term: string): string {
  return template.replace('%s', encodeURIComponent(term))
}
