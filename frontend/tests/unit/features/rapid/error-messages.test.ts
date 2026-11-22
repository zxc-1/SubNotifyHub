import { describe, expect, it } from 'vitest'
import { ERROR_MESSAGES } from '@/features/rapid/types'
import { userFacingError } from '@/features/rapid/utils'

// 补齐前已有中文的 43 个码，守护测试连同新码一起检查，防止以后被删漏
const EXISTING_CODES = [
  'NETDISK_RAPID_DISABLED',
  'NETDISK_RAPID_RUNTIME_UNAVAILABLE',
  'TASK_NOT_FOUND',
  'BATCH_NOT_FOUND',
  'TASK_RETRY_NOT_ALLOWED',
  'TASK_ALREADY_RUNNING',
  'TASK_NOT_AWAITING_CONFIRMATION',
  'TASK_DELETE_NOT_ALLOWED',
  'SOURCE_UNSUPPORTED_PROVIDER',
  'SOURCE_SHARE_PARSE_FAILED',
  'SOURCE_IS_DIRECTORY',
  'SOURCE_URL_BLOCKED',
  'TARGET_RAPID_MISS',
  'TARGET_UPLOAD_OUTCOME_UNKNOWN',
  'OPENLIST_RETIRED',
  'TARGET_TYPE_RETIRED',
  'CREDENTIAL_KEY_MISSING',
  'CREDENTIAL_DECRYPT_FAILED',
  'SPOOL_QUOTA_EXCEEDED',
  'SPOOL_DISK_SPACE_LOW',
  'DIRECT_LINK_AVAILABLE_NOT_TRANSFERRED',
  'SOURCE_HASH_UNAVAILABLE',
  'SOURCE_HYBRID_SIZE_LIMIT',
  'UPLOAD_FALLBACK_FAILED',
  'UPLOAD_FALLBACK_TIMEOUT',
  'OPENLIST_PROVIDER_NOT_CONFIGURED',
  'OPENLIST_CAPABILITY_CHECK_FAILED',
  'OPENLIST_AUTH_FAILED',
  'OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED',
  'OPENLIST_RESPONSE_INVALID',
  'TARGET_AUTH_MISSING',
  'NATIVE_ACCOUNT_UNAVAILABLE',
  'NATIVE_AUTH_REQUIRED',
  'NATIVE_PROVIDER_UNAVAILABLE',
  'NATIVE_PROVIDER_UPSTREAM_FAILED',
  'NATIVE_PROVIDER_RATE_LIMITED',
  'NATIVE_PROVIDER_RESPONSE_INVALID',
  'NATIVE_SOURCE_RESPONSE_INVALID',
  'NATIVE_CAPTCHA_REQUIRED',
  'NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE',
  'NATIVE_SOURCE_METADATA_CHANGED',
  'NATIVE_SELECTION_LOCATOR_NOT_FOUND',
  'TARGET_UPLOAD_VERIFY_FAILED',
]

