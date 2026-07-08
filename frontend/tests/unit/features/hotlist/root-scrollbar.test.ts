import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const shellSource = () => readFileSync(join(process.cwd(), 'src/styles/shell.css'), 'utf-8')

describe('hotlist root scrollbar contract', () => {
  it('hides the document scrollbar on hotlist pages like other admin pages', () => {
    const source = shellSource()

    expect(source).toContain('html:has(body .legacy-page-hotlist)')
    expect(source).toContain('body:has(.legacy-page-hotlist)')
    expect(source).toContain('html:has(body .legacy-page-hotlist)::-webkit-scrollbar')
    expect(source).toContain('body:has(.legacy-page-hotlist)::-webkit-scrollbar')
  })
})
