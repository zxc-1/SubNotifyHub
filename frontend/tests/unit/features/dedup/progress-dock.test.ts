import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const source = () =>
  readFileSync(join(process.cwd(), 'src/features/dedup/components/ProgressDock.vue'), 'utf-8')

describe('ProgressDock scan status contract', () => {
  it('pending/paused 扫描也保持进度浮岛可见', () => {
    const component = source()

    expect(component).toContain("'pending'")
    expect(component).toContain("'queued'")
    expect(component).toContain("'running'")
    expect(component).toContain("'paused'")
  })

  it('Teleport 容器自带 z-index，浮岛不被网格里的海报盖住', () => {
    // .progress-dock-portal 是 position:fixed，会自成层叠上下文；它自己没有 z-index 时，
    // 内部 .progress-dock 的 z-index 只在容器内比较，网格里 z-index:1 的海报图会画在浮岛上面。
    const portalRule = source().match(/\.progress-dock-portal\s*\{[^}]*\}/s)?.[0] ?? ''

    expect(portalRule).toMatch(/z-index:\s*var\(--z-dock\)/)
  })

  it('total 未知时显示采集中不确定进度条动画', () => {
    const component = source()

    expect(component).toContain('isScanIndeterminate')
    expect(component).toContain('采集中…')
    expect(component).toContain(':class="{ indeterminate }"')
    expect(component).toContain('dockIndeterminate')
  })
})
