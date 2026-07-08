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

  it('total 未知时显示采集中不确定进度条动画', () => {
    const component = source()

    expect(component).toContain('isScanIndeterminate')
    expect(component).toContain('采集中…')
    expect(component).toContain(':class="{ indeterminate }"')
    expect(component).toContain('dockIndeterminate')
  })
})
