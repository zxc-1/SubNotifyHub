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
})
