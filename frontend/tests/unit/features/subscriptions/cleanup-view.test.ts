import { describe, expect, it } from 'vitest'
import { archiveDefaults, groupCleanup } from '@/features/subscriptions/cleanupView'
import { makeDefaults } from '../../../fixtures/media/subscriptions'

const cloud = (binding: string, name: string, size: number, path?: string) => ({
  kind: 'cloud',
  binding_id: binding,
  file_id: `f_${name}`,
  before: { binding_id: binding, file_id: `f_${name}`, parent_id: 'p', name, is_dir: false, size },
  replacements: [],
  ...(path ? { absolute_path: path } : {}),
})
const strm = (binding: string, relative: string) => ({
  kind: 'strm',
  binding_id: binding,
  file_id: 'f_x',
  replacements: [],
  profile: { profile_id: 'profile_1', binding_id: binding, output_root: '/strm/tv' },
  before: { artifact_id: 'a1', relative_path: relative, content_sha256: 'x', revision: 1 },
})

describe('归档清理的预览', () => {
  it('按账号分组：网盘文件写名称、大小、位置，合计大小；STRM 写完整路径；认不出的动作跳过', () => {
    const groups = groupCleanup([
      strm('binding_115', '绝命毒师/S01E01.strm'),
      cloud('binding_115', 'S01E01.mkv', 1_500_000_000, '/剧集/绝命毒师/S01E01.mkv'),
      cloud('binding_115', 'S01E02.mkv', 500_000_000),
      cloud('binding_quark', 'S02E01.mkv', 2_000),
      { kind: 'mystery' },
      { kind: 'mystery', binding_id: 'binding_x', before: {} },
      'not an object',
    ])
    expect(groups.map((g) => g.bindingId)).toEqual(['binding_115', 'binding_quark'])
    expect(groups[0].cloud).toEqual([
      { name: 'S01E01.mkv', size: 1_500_000_000, path: '/剧集/绝命毒师/S01E01.mkv' },
      { name: 'S01E02.mkv', size: 500_000_000, path: null },
    ])
    expect(groups[0].cloudBytes).toBe(2_000_000_000)
    expect(groups[0].strm).toEqual(['/strm/tv/绝命毒师/S01E01.strm'])
    expect(groups[1]).toMatchObject({ strm: [], cloudBytes: 2_000 })
  })

  it('归档时默认删不删（订阅默认设置的 cleanup，按账号模式时看这个账号）', () => {
    const base = makeDefaults().cleanup
    expect(archiveDefaults(base, 'binding_115')).toEqual({ cloud: false, strm: false })
    expect(archiveDefaults({ ...base, archive_cloud: true }, 'binding_115')).toEqual({
      cloud: true,
      strm: false,
    })
    const perAccount = { ...base, mode: 'per_account' as const, accounts: { binding_115: true } }
    expect(archiveDefaults(perAccount, 'binding_115')).toEqual({ cloud: true, strm: true })
    expect(archiveDefaults({ ...perAccount, archive_strm: true }, 'binding_other')).toEqual({
      cloud: false,
      strm: true,
    })
    expect(archiveDefaults(undefined, 'binding_115')).toEqual({ cloud: false, strm: false })
  })
})
