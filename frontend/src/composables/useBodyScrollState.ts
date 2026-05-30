// composables/useBodyScrollState.ts —— 把 window.scrollY 映射到 body 状态 class
// 旧版 admin_{dashboard,hotlist,config,dedup,crawler}/src/main.js 各自监听 scroll，
// > 8 写 body.scrolled（驱动 shell-v2/topbar.css 与各 bundle 的 .topbar 反馈），
// > 120 写 body.header-compact（驱动 crawler.bundle.css 的 page-title 压缩态）。
// SPA 这边在 App.vue 全局装 scrolled，TasksPage 单独叠加 compact。

import { onBeforeUnmount, onMounted } from 'vue'

export interface BodyScrollStateOpts {
  /** body.scrolled 阈值；传 null 不维护该 class */
  scrolled?: number | null
  /** body.header-compact 阈值；传 null 不维护该 class */
  compact?: number | null
}

export function useBodyScrollState(opts: BodyScrollStateOpts = {}): void {
  const scrolled = opts.scrolled === undefined ? 8 : opts.scrolled
  const compact = opts.compact === undefined ? null : opts.compact

  function apply(): void {
    const y = window.scrollY
    if (scrolled !== null) {
      document.body.classList.toggle('scrolled', y > scrolled)
    }
    if (compact !== null) {
      document.body.classList.toggle('header-compact', y > compact)
    }
  }

  onMounted(() => {
    apply()
    window.addEventListener('scroll', apply, { passive: true })
  })

  onBeforeUnmount(() => {
    window.removeEventListener('scroll', apply)
    // 卸载时只清自己维护的 class，避免误伤其他调用方
    if (scrolled !== null) document.body.classList.remove('scrolled')
    if (compact !== null) document.body.classList.remove('header-compact')
  })
}
