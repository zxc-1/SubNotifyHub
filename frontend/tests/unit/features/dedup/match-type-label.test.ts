import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { matchTypeLabel } from '@/features/dedup/utils'

describe('dedup match type label', () => {
  it('maps backend match type enum to Chinese user-facing labels', () => {
    expect(matchTypeLabel('exact')).toBe('完全相同')
    expect(matchTypeLabel('media_id')).toBe('同一作品')
    expect(matchTypeLabel('similarity')).toBe('相似')
    expect(matchTypeLabel('custom')).toBe('custom')
    expect(matchTypeLabel('')).toBe('')
    expect(matchTypeLabel(undefined)).toBe('')
  })

  it('uses the shared label helper in drawer and grid instead of rendering raw enum', () => {
    const drawerSource = readFileSync(
      join(process.cwd(), 'src/features/dedup/components/GroupDrawer.vue'),
      'utf-8',
    )
    // 卡片本体已拆到 GroupCard.vue
    const cardSource = readFileSync(
      join(process.cwd(), 'src/features/dedup/components/GroupCard.vue'),
      'utf-8',
    )

    expect(drawerSource).toContain('matchTypeLabel(detail.match_type)')
    expect(cardSource).toContain('matchTypeLabel(g.match_type)')
  })
})