// 写进任务或尝试记录的 error_code，任务卡片、详情和关键进度会显示
const TASK_MESSAGES: Record<string, string> = {
  // 115 一侧
  TARGET_AUTH_FAILED: '115 拒绝了请求，请检查 115 Cookie 是否已失效',
  TARGET_RATE_LIMITED: '115 限制了请求频率，请稍后重试',
  TARGET_RAPID_UPSTREAM_FAILED: '115 秒传接口返回失败，请稍后重试',
  TARGET_RAPID_RESPONSE_INVALID: '115 返回了无法识别的数据，请稍后重试',
  TARGET_RAPID_MISSING_TARGET_FILE_ID: '115 秒传回执不完整，请到 115 确认文件是否已生成',
  TARGET_RAPID_RECEIPT_INVALID: '115 秒传回执不完整，请到 115 确认文件是否已生成',
  TARGET_RAPID_ATTEMPT_FAILED: '115 秒传没有成功，请稍后重试',
  TARGET_RAPID_SOURCE_UNAVAILABLE: '来源没有可用哈希，无法执行秒传',
  TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE: '115 要求校验文件片段，但读不到源文件内容',
  TARGET_UPLOAD_RESPONSE_INVALID: '115 上传接口返回的数据不完整，请稍后重试',
  TARGET_UPLOAD_INTERRUPTED: '上传到 115 时中断了，重试会接着上传',
  TARGET_UPLOAD_SOURCE_NOT_SEEKABLE: '本机没有可用的源文件缓存，无法上传到 115，请重试',
  TARGET_UPLOAD_TOKEN_UNAVAILABLE: '没拿到 115 的上传凭证，请稍后重试',
  TARGET_UPLOAD_CHECKPOINT_INVALID: '上传进度记录已失效，请重新提交分享链接',
  TARGET_UPLOAD_CANCEL_FAILED: '没能撤销 115 上未完成的上传',
  TARGET_UPLOAD_CANCEL_UNAVAILABLE: '没能撤销 115 上未完成的上传',
  // 从来源网盘读取内容
  SOURCE_LINK_AUTH_FAILED: '来源网盘拒绝了下载请求，请稍后重试',
  SOURCE_LINK_NOT_FOUND: '来源网盘上找不到这个文件，请确认分享是否还有效',
  SOURCE_RANGE_UPSTREAM_FAILED: '来源网盘服务出错，请稍后重试',
  SOURCE_RANGE_UNAVAILABLE: '读取源文件内容失败，请稍后重试',
  SOURCE_RANGE_INVALID: '读取源文件内容失败，请稍后重试',
  SOURCE_CONTENT_RANGE_INVALID: '来源网盘返回的文件内容和请求的不一致，请稍后重试',
  SOURCE_RANGE_LENGTH_MISMATCH: '读到的源文件内容长度不对，请稍后重试',
  PROOF_RANGE_PARSE_FAILED: '115 要求的校验片段无法读取，请稍后重试',
  SOURCE_HASH_MISMATCH: '下载到的文件和来源记录的哈希不一致，请重试',
  // 本机缓存
  SPOOL_READY_INVALID: '本机缓存的源文件没有通过校验，请重试',
  SPOOL_PATH_UNSAFE: '本机缓存目录状态异常，请检查缓存目录的权限和内容',
  SPOOL_SIZE_MISMATCH: '下载到本机的文件大小和来源不一致，请重试',
  SPOOL_CLEANUP_PENDING: '本机缓存文件暂未清理',
  NATIVE_SOURCE_CLEANUP_PENDING: '来源网盘里的临时转存文件暂未清理',
  // 来源网盘与分享
  NATIVE_LOCATOR_INVALID: '任务里记录的来源文件位置不完整，请重新提交分享链接',
  NATIVE_SOURCE_NOT_FILE: '来源是目录，非单文件',
  NATIVE_SOURCE_METADATA_INVALID: '来源网盘返回的文件信息不完整，请稍后重试',
  NATIVE_SOURCE_NAME_INVALID: '来源文件名为空、过长或含有不允许的字符，无法转存',
  NATIVE_RESPONSE_INVALID: '来源网盘返回了无法识别的数据，请稍后重试',
  NATIVE_DOWNLOAD_HOST_REJECTED: '来源地址被安全策略拦截',
  NATIVE_DOWNLOAD_LOGIN_REQUIRED: '来源网盘要求登录或付费后才能下载这个文件',
  SOURCE_SHARE_TRAFFIC_EXHAUSTED: '分享方的提取流量不足，请联系分享方补足后重试',
  NATIVE_SHARE_TOKEN_EXPIRED: '分享的访问凭证已过期，请稍后重试',
  SOURCE_SHARE_PASSWORD_INVALID: '分享提取码不对，请检查后重新提交',
  NATIVE_SHARE_CONTRACT_UNAVAILABLE: '这个来源暂不支持转存分享里的文件',
  QUARK_SHARE_EXPIRED: '分享不存在或已失效',
  QUARK_SHARE_PASSWORD_INVALID: '分享提取码不对，请检查后重新提交',
  QUARK_SHARE_RATE_LIMITED: '来源网盘限制了请求频率，请稍后重试',
  QUARK_SHARE_NETWORK_FAILED: '来源网盘暂时连不上，请稍后重试',
  QUARK_SHARE_RESPONSE_INVALID: '来源网盘的分享接口返回异常，请稍后重试',
  QUARK_DOWNLOAD_LINK_INVALID: '没有拿到源文件的下载地址，请稍后重试',
  QUARK_SAVE_OUTCOME_UNKNOWN: '转存到来源网盘的结果未知，请到来源网盘核验临时目录',
  QUARK_SAVE_TASK_INVALID: '来源网盘的转存任务没有返回可核验的文件，请稍后重试',
  QUARK_SAVE_TASK_PENDING: '来源网盘的转存任务还在处理中，请稍后重试',
  QUARK_TEMP_FOLDER_CREATE_FAILED: '没能在来源网盘创建临时目录，请稍后重试',
  // 来源网盘里的临时转存
  NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED:
    '来源网盘的临时目录没有设置好，请在来源配置里填写专用的临时目录',
  NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED:
    '来源网盘上次转存或删除的结果还没核验，为免重复操作已暂停，请到来源网盘核验临时目录',
  NATIVE_TEMP_RESOURCE_NOT_OWNED: '来源网盘的临时转存和任务记录对不上，请重新提交分享链接',
  NATIVE_TEMP_RESOURCE_INVALID: '临时转存记录不完整，请重新提交分享链接',
  NATIVE_TEMP_RESOURCE_NOT_FOUND: '找不到来源网盘里的临时转存文件，请重新提交分享链接',
  NATIVE_TEMP_RESOURCE_CONFLICT: '来源网盘临时目录里有冲突的文件，请清理临时目录后重试',
  NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS: '来源网盘的临时转存还没完成，请稍后重试',
  NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE: '本机的临时转存记录暂时不可用，请稍后重试',
  // 来源网盘账号
  NATIVE_CREDENTIAL_REFRESH_CONFLICT: '来源网盘账号的登录状态正在刷新或待恢复，请稍后重试',
  NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED: '来源网盘的新登录状态没能保存，请重新登录这个来源',
  NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING: '来源网盘登录信息没有关联账号，请重新登录这个来源',
  ACCOUNT_PRINCIPAL_MISMATCH: '来源网盘登录的不是原来的账号，请重新登录这个来源',
  // 任务本身
  TASK_SECRET_UNAVAILABLE: '保存分享提取码的服务暂时不可用，请稍后重试',
  TASK_SECRET_EXPIRED: '任务保存的分享提取码已过期，请重新提交分享链接',
  TASK_SECRET_NOT_FOUND: '找不到任务保存的分享提取码，请重新提交分享链接',
  TASK_SECRET_OWNER_MISMATCH: '分享提取码和任务对不上，请重新提交分享链接',
  TASK_SECRET_UNAVAILABLE_AFTER_RESTART: '服务重启后分享提取码已失效，请重新提交分享链接',
  TASK_RETRY_ENQUEUE_FAILED: '重试没能排进执行队列，请稍后再试',
  TASK_SUBMIT_FAILED: '任务没能排进执行队列，请重试',
  NATIVE_TRANSFER_CANCELLED: '任务已取消',
  NATIVE_PROVIDER_NOT_IMPLEMENTED: '不支持的网盘来源',
  SOURCE_TYPE_UNSUPPORTED: '这类来源已不再支持，请重新提交分享链接',
  OPENLIST_FROZEN: '旧传输入口已停用，请重新提交分享链接',
}

