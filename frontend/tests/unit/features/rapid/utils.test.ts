import { describe, expect, it } from 'vitest'
import { translateError, type RapidAttemptView, type RapidTaskView } from '@/features/rapid/types'
import {
  attemptPhaseLabel,
  canDeleteTask,
  canConfirm,
  isByteProgressTask,
  isRunningTask,
  keyProgressItems,
  materialModeLabel,
  providerLabel,
  sourceLabel,
  sourceStageLabel,
  statusMeta,
  taskFileName,
  taskSummary,
  transferModeLabel,
  userFacingError,
} from '@/features/rapid/utils'

function makeTask(overrides: Partial<RapidTaskView> = {}): RapidTaskView {
  return {
    task_id: 'task-1',
    batch_id: null,
    parent_task_id: null,
    source_type: 'openlist_path',
    provider: 'openlist',
    source_identity: 'source:task-1',
    source_path: '/Movie.mkv',
    target_type: '115_normal',
    target_cid: '0',
    status: 'pending',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 1024,
    error_code: null,
    error_message: null,
    pending_reason: null,
    pending_name: null,
    created_at: '2026-07-25T00:00:00Z',
    updated_at: '2026-07-25T00:00:00Z',
    ...overrides,
  }
}

function makeAttempt(overrides: Partial<RapidAttemptView> = {}): RapidAttemptView {
  return {
    transfer_mode: 'reject',
    phase: 'submit',
    material_mode: 'reject',
    source_stage: 'none',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-07-25T00:00:00Z',
    ...overrides,
  }
}

