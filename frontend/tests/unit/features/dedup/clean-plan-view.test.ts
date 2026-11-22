// 清理预览的人话：把后端计划里的 remote_action / local_action / warnings 翻译成「会做什么」和「为什么不能做」。
// 对应用户确认的语义：不可执行的文件如实列出并跳过，其余照常执行。

import { describe, expect, it } from 'vitest'
import { describePlanItem, planCounts } from '@/features/dedup/cleanPlanView'

describe('describePlanItem', () => {
  it('115 自有文件：移入回收站，可恢复', () => {
    expect(describePlanItem({ file_id: 'a', allowed: true, remote_action: 'trash', local_action: 'none' })).toEqual({
      tone: 'ok',
      action: '移入 115 回收站',
      note: '可在 115 回收站恢复',
    })
  })

  it('STRM：隔离本地链接文件，远端是分享引用、不删除', () => {
    expect(
      describePlanItem({
        file_id: 'b',
        allowed: true,
        remote_action: 'blocked',
        local_action: 'quarantine',
        warnings: ['REMOTE_OWNERSHIP_UNVERIFIED'],
        provenance: { ownership: 'shared_reference' },
      }),
    ).toEqual({ tone: 'ok', action: '.strm 移入隔离区', note: '远端是分享引用，不删除远端文件' })
  })

  it('STRM：远端归属没确认时只说没确认，不说成分享引用', () => {
    expect(
      describePlanItem({
        file_id: 'b2',
        allowed: true,
        remote_action: 'blocked',
        local_action: 'quarantine',
        warnings: ['REMOTE_OWNERSHIP_UNVERIFIED'],
        provenance: { ownership: 'unresolved' },
      }).note,
    ).toBe('无法确认网盘文件归属，只隔离本地 .strm，不删除远端')
  })

  it('115 文件 + 本地 STRM 一起处理', () => {
    expect(describePlanItem({ file_id: 'c', allowed: true, remote_action: 'trash', local_action: 'quarantine' })).toEqual({
      tone: 'ok',
      action: '移入 115 回收站，.strm 移入隔离区',
      note: '可在 115 回收站恢复，.strm 可从隔离区取回',
    })
  })

  it('扫描结果里已没有的文件：提示重新扫描', () => {
    expect(describePlanItem({ file_id: 'gone', allowed: false, remote_action: 'blocked', local_action: 'none', warnings: ['FILE_NOT_IN_INDEX'] })).toEqual({
      tone: 'block',
      action: '不会清理',
      note: '扫描结果里已没有这个文件，请重新扫描',
    })
  })

  it('和保留的文件不是同一集（按集分组前的旧快照）：说明不是重复版本', () => {
    expect(
      describePlanItem({ file_id: 'ep', allowed: false, remote_action: 'blocked', local_action: 'blocked', warnings: ['DIFFERENT_EPISODE_FROM_KEPT'] }),
    ).toEqual({ tone: 'block', action: '不会清理', note: '和保留的文件不是同一集，不是重复版本' })
  })

  it('认不出集号、断定不了和保留的文件是同一份：说明为什么不清理、怎么办', () => {
    expect(
      describePlanItem({ file_id: 'ep', allowed: false, remote_action: 'blocked', local_action: 'blocked', warnings: ['EPISODE_UNVERIFIED_AGAINST_KEPT'] }),
    ).toEqual({ tone: 'block', action: '不会清理', note: '认不出和保留的文件是不是同一集 / 同一段，先不清理；重新扫描后会分开' })
  })

  it('Emby 本地文件：没有任何可执行动作，提示手动删除', () => {
    expect(describePlanItem({ file_id: 'd', allowed: false, remote_action: 'none', local_action: 'none' })).toEqual({
      tone: 'block',
      action: '不支持自动清理',
      note: 'NAS 本地文件需要你手动删除',
    })
  })

  it('被拦截时按 warning 给出原因，未知码给通用说明', () => {
    expect(describePlanItem({ file_id: 'e', allowed: false, remote_action: 'blocked', local_action: 'blocked', warnings: ['RECOMMENDED_FILE_NOT_CLEANABLE'] }).note).toBe(
      '这是保留的版本',
    )
    expect(describePlanItem({ file_id: 'f', allowed: false, remote_action: 'blocked', local_action: 'blocked', warnings: ['LOCAL_PATH_OUTSIDE_ROOT'] }).note).toBe(
      '.strm 不在允许清理的目录里',
    )
    expect(describePlanItem({ file_id: 'g', allowed: false, remote_action: 'blocked', local_action: 'none', warnings: ['SOMETHING_NEW'] }).note).toBe(
      '后端判定不能安全清理（SOMETHING_NEW）',
    )
  })
})

describe('planCounts', () => {
  it('按 allowed 统计可执行 / 跳过，并累计可释放体积', () => {
    expect(
      planCounts([
        { file_id: 'a', allowed: true, size_bytes: 100 },
        { file_id: 'b', allowed: false, size_bytes: 50 },
        { file_id: 'c', allowed: true, status: 'blocked', size_bytes: 10 },
      ]),
    ).toEqual({ executable: 1, skipped: 2, bytes: 100 })
  })
})