// 接口直接返回的错误码（{success:false,error:{code}}），由提示框或表单显示
const API_MESSAGES: Record<string, string> = {
  TASK_SECRET_REQUIRED: '需要重新输入分享提取码，请重新提交分享链接',
  TASK_RETRY_CONFLICT: '任务状态刚刚变了，请刷新后再试',
  BATCH_RETRY_NOT_ALLOWED: '当前批量任务状态不可重试',
  BATCH_ALREADY_RUNNING: '批量任务正在运行中',
  RAPID_TARGETS_REQUIRED: '没有选中要转存的文件或保存位置',
  RAPID_TARGET_DUPLICATED: '同一个保存位置选了两次，请去掉重复的',
  RAPID_MULTI_TARGET_SOURCE_UNSUPPORTED: '每次提交只能保存到一个 115 Cookie 目标',
  NATIVE_SELECTION_PREVIEW_UNSUPPORTED: '这个来源暂不支持预览所选内容',
  SOURCE_SHARE_TYPE_UNSUPPORTED: '暂不支持阿里云盘快传链接，请使用普通分享链接',
  LOGIN_METHOD_UNSUPPORTED: '这个来源不支持这种登录方式',
  LOGIN_SESSION_NOT_FOUND: '登录会话已结束，请重新开始登录',
  LOGIN_QR_RENDER_UNAVAILABLE: '服务端没有安装二维码组件，无法显示登录二维码',
  CREDENTIAL_FIELDS_INVALID: '来源登录信息填写有误，请检查后重新保存',
  CREDENTIAL_REVISION_CONFLICT: '来源登录信息刚被修改过，请刷新后重新保存',
}

const NEW_MESSAGES: Record<string, string> = { ...TASK_MESSAGES, ...API_MESSAGES }

// 用户可见码清单：后端新增会落到任务或接口错误里的码时，在这里登记并配上中文
const USER_VISIBLE_CODES = [...EXISTING_CODES, ...Object.keys(NEW_MESSAGES)]

describe('rapid error messages', () => {
  it.each(Object.entries(NEW_MESSAGES))('%s 显示对应中文', (code, text) => {
    // 后端 message 多为英文原因，这里用英文模拟，确认显示的是映射后的中文
    expect(userFacingError(code, 'backend english reason')).toBe(text)
  })

  it('用户可见码都在 ERROR_MESSAGES 里', () => {
    expect(EXISTING_CODES).toHaveLength(43)
    const missing = USER_VISIBLE_CODES.filter((code) => !ERROR_MESSAGES[code])
    expect(missing).toEqual([])
  })
})