describe('rapid user-facing labels', () => {
  it('把九个 provider ID 翻译为显示名并安全回退', () => {
    expect(
      [
        'quark_share',
        'uc_share',
        'baidu_share',
        '123_share',
        '189_share',
        'thunder_share',
        'pikpak_share',
        'aliyun_share',
        'guangya_share',
      ].map(providerLabel),
    ).toEqual([
      '夸克',
      'UC',
      '百度',
      '123云盘',
      '天翼云盘',
      '迅雷',
      'PikPak',
      '阿里云盘',
      '光鸭网盘',
    ])
    expect(providerLabel('unknown-provider')).toBe('unknown-provider')
    expect(providerLabel('  unknown-provider  ')).toBe('unknown-provider')
    expect(providerLabel(null)).toBe('—')
  })

  it('把 OpenList 内部来源值显示为 PowerList', () => {
    expect(sourceLabel('openlist_path')).toBe('PowerList 路径')
    expect(sourceLabel('openlist_share')).toBe('PowerList 分享')
    expect(sourceStageLabel('openlist')).toBe('PowerList')
  })

  it('把 OPENLIST_* 错误码显示为历史任务文案', () => {
    expect(translateError('OPENLIST_PROVIDER_NOT_CONFIGURED')).toBe(
      '历史任务的来源未配置，请重新提交分享链接',
    )
    expect(translateError('OPENLIST_CAPABILITY_CHECK_FAILED')).toBe('历史任务的来源能力检测失败')
    expect(translateError('OPENLIST_AUTH_FAILED')).toBe('历史任务的来源授权失败')
    expect(translateError('OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED')).toBe(
      '历史任务的临时来源创建失败',
    )
    expect(translateError('OPENLIST_RESPONSE_INVALID')).toBe('历史任务的来源响应异常')
  })

  it('把等待确认识别为可操作的活跃状态', () => {
    expect(statusMeta('awaiting_confirmation')).toEqual({
      label: '等待确认',
      tone: 'waiting',
    })
    expect(canConfirm('awaiting_confirmation')).toBe(true)
    expect(isRunningTask('awaiting_confirmation')).toBe(true)
    expect(isByteProgressTask('awaiting_confirmation')).toBe(false)
    expect(isByteProgressTask('receiving')).toBe(false)
    expect(isByteProgressTask('hashing')).toBe(true)
    expect(isByteProgressTask('uploading')).toBe(true)
    expect(statusMeta('future_internal_state')).toEqual({
      label: '未知状态',
      tone: 'pending',
    })
  })

  it('只允许删除独立失败任务', () => {
    expect(canDeleteTask(makeTask({ status: 'failed' }))).toBe(true)
    expect(canDeleteTask(makeTask({ status: 'success' }))).toBe(false)
    expect(canDeleteTask(makeTask({ status: 'failed', batch_id: 'batch-1' }))).toBe(false)
    expect(canDeleteTask(makeTask({ status: 'failed', parent_task_id: 'parent-1' }))).toBe(false)
    expect(canDeleteTask(makeTask({ status: 'failed', batch_id: '' }))).toBe(false)
    expect(canDeleteTask(makeTask({ status: 'failed', parent_task_id: '' }))).toBe(false)
  })

  it('统一显示秒传检查、PowerList 传输和入库结果', () => {
    expect(statusMeta('preflighting')).toEqual({ label: '检查秒传', tone: 'running' })
    expect(statusMeta('rapiding')).toEqual({ label: '检查秒传', tone: 'running' })
    expect(statusMeta('moving')).toEqual({ label: 'PowerList 传输中', tone: 'running' })
    expect(statusMeta('success')).toEqual({ label: '已入库', tone: 'success' })
    expect(isRunningTask('moving')).toBe(true)
    expect(isByteProgressTask('moving')).toBe(true)
    for (const transfer_mode of ['openlist_copy', 'openlist_move']) {
      expect(
        taskSummary(
          makeTask({
            status: 'moving',
            transfer_mode,
            progress_bytes: 512,
          }),
        ),
      ).toMatchObject({
        result: 'PowerList 传输中',
        detail: '正在通过 PowerList 入库 115。',
        next: null,
        tone: 'running',
      })
      expect(taskSummary(makeTask({ status: 'success', transfer_mode }))).toMatchObject({
        result: '已入库',
        detail: '文件已入库 115。',
        next: null,
        tone: 'success',
      })
      expect(transferModeLabel(transfer_mode)).toBe('PowerList 传输')
    }
  })

  it('OpenList copy/move 任务不展示内部尝试轨迹', () => {
    for (const transfer_mode of ['openlist_copy', 'openlist_move']) {
      const items = keyProgressItems(
        [
          makeAttempt({
            transfer_mode,
            phase: 'openlist_transfer',
            error_code: 'OPENLIST_API_FAILED',
            error_message: 'task_id=transfer-1 /internal/source/Movie.mkv',
          }),
        ],
        makeTask({ status: 'success', transfer_mode }),
      )

      expect(items).toEqual([])
    }
  })

  it('把内部模式和阶段翻译为中文', () => {
    expect(transferModeLabel('target_hash_rapid')).toBe('115 秒传')
    expect(transferModeLabel('rapid_then_upload')).toBe('历史版本真实上传')
    expect(materialModeLabel('hybrid_hash_then_rapid')).toBe('读取原内容并计算哈希')
    expect(sourceStageLabel('hybrid')).toBe('读取源文件')
    expect(attemptPhaseLabel('source_metadata_bridge')).toBe('已读取源文件信息')
    expect(attemptPhaseLabel('direct_link_only')).toBe('已取得源文件直链，但未创建目标文件')
    expect(attemptPhaseLabel('unknown_internal_phase')).toBe('其他处理步骤')
  })

  it('正常展示原内容哈希和普通上传进度', () => {
    expect(transferModeLabel('target_native_upload')).toBe('普通上传')
    expect(taskSummary(makeTask({ source_type: 'share_url', status: 'hashing' })).detail).toBe(
      '正在读取原文件内容并计算 115 秒传所需哈希。',
    )
    expect(
      taskSummary(
        makeTask({
          source_type: 'share_url',
          status: 'uploading',
          transfer_mode: 'target_native_upload',
        }),
      ).detail,
    ).toBe('正在把原文件上传到 115。')
    expect(attemptPhaseLabel('target_native_upload')).toBe('普通上传到 115')
  })

  it('原生来源类型与稳定来源 ID 使用显示名，交付校验展示真实传输结果', () => {
    expect(sourceLabel('provider_share_entry')).toBe('分享文件')
    expect(sourceLabel('provider_share_directory')).toBe('分享目录')
    expect(
      ['quark', 'uc', 'baidu', 'pan123', 'cloud189', 'thunder', 'pikpak', 'aliyun', 'guangya'].map(
        providerLabel,
      ),
    ).toEqual([
      '夸克',
      'UC',
      '百度',
      '123云盘',
      '天翼云盘',
      '迅雷',
      'PikPak',
      '阿里云盘',
      '光鸭网盘',
    ])
    expect(
      keyProgressItems(
        [makeAttempt({ phase: 'target_verify', transfer_mode: 'target_native_upload' })],
        makeTask({
          source_type: 'provider_share_entry',
          status: 'success',
          transfer_mode: 'target_native_upload',
        }),
      ),
    ).toEqual([{ key: 'target-verified', label: '普通上传已完成并校验', tone: 'default' }])
    expect(
      keyProgressItems(
        [makeAttempt({ phase: 'target_verify', transfer_mode: 'target_hash_rapid' })],
        makeTask({
          source_type: 'provider_share_entry',
          status: 'success',
          transfer_mode: 'target_hash_rapid',
        }),
      ),
    ).toEqual([{ key: 'target-verified', label: '115 秒传已完成并校验', tone: 'default' }])
  })

  it('对历史等待任务统一给出继续入库提示', () => {
    expect(
      taskSummary(
        makeTask({
          status: 'awaiting_confirmation',
          pending_reason: 'upload_fallback',
          material_mode: 'hybrid_hash_then_rapid',
          source_stage: 'hybrid',
        }),
      ),
    ).toMatchObject({
      result: '历史任务等待继续入库',
      next: '继续入库，或取消任务',
      tone: 'waiting',
    })
    expect(
      taskSummary(makeTask({ status: 'awaiting_confirmation', pending_reason: 'oversize' })),
    ).toMatchObject({
      result: '历史任务等待继续入库',
      next: '继续入库，或取消任务',
    })
  })

  it('失败摘要优先使用中文错误映射', () => {
    expect(
      taskSummary(
        makeTask({
          status: 'failed',
          error_code: 'TARGET_RAPID_MISS',
          error_message: 'target rapid miss',
        }),
      ),
    ).toMatchObject({
      result: '目标平台秒传未命中',
      next: '可重试任务，或检查相关配置',
      tone: 'failed',
    })
  })

  it('本地缓存上限/预留空间不足给出可操作的中文提示', () => {
    expect(userFacingError('SPOOL_QUOTA_EXCEEDED', 'spool byte quota would be exceeded')).toBe(
      '本地缓存已达上限，请调大 Rapid 设置里的缓存上限或等待其它任务完成',
    )
    expect(
      userFacingError('SPOOL_DISK_SPACE_LOW', 'spool minimum free space would be violated'),
    ).toBe('磁盘剩余空间低于预留值，请清理磁盘或调小预留空间')
  })

  it('凭据、来源网盘、115 核验这些常见失败给出中文原因，不落到通用兜底', () => {
    const cases: Array<[string, string, RegExp]> = [
      ['TARGET_AUTH_MISSING', '115 Cookie is not configured', /115.*Cookie/],
      ['NATIVE_ACCOUNT_UNAVAILABLE', 'source credentials are not configured', /来源网盘账号/],
      ['NATIVE_AUTH_REQUIRED', 'thunder access token is unavailable', /重新登录/],
      ['NATIVE_PROVIDER_UNAVAILABLE', '123pan download resolution failed', /稍后重试/],
      ['NATIVE_PROVIDER_UPSTREAM_FAILED', 'cloud189 login request failed', /稍后重试/],
      ['NATIVE_PROVIDER_RATE_LIMITED', 'rate limited', /频率/],
      ['NATIVE_PROVIDER_RESPONSE_INVALID', 'unexpected payload', /无法识别/],
      ['NATIVE_SOURCE_RESPONSE_INVALID', 'unexpected payload', /无法识别/],
      ['NATIVE_CAPTCHA_REQUIRED', 'thunder share captcha is unavailable', /验证码/],
      ['NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE', '123pan download URL is unavailable', /下载地址/],
      ['NATIVE_SOURCE_METADATA_CHANGED', 'guangya source metadata changed', /重新提交/],
      ['NATIVE_SELECTION_LOCATOR_NOT_FOUND', 'selection locator not found', /重新选择/],
      ['TARGET_UPLOAD_VERIFY_FAILED', '115 target metadata is unavailable', /核验/],
    ]
    for (const [code, message, expected] of cases) {
      const text = userFacingError(code, message)
      expect(text, code).toMatch(expected)
      expect(text, code).not.toBe('任务处理失败，请重试或检查相关配置')
    }
  })

  it('未知英文错误不再引用已删除的技术详情', () => {
    expect(userFacingError('E_INTERNAL', 'internal upload failed')).toBe(
      '任务处理失败，请重试或检查相关配置',
    )
    expect(userFacingError('E_INTERNAL', '上游服务暂时不可用')).toBe('上游服务暂时不可用')
    expect(
      taskSummary(
        makeTask({
          status: 'failed',
          error_code: 'E_INTERNAL',
          error_message: 'internal upload failed',
        }),
      ).result,
    ).toBe('任务处理失败，请重试或检查相关配置')
  })

  it('把重启和内部阶段压缩成最多四条关键进展', () => {
    const attempts = [
      makeAttempt({ phase: 'submit', run_no: 1 }),
      makeAttempt({ phase: 'resume', run_no: 2 }),
      makeAttempt({ phase: 'resume', run_no: 3 }),
      makeAttempt({
        phase: 'source_metadata_bridge',
        transfer_mode: 'metadata_bridge',
        run_no: 2,
      }),
      makeAttempt({ phase: 'preflight_range', transfer_mode: 'metadata_bridge', run_no: 2 }),
      makeAttempt({
        phase: 'target_rapid_init',
        transfer_mode: 'target_hash_rapid',
        error_code: 'TARGET_RAPID_MISS',
        error_message: 'target rapid miss',
        run_no: 2,
      }),
      makeAttempt({ phase: 'direct_link_only', transfer_mode: 'direct_link_only', run_no: 2 }),
      makeAttempt({
        phase: 'await_confirmation',
        reason: 'legacy_confirmation',
        run_no: 2,
      }),
      makeAttempt({ phase: 'confirm', run_no: 4 }),
      makeAttempt({
        phase: 'target_rapid_init',
        error_code: 'OPENLIST_API_FAILED',
        error_message: 'object not found',
        run_no: 4,
      }),
    ]

    const items = keyProgressItems(
      attempts,
      makeTask({
        status: 'failed',
        error_code: 'OPENLIST_API_FAILED',
        error_message: 'object not found',
      }),
    )

    expect(items.map((item) => item.label)).toEqual([
      '源文件已就绪',
      '115 秒传未命中',
      '已确认继续入库',
      'PowerList 中已找不到源文件',
    ])
    expect(items).toHaveLength(4)
  })

  it('不把提交、重启、直链中间态和正常清理暴露给用户', () => {
    const items = keyProgressItems(
      [
        makeAttempt({ phase: 'submit' }),
        makeAttempt({ phase: 'resume', run_no: 2 }),
        makeAttempt({ phase: 'direct_link_only' }),
        makeAttempt({ phase: 'cleanup' }),
      ],
      makeTask(),
    )

    expect(items).toEqual([])
  })

  it('源文件已被清理时明确提示重新提交而不是继续重试', () => {
    expect(userFacingError('OPENLIST_API_FAILED', 'object not found')).toBe(
      'PowerList 中已找不到源文件',
    )
    expect(
      taskSummary(
        makeTask({
          status: 'failed',
          error_code: 'OPENLIST_API_FAILED',
          error_message: 'object not found',
        }),
      ),
    ).toMatchObject({
      result: 'PowerList 中已找不到源文件',
      next: '请从原分享重新选择文件并提交',
      tone: 'failed',
    })
  })
})

describe('taskFileName（卡片/详情/媒体解析共用的展示文件名）', () => {
  it('取 source_path 的 basename', () => {
    expect(taskFileName(makeTask({ source_path: '/movies/Dune.Part.Two.2024.mkv' }))).toBe(
      'Dune.Part.Two.2024.mkv',
    )
  })

  it('source_path 为空时回退 source_identity 的 basename', () => {
    expect(taskFileName(makeTask({ source_path: '', source_identity: 'share/Beef.S01.mkv' }))).toBe(
      'Beef.S01.mkv',
    )
  })

  it('两者都为空时兜底 task_id', () => {
    expect(taskFileName(makeTask({ source_path: '', source_identity: '' }))).toBe('task-1')
  })
})
