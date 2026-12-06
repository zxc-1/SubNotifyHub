import type { Page, Route } from '@playwright/test'
import type {
  SharePlaybackCopy,
  StrmArtifactView,
  StrmProfileView,
  StrmTaskView,
} from '../../src/types/media'
import { makeCloudAccount, makeDirEntry, makeStrmProfile } from '../fixtures/media/subscriptions'
import { makePlaybackConfig, makeStrmConfig, makeUrlParams } from '../fixtures/media/strm'
import type { NativeMediaMock, RecordedWrite } from './media-helpers'

// STRM 页的 e2e 假后端：在 mockNativeMedia 之后调用（后注册的路由先匹配），
// 只接 STRM 用到的接口（任务、profile、产物、分享播放、URL 参数、网盘账号和目录），
// 全局配置（/config）还是 mockNativeMedia 的，URL 参数和它共用版本号。
// 行为照后端：任务每条映射一个 profile（mapping_set_id 是任务 ID）、版本号对不上回 409、
// 归档的任务和 profile 不在列表里、换授权后产物先变成「文件不见了」。

export interface StrmMock {
  tasks: Map<string, StrmTaskView>
  /** 不属于任务的 profile（订阅用的这类） */
  loose: StrmProfileView[]
  artifacts: StrmArtifactView[]
  receives: SharePlaybackCopy[]
  writes: RecordedWrite[]
}

const OWNED =
  /^\/(strm-tasks|strm-profiles|artifacts|share-playback|config-tools\/strm-url-params|cloud-accounts|directories)(\/|$)/

interface Reply {
  status: number
  data: unknown
}
const ok = (data: unknown, status = 200): Reply => ({ status, data })
const fail = (status: number, code: string, message: string): Reply => ({
  status,
  data: { code, message },
})
const receipt = (id: string): Reply =>
  ok({ job_id: `job_${id}`, state: 'queued', attempt_no: 1, revision: 1, created: true }, 202)

