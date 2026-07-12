import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const pageSource = readFileSync(join(process.cwd(), 'src/features/dashboard/DashboardPage.vue'), 'utf8')

describe('dashboard compact list overflow', () => {
  it('keeps content shrinkable and timestamps on one line', () => {
    expect(pageSource).toContain('class="push-text"')
    expect(pageSource).toMatch(/\.push-text\s*\{[^}]*min-width:\s*0/s)
    expect(pageSource).toMatch(/\.push-ago\s*\{[^}]*white-space:\s*nowrap/s)
    expect(pageSource).toMatch(/\.watching-name\s*\{[^}]*overflow:\s*hidden/s)
  })
})
