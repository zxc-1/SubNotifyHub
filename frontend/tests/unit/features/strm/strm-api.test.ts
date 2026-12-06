import { describe, expect, it, vi } from 'vitest'
import type { ApiClient } from '@/api/client'
import { strmApi } from '@/features/strm/api'

function fakeClient() {
  return {
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    del: vi.fn(),
  }
}
const task = { task_id: 'strm task/1', revision: 4 }
const profile = { profile_id: 'p 1', revision: 2 }

describe('STRM 接口', () => {
  it('读：任务、运行记录、profile、产物、最近接收、URL 参数都不走缓存，ID 转义', async () => {
    const client = fakeClient()
    const api = strmApi(client as unknown as ApiClient)
    await api.tasks()
    await api.task(task.task_id)
    await api.history(task.task_id, { cursor: 'c1', limit: 20 })
    await api.profiles({ limit: 200 })
    await api.artifacts({ profile_id: 'p1', state: 'committed', cursor: null, limit: 50 })
    await api.artifact('artifact/1')
    await api.recentReceives({ binding_id: 'b1', limit: 50 })
    await api.urlParams()
    expect(
      client.get.mock.calls.map(([path, params, opts]) => [path, params, opts.noCache]),
    ).toEqual([
      ['/api/media/strm-tasks', undefined, true],
      ['/api/media/strm-tasks/strm%20task%2F1', undefined, true],
      ['/api/media/strm-tasks/strm%20task%2F1/history', { cursor: 'c1', limit: 20 }, true],
      ['/api/media/strm-profiles', { limit: 200 }, true],
      [
        '/api/media/artifacts',
        { profile_id: 'p1', state: 'committed', cursor: null, limit: 50 },
        true,
      ],
      ['/api/media/artifacts/artifact%2F1', undefined, true],
      ['/api/media/share-playback/recent-receives', { binding_id: 'b1', limit: 50 }, true],
      ['/api/media/config-tools/strm-url-params', undefined, true],
    ])
  })

  it('任务的写：新建、修改带版本、归档的版本放查询参数、立即运行', () => {
    const api = strmApi(fakeClient() as unknown as ApiClient)
    const definition = { name: '电影', binding_id: 'b1', path_mappings: [] }
    const create = api.createTaskIntent(definition)
    expect([create.method, create.path, create.body, create.description]).toEqual([
      'POST',
      '/api/media/strm-tasks',
      definition,
      '新建 STRM 任务：电影',
    ])
    const patch = api.patchTaskIntent(task, { enabled: false }, '电影')
    expect([patch.method, patch.path, patch.body]).toEqual([
      'PATCH',
      '/api/media/strm-tasks/strm%20task%2F1',
      { expected_revision: 4, enabled: false },
    ])
    const archive = api.archiveTaskIntent(task, '电影')
    expect([archive.method, archive.path, archive.body]).toEqual([
      'DELETE',
      '/api/media/strm-tasks/strm%20task%2F1?expected_revision=4',
      undefined,
    ])
    const run = api.runTaskIntent(task, '电影')
    expect([run.method, run.path, run.body, run.description]).toEqual([
      'POST',
      '/api/media/strm-tasks/strm%20task%2F1/runs',
      { expected_revision: 4 },
      '运行 STRM 任务：电影',
    ])
  })

  it('profile、产物、分享播放、URL 参数的写', () => {
    const api = strmApi(fakeClient() as unknown as ApiClient)
    const run = api.profileRunIntent(profile, 'repair', '电影 · 映射 1')
    expect([run.path, run.body, run.description]).toEqual([
      '/api/media/strm-profiles/p%201/runs',
      { expected_revision: 2, mode: 'repair' },
      '修复 STRM：电影 · 映射 1',
    ])
    expect(api.archiveProfileIntent(profile, 'x').path).toBe(
      '/api/media/strm-profiles/p%201?expected_revision=2',
    )
    const rotate = api.rotateGrantIntent({ artifact_id: 'a/1', revision: 3 }, 'Movie.strm')
    expect([rotate.method, rotate.path, rotate.body]).toEqual([
      'POST',
      '/api/media/artifacts/a%2F1/playback-grants/rotate',
      { expected_revision: 3 },
    ])
    const revoke = api.revokeGrantIntent('src 1', 'a.mkv')
    expect([revoke.method, revoke.path, revoke.body]).toEqual([
      'DELETE',
      '/api/media/share-playback/grants/src%201',
      undefined,
    ])
    expect(api.reissueGrantIntent('src 1', 'a.mkv').path).toBe(
      '/api/media/share-playback/grants/src%201/reissue',
    )
    const cleanup = api.cleanupIntent()
    expect([cleanup.method, cleanup.path, cleanup.body]).toEqual([
      'POST',
      '/api/media/share-playback/cleanup',
      undefined,
    ])
    const params = api.urlParamsIntent(9, { file_id: 'fid' })
    expect([params.method, params.path, params.body]).toEqual([
      'PUT',
      '/api/media/config-tools/strm-url-params',
      { expected_revision: 9, parameters: { file_id: 'fid' } },
    ])
  })
})