export async function mockStrm(
  page: Page,
  media: NativeMediaMock,
  init: {
    tasks?: StrmTaskView[]
    loose?: StrmProfileView[]
    artifacts?: StrmArtifactView[]
    receives?: SharePlaybackCopy[]
  } = {},
): Promise<StrmMock> {
  const mock: StrmMock = {
    tasks: new Map((init.tasks ?? []).map((t) => [t.task_id, t])),
    loose: init.loose ?? [],
    artifacts: init.artifacts ?? [],
    receives: init.receives ?? [],
    writes: [],
  }
  media.config = {
    ...media.config,
    values: {
      ...media.config.values,
      strm: makeStrmConfig(),
      playback: makePlaybackConfig(),
    },
  }
  let created = 0

  const send = (route: Route, { status, data }: Reply) =>
    route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(
        status < 400 ? { success: true, data } : { success: false, error: data },
      ),
    })

  /** 每条映射一个 profile；ID 由任务和映射拼成，保存后不变 */
  function profiles(): StrmProfileView[] {
    const owned = [...mock.tasks.values()].flatMap((task) =>
      (task.path_mappings ?? []).map((m) =>
        makeStrmProfile({
          profile_id: `p_${task.task_id}_${m.mapping_id}`,
          name: task.name,
          binding_id: task.binding_id,
          cloud_root_id: m.cloud_root_id,
          output_root: m.output_root,
          enabled: m.enabled,
          mapping_set_id: task.task_id,
          revision: task.revision,
        }),
      ),
    )
    return [...owned, ...mock.loose]
  }

  await page.route('**/api/media/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^\/api\/media/, '')
    if (!OWNED.test(path)) return route.fallback()
    const method = request.method()
    if (method === 'GET') return send(route, read(path, url.searchParams))
    const write: RecordedWrite = {
      method,
      path,
      key: request.headers()['idempotency-key'] ?? null,
      body: request.postDataJSON(),
    }
    mock.writes.push(write)
    return send(route, handleWrite(write, url.searchParams))
  })

  const page1 = (items: unknown[], total: number | null = items.length) => ({
    items,
    next_cursor: null,
    total,
  })

  function read(path: string, params: URLSearchParams): Reply {
    if (path === '/strm-tasks') return ok(page1([...mock.tasks.values()]))
    if (path === '/strm-profiles') return ok(page1(profiles()))
    if (path === '/artifacts') {
      const items = mock.artifacts.filter(
        (a) =>
          (!params.get('profile_id') || a.profile_id === params.get('profile_id')) &&
          (!params.get('state') || a.state === params.get('state')),
      )
      const limit = Number(params.get('limit') ?? 50)
      return ok(page1(items.slice(0, limit), items.length))
    }
    if (path === '/share-playback/recent-receives') {
      const binding = params.get('binding_id')
      return ok({
        items: mock.receives.filter((c) => !binding || c.binding_id === binding),
        next_cursor: null,
      })
    }
    if (path === '/config-tools/strm-url-params') {
      const strm = media.config.values.strm
      return ok({
        revision: media.config.revision,
        parameters: strm?.url_parameters ?? {},
        defaults: makeUrlParams().defaults,
      })
    }
    if (path === '/cloud-accounts') return ok([makeCloudAccount()])
    if (path === '/directories') {
      return ok(page1([makeDirEntry({ file_id: 'dir_movies', name: '电影', parent_id: '0' })]))
    }
    const history = path.match(/^\/strm-tasks\/([^/]+)\/history$/)
    if (history) return ok(page1([]))
    const task = path.match(/^\/strm-tasks\/([^/]+)$/)
    if (task) {
      const found = mock.tasks.get(decodeURIComponent(task[1]))
      return found ? ok(found) : fail(404, 'NOT_FOUND', 'STRM 任务不存在')
    }
    const artifact = path.match(/^\/artifacts\/([^/]+)$/)
    if (artifact) {
      const found = mock.artifacts.find((a) => a.artifact_id === decodeURIComponent(artifact[1]))
      return found ? ok(found) : fail(404, 'NOT_FOUND', 'STRM 产物不存在')
    }
    return fail(404, 'NOT_FOUND', 'Not Found')
  }

  const stale = () => fail(409, 'REVISION_CONFLICT', 'STRM revision has changed')

  function handleWrite(write: RecordedWrite, params: URLSearchParams): Reply {
    const body = (write.body ?? {}) as Record<string, unknown>
    if (write.method === 'POST' && write.path === '/strm-tasks') {
      created += 1
      const task = {
        ...(body as unknown as StrmTaskView),
        task_id: `strm_task_new_${created}`,
        revision: 1,
        archived: false,
        next_run_at_ms: null,
        last_job_id: null,
        last_state: null,
      }
      mock.tasks.set(task.task_id, task)
      return ok(task, 201)
    }
    const run = write.path.match(/^\/(strm-tasks|strm-profiles)\/([^/]+)\/runs$/)
    if (run) return receipt(decodeURIComponent(run[2]))
    const task = write.path.match(/^\/strm-tasks\/([^/]+)$/)
    if (task) {
      const current = mock.tasks.get(decodeURIComponent(task[1]))
      if (!current) return fail(404, 'NOT_FOUND', 'STRM 任务不存在')
      if (write.method === 'DELETE') {
        if (Number(params.get('expected_revision')) !== current.revision) return stale()
        mock.tasks.delete(current.task_id)
        return ok({ ...current, archived: true, revision: current.revision + 1 })
      }
      const { expected_revision, ...changes } = body
      if (expected_revision !== current.revision) return stale()
      const next = {
        ...current,
        ...changes,
        schedule: { ...current.schedule, ...(changes.schedule as object) },
        postprocess: { ...current.postprocess, ...(changes.postprocess as object) },
        revision: current.revision + 1,
      } as StrmTaskView
      mock.tasks.set(next.task_id, next)
      return ok(next)
    }
    const profile = write.path.match(/^\/strm-profiles\/([^/]+)$/)
    if (profile && write.method === 'DELETE') {
      const id = decodeURIComponent(profile[1])
      mock.loose = mock.loose.filter((p) => p.profile_id !== id)
      return ok({})
    }
    const rotate = write.path.match(/^\/artifacts\/([^/]+)\/playback-grants\/rotate$/)
    if (rotate) {
      const id = decodeURIComponent(rotate[1])
      const found = mock.artifacts.find((a) => a.artifact_id === id)
      if (!found) return fail(404, 'NOT_FOUND', 'STRM 产物不存在')
      if (body.expected_revision !== found.revision) return stale()
      mock.artifacts = mock.artifacts.map((a) =>
        a.artifact_id === id
          ? { ...a, state: 'missing', playback: 'revoked', revision: a.revision + 1 }
          : a,
      )
      return receipt(id)
    }
    const grant = write.path.match(/^\/share-playback\/grants\/([^/]+)(\/reissue)?$/)
    if (grant) {
      const sid = decodeURIComponent(grant[1])
      if (grant[2]) return ok({ items: [] }, 201)
      return ok({
        source_id: sid,
        binding_id: 'binding_115',
        relative_path: 'x.strm',
        created_at_ms: 0,
        revoked_at_ms: Date.now(),
      })
    }
    if (write.path === '/share-playback/cleanup') return receipt('cleanup')
    if (write.method === 'PUT' && write.path === '/config-tools/strm-url-params') {
      if (body.expected_revision !== media.config.revision) {
        return fail(409, 'REVISION_CONFLICT', '配置版本已变化')
      }
      const parameters = body.parameters as Record<string, string>
      media.config = {
        ...media.config,
        revision: media.config.revision + 1,
        values: {
          ...media.config.values,
          strm: { ...makeStrmConfig(), ...media.config.values.strm, url_parameters: parameters },
        },
      }
      return ok({
        revision: media.config.revision,
        parameters,
        defaults: makeUrlParams().defaults,
      })
    }
    return ok({})
  }

  return mock
}
