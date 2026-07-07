import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiClient } from '@/api/client'
import { ApiError, AbortError, NetworkError, TimeoutError, UnauthorizedError } from '@/api/errors'

// 受控 XHR mock：捕获 open/send/header，暴露 upload.onprogress，并提供手动触发终态的 helper。
interface ProgressLike {
  loaded: number
  total: number
  lengthComputable: boolean
}

class MockXHR {
  static instances: MockXHR[] = []

  method = ''
  url = ''
  headers: Record<string, string> = {}
  withCredentials = false
  timeout = 0
  status = 0
  readyState = 0
  responseText = ''
  private responseHeaders: Record<string, string> = { 'content-type': 'application/json' }

  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  ontimeout: (() => void) | null = null
  onabort: (() => void) | null = null
  upload = { onprogress: null as ((e: ProgressLike) => void) | null }

  sentBody: unknown = null
  aborted = false

  constructor() {
    MockXHR.instances.push(this)
  }

  open(method: string, url: string): void {
    this.method = method
    this.url = url
  }

  setRequestHeader(key: string, value: string): void {
    this.headers[key.toLowerCase()] = value
  }

  getResponseHeader(name: string): string | null {
    return this.responseHeaders[name.toLowerCase()] ?? null
  }

  send(body: unknown): void {
    this.sentBody = body
  }

  abort(): void {
    this.aborted = true
    this.onabort?.()
  }

  // ---- 测试触发器 ----
  emitProgress(loaded: number, total: number, lengthComputable = true): void {
    this.upload.onprogress?.({ loaded, total, lengthComputable })
  }

  emitLoad(status: number, body: unknown): void {
    this.status = status
    this.readyState = 4
    this.responseText = typeof body === 'string' ? body : JSON.stringify(body)
    this.onload?.()
  }

  emitError(): void {
    this.onerror?.()
  }

  emitTimeout(): void {
    this.ontimeout?.()
  }
}

function lastXHR(): MockXHR {
  const xhr = MockXHR.instances.at(-1)
  if (!xhr) throw new Error('no XHR created')
  return xhr
}

describe('ApiClient.uploadFormWithProgress', () => {
  const OriginalXHR = globalThis.XMLHttpRequest

  beforeEach(() => {
    MockXHR.instances = []
    globalThis.XMLHttpRequest = MockXHR as unknown as typeof XMLHttpRequest
  })

  afterEach(() => {
    globalThis.XMLHttpRequest = OriginalXHR
    vi.restoreAllMocks()
  })

  function makeForm(): FormData {
    const form = new FormData()
    form.append('file', new Blob(['x']), 'nsfw.db')
    return form
  }

  it('走 XHR、POST、发送 FormData 且不手动设置 Content-Type', async () => {
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/admin/crawler/api/import/preview', makeForm())

    const xhr = lastXHR()
    expect(xhr.method).toBe('POST')
    expect(xhr.url).toBe('/admin/crawler/api/import/preview')
    expect(xhr.sentBody).toBeInstanceOf(FormData)
    expect(xhr.headers['content-type']).toBeUndefined()

    xhr.emitLoad(200, { success: true, data: { import_id: 'imp_1' } })
    await expect(p).resolves.toEqual({ import_id: 'imp_1' })
  })

  it('注入动态 headers（X-CSRF-Token）、Accept 与 withCredentials', async () => {
    const api = new ApiClient({ base: '', headers: () => ({ 'X-CSRF-Token': 'tok-1' }) })
    const p = api.uploadFormWithProgress('/x', makeForm())

    const xhr = lastXHR()
    expect(xhr.headers['x-csrf-token']).toBe('tok-1')
    expect(xhr.headers['accept']).toBe('application/json')
    expect(xhr.withCredentials).toBe(true)

    xhr.emitLoad(200, { success: true, data: {} })
    await p
  })

  it('上传进度通过 onProgress 回调透传 loaded/total', async () => {
    const onProgress = vi.fn()
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm(), { onProgress })

    const xhr = lastXHR()
    xhr.emitProgress(50, 100)
    expect(onProgress).toHaveBeenCalledWith(50, 100)

    xhr.emitLoad(200, { success: true, data: {} })
    await p
  })

  it('total 不可计算时以 null 透传给 onProgress', async () => {
    const onProgress = vi.fn()
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm(), { onProgress })

    const xhr = lastXHR()
    xhr.emitProgress(50, 0, false)
    expect(onProgress).toHaveBeenCalledWith(50, null)

    xhr.emitLoad(200, { success: true, data: {} })
    await p
  })

  it('设置传入的长超时并在超时时抛 TimeoutError', async () => {
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm(), { timeoutMs: 900000 })

    const xhr = lastXHR()
    expect(xhr.timeout).toBe(900000)
    xhr.emitTimeout()
    await expect(p).rejects.toBeInstanceOf(TimeoutError)
  })

  it('网络错误抛 NetworkError', async () => {
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm())

    lastXHR().emitError()
    await expect(p).rejects.toBeInstanceOf(NetworkError)
  })

  it('401 触发 onUnauthorized 并抛 UnauthorizedError', async () => {
    const onUnauthorized = vi.fn()
    const api = new ApiClient({ base: '', onUnauthorized })
    const p = api.uploadFormWithProgress('/x', makeForm())

    lastXHR().emitLoad(401, { success: false, error: { code: 'UNAUTHORIZED', message: 'logged out' } })
    await expect(p).rejects.toBeInstanceOf(UnauthorizedError)
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('success=false envelope 抛 ApiError 并保留 code/details', async () => {
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm())

    lastXHR().emitLoad(400, {
      success: false,
      error: { code: 'INVALID_IMPORT_FILE', message: '文件无效', details: { row: 3 } },
    })
    try {
      await p
      throw new Error('should have thrown')
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError)
      const err = e as ApiError
      expect(err.code).toBe('INVALID_IMPORT_FILE')
      expect(err.details).toEqual({ row: 3 })
    }
  })

  it('非 2xx 且非 envelope 响应抛 ApiError 并保留 status', async () => {
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm())

    lastXHR().emitLoad(502, { detail: 'bad gateway' })
    try {
      await p
      throw new Error('should have thrown')
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError)
      expect((e as ApiError).status).toBe(502)
    }
  })

  it('传入的 AbortSignal 触发时 abort XHR 并抛 AbortError', async () => {
    const controller = new AbortController()
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm(), { signal: controller.signal })

    const xhr = lastXHR()
    controller.abort()
    expect(xhr.aborted).toBe(true)
    await expect(p).rejects.toBeInstanceOf(AbortError)
  })

  it('传入调用前已 abort 的 AbortSignal 时立即抛 AbortError', async () => {
    const controller = new AbortController()
    controller.abort('already-aborted')
    const api = new ApiClient({ base: '' })

    const p = api.uploadFormWithProgress('/x', makeForm(), { signal: controller.signal })

    const xhr = lastXHR()
    expect(xhr.aborted).toBe(true)
    const result = await Promise.race([
      p.then(
        () => 'resolved',
        (error) => error,
      ),
      new Promise((resolve) => setTimeout(() => resolve('pending'), 0)),
    ])
    expect(result).toBeInstanceOf(AbortError)
  })

  it('XHR 原生 abort（onabort）也抛 AbortError', async () => {
    const api = new ApiClient({ base: '' })
    const p = api.uploadFormWithProgress('/x', makeForm())

    lastXHR().abort()
    await expect(p).rejects.toBeInstanceOf(AbortError)
  })
})
