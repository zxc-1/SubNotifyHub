import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const componentPath = resolve(here, '../../../../src/features/config/components/ServiceRail.vue')

describe('ServiceRail scroll behavior', () => {
  it('does not trap wheel scrolling away from the page when the rail reaches its edge', () => {
    const source = readFileSync(componentPath, 'utf-8')

    expect(source).toContain('overflow-y: auto')
    expect(source).not.toContain('overscroll-behavior: contain')
    expect(source).toContain('overscroll-behavior-y: auto')
  })
})
