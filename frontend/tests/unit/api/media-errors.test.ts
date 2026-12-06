import { describe, expect, it } from 'vitest'
import { ApiError, NetworkError, TimeoutError, parseErrorResponse } from '@/api/errors'
import { codeTitle, describeMediaError } from '@/api/media/errors'
import { WriteOutcomeUnknownError, createIntent } from '@/api/media/request'

function apiError(status: number, code: string, details: unknown = {}, message = '服务端消息') {
  return new ApiError(message, status, code, details, 'trace_1')
}

describe('parseErrorResponse', () => {
  it('从错误响应带出 trace_id', async () => {
    const res = new Response(
      JSON.stringify({
        success: false,
        error: { code: 'NOT_FOUND', message: '不存在', details: {} },
        trace_id: 'trace_abc',
      }),
      { status: 404, headers: { 'content-type': 'application/json' } },
    )
    const err = await parseErrorResponse(res)
    expect(err.traceId).toBe('trace_abc')
    expect(err.code).toBe('NOT_FOUND')
  })

  it('429 带出 Retry-After：秒数或 HTTP 日期；没有这个头时为 undefined', async () => {
    const limited = (retryAfter?: string) =>
      new Response(
        JSON.stringify({
          success: false,
          error: { code: 'PROVIDER_RATE_LIMITED', message: '限流' },
        }),
        {
          status: 429,
          headers: {
            'content-type': 'application/json',
            ...(retryAfter ? { 'retry-after': retryAfter } : {}),
          },
        },
      )
    expect((await parseErrorResponse(limited('17'))).retryAfterSeconds).toBe(17)
    const date = new Date(Date.now() + 9_000).toUTCString()
    const fromDate = (await parseErrorResponse(limited(date))).retryAfterSeconds ?? 0
    expect(fromDate).toBeGreaterThanOrEqual(8)
    expect(fromDate).toBeLessThanOrEqual(10)
    expect((await parseErrorResponse(limited())).retryAfterSeconds).toBeUndefined()
    expect((await parseErrorResponse(limited('soon'))).retryAfterSeconds).toBeUndefined()
  })
})

describe('describeMediaError', () => {
  it('VALIDATION_ERROR 把字段路径和类型转成可读原因，去掉开头的 body', () => {
    const view = describeMediaError(
      apiError(422, 'VALIDATION_ERROR', {
        fields: [
          { loc: ['body', 'patch', 'worker_concurrency'], type: 'less_than_equal' },
          { loc: ['body', 'expected_revision'], type: 'missing' },
          { loc: ['query', 'limit'], type: 'mystery_type' },
        ],
      }),
    )
    expect(view.action).toBe('fix_fields')
    expect(view.fields).toEqual([
      { path: 'patch.worker_concurrency', message: '超过上限' },
      { path: 'expected_revision', message: '必填' },
      { path: 'query.limit', message: '格式不对' },
    ])
    expect(view.traceId).toBe('trace_1')
  })

  it('版本冲突和幂等冲突都要求重新读取', () => {
    expect(describeMediaError(apiError(409, 'REVISION_CONFLICT')).action).toBe('refresh')
    expect(describeMediaError(apiError(409, 'IDEMPOTENCY_CONFLICT')).action).toBe('refresh')
  })

  it('已存在的订阅给出既有对象的 ID', () => {
    const view = describeMediaError(apiError(409, 'SUBSCRIPTION_EXISTS', { existing_id: 'sub_9' }))
    expect(view.action).toBe('open_existing')
    expect(view.existingId).toBe('sub_9')
  })

  it('计划过期要求重新预览，快照不完整要求重新扫描，不提供强制执行', () => {
    expect(describeMediaError(apiError(409, 'PLAN_STALE')).action).toBe('repreview')
    expect(describeMediaError(apiError(409, 'PATH_CONFLICT')).action).toBe('repreview')
    expect(describeMediaError(apiError(409, 'SCAN_INCOMPLETE')).action).toBe('rescan')
    expect(describeMediaError(apiError(409, 'SOURCE_CHANGED')).action).toBe('rescan')
  })

  it('各种结果未知只显示证据，不提供重发', () => {
    for (const code of [
      'DELIVERY_OUTCOME_UNKNOWN',
      'OPERATION_OUTCOME_UNKNOWN',
      'UNLOCK_OUTCOME_UNKNOWN',
    ]) {
      expect(describeMediaError(apiError(409, code)).action).toBe('show_evidence')
    }
  })

  it('后台任务记下的失败码有中文说法（STRM 的上次结果、运行记录用）', () => {
    expect(codeTitle('TASK_TIMEOUT')).toBe('运行超时')
    expect(codeTitle('STRM_MAPPING_FAILED')).toBe('有映射没生成成功')
    expect(codeTitle('STRM_MAPPING_PENDING')).toBe('有映射在等人处理')
  })

  it('后端或功能不可用归为 unavailable', () => {
    for (const code of ['MEDIA_WORKFLOWS_DISABLED', 'MEDIA_SCHEMA_REQUIRED', 'RAPID_DISABLED']) {
      expect(describeMediaError(apiError(503, code)).action).toBe('unavailable')
    }
    expect(describeMediaError(apiError(503, 'CREDENTIAL_UNAVAILABLE')).action).toBe(
      'fix_credentials',
    )
  })

  it('429 按 details 里的重试时间等待，没有就默认 30 秒', () => {
    expect(
      describeMediaError(apiError(429, 'PROVIDER_RATE_LIMITED', { retry_after_seconds: 12 }))
        .retryAfterSeconds,
    ).toBe(12)
    const at = Date.now() + 5_000
    const view = describeMediaError(apiError(429, 'TELEGRAM_FLOOD_WAIT', { retry_at_ms: at }))
    expect(view.action).toBe('wait')
    expect(view.retryAfterSeconds).toBeGreaterThanOrEqual(4)
    expect(view.retryAfterSeconds).toBeLessThanOrEqual(5)
    expect(describeMediaError(apiError(429, 'PLAYBACK_LIMIT_REACHED')).retryAfterSeconds).toBe(30)
  })

  it('429 优先按响应头 Retry-After 等（API 规格 §8），其次才看 details', () => {
    const err = new ApiError(
      '限流',
      429,
      'PROVIDER_RATE_LIMITED',
      { retry_after_seconds: 12 },
      't',
      45,
    )
    expect(describeMediaError(err).retryAfterSeconds).toBe(45)
  })

  it('写请求结果未知、网络错误、超时各有说法', () => {
    const intent = createIntent({ method: 'POST', path: '/x', description: '取消任务' })
    expect(
      describeMediaError(new WriteOutcomeUnknownError(intent, new NetworkError())).action,
    ).toBe('check_later')
    expect(describeMediaError(new NetworkError()).action).toBe('retry')
    expect(describeMediaError(new TimeoutError()).action).toBe('retry')
  })

  it('没见过的错误码显示服务端消息、码和 trace_id', () => {
    const view = describeMediaError(apiError(409, 'BRAND_NEW_CODE', {}, '一条新错误'))
    expect(view).toMatchObject({
      action: 'none',
      code: 'BRAND_NEW_CODE',
      message: '一条新错误',
      traceId: 'trace_1',
      status: 409,
    })
  })

  it('不是 Error 的东西也能显示', () => {
    expect(describeMediaError('boom').message).toBe('boom')
  })
})
