import { describe, it, expect } from 'vitest'
import { slicePage } from '@/features/hotlist/utils'

describe('slicePage', () => {
  const items = Array.from({ length: 50 }, (_, i) => i)

  it('returns the first page slice', () => {
    expect(slicePage(items, 1, 24)).toEqual(items.slice(0, 24))
  })

  it('returns the second page slice', () => {
    expect(slicePage(items, 2, 24)).toEqual(items.slice(24, 48))
  })

  it('returns a partial last page', () => {
    expect(slicePage(items, 3, 24)).toEqual(items.slice(48, 50))
  })

  it('returns empty for out-of-range page', () => {
    expect(slicePage(items, 99, 24)).toEqual([])
  })

  it('treats page < 1 as page 1', () => {
    expect(slicePage(items, 0, 24)).toEqual(items.slice(0, 24))
  })
})
