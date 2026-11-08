import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const componentPath = join(process.cwd(), 'src/features/dedup/components/GroupDrawer.vue')

describe('GroupDrawer local path display', () => {
  it('shows the complete local path instead of forcing one-line ellipsis', () => {
    const source = readFileSync(componentPath, 'utf-8')
    const pathRule = source.match(/\.dedup-file-row \.file-path\s*\{([^}]*)\}/s)?.[1] ?? ''

    expect(source).toContain(':title="f.path || \'\'"')
    expect(pathRule).toContain('overflow-wrap: anywhere')
    expect(pathRule).not.toContain('white-space: nowrap')
    expect(pathRule).not.toContain('text-overflow: ellipsis')
  })

  it('routes every destructive action through the frozen clean-plan store flow', () => {
    const source = readFileSync(componentPath, 'utf-8')

    // 先 preview 冻结计划，再按 plan_id 执行；组件里不直接调任何清理接口
    expect(source).toContain('store.previewClean()')
    expect(source).toContain('store.executeCleanPlan()')
    expect(source).not.toContain('store.api.files.clean(')
    expect(source).not.toContain('store.api.clean.')
  })

  it('sets recommendation against the same task snapshot as the drawer detail', () => {
    const source = readFileSync(componentPath, 'utf-8')

    expect(source).toContain('const currentTaskId = computed(() => store.groups.task_id || store.scan.task_id || undefined)')
    expect(source).toContain('store.api.files.recommend(fid, currentTaskId.value)')
  })
})
