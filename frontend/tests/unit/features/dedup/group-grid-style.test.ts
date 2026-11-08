import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const read = (p: string) => readFileSync(join(process.cwd(), p), 'utf-8')

describe('GroupGrid poster styles', () => {
  it('海报图铺满 2:3 画框（不留白、不变形）', () => {
    const css = read('src/features/media/media.css')
    const imgRule = css.match(/\.m-poster img\s*\{([^}]*)\}/s)?.[1] ?? ''

    expect(css).toMatch(/\.m-poster\s*\{[^}]*aspect-ratio:\s*2 \/ 3/s)
    expect(imgRule).toMatch(/width:\s*100%/)
    expect(imgRule).toMatch(/height:\s*100%/)
    expect(imgRule).toMatch(/object-fit:\s*cover/)
    expect(imgRule).toMatch(/display:\s*block/)
  })

  it('海报用原生 src + 懒加载，加载失败降级为占位图标（不再依赖 observer 设置 data-src）', () => {
    const poster = read('src/features/media/components/MediaPoster.vue')

    expect(poster).toContain(':src="src"')
    expect(poster).toContain('loading="lazy"')
    expect(poster).toContain('@error="failed = true"')
    expect(poster).not.toContain('data-src')
  })

  it('服务端已分页，网格不做虚拟列表', () => {
    const grid = read('src/features/dedup/components/GroupGrid.vue')

    expect(grid).toContain('v-for="g in groups.items"')
    expect(grid).not.toContain('useVirtualList')
    expect(grid).not.toContain('dedup-group-grid-scroll')
  })
})
