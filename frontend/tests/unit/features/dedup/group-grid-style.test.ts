import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const componentPath = join(process.cwd(), 'src/features/dedup/components/GroupGrid.vue')

describe('GroupGrid poster styles', () => {
  it('keeps loaded poster image over the placeholder and fills the card frame', () => {
    const source = readFileSync(componentPath, 'utf-8')

    expect(source).toMatch(/\.dedup-group-poster img\s*\{[^}]*position:\s*absolute/s)
    expect(source).toMatch(/\.dedup-group-poster img\s*\{[^}]*inset:\s*0/s)
    expect(source).toMatch(/\.dedup-group-poster img\s*\{[^}]*display:\s*block/s)
  })
  it('uses native image src instead of observer-only data-src so virtual rows load posters', () => {
    const source = readFileSync(componentPath, 'utf-8')

    expect(source).toContain(':src="posterFor(g)"')
    expect(source).not.toContain(':data-src="posterFor(g)"')
  })

  it('does not virtualize an already server-paginated group page', () => {
    const source = readFileSync(componentPath, 'utf-8')

    expect(source).toContain('v-for="g in groups.items"')
    expect(source).not.toContain('useVirtualList')
    expect(source).not.toContain('dedup-group-grid-scroll')
  })
})
