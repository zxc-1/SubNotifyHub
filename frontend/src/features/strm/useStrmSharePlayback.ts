// features/strm/useStrmSharePlayback.ts —— 分享播放页的数据和动作（设计 6.3「分享播放」）
// 后端 application/usecases/media_workflows/share_playback.py：分享 STRM 播放时先把文件转存到自己的网盘，
// 「最近接收」列这些转存（mw_play_copies，按最近播放时间倒序，游标里带着账号筛选）。
// 后端没有授权列表接口，撤销 / 重签只能对最近接收里出现的来源（source_id）做：
// 撤销让这个来源的 STRM 链接作废、删掉本机的分享 STRM 文件；重签作废旧的、换一个新来源和新 STRM 文件。
// 「立即清理」和定时清理是同一个后台任务：删掉超过保留天数、没在播放的转存文件。
import { reactive, ref, shallowRef } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { useMediaDirectoriesApi } from '@/api/media/directories'
import { describeMediaError, type MediaErrorView } from '@/api/media/errors'
import { forgetPending, WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import { useConfirm } from '@/composables/useConfirm'
import { useToast } from '@/composables/useToast'
import { toastReceipt } from '@/features/media/receipt'
import type { CloudAccountView, ReceiptView, SharePlaybackCopy } from '@/types/media'
import { useStrmApi, type ReceivesQuery } from './api'
import { errorText, type StrmActionOptions } from './useStrmTasks'

const PAGE = 50

interface Pending {
  intent: WriteIntent<unknown>
  done: (result: unknown) => void
}

const codeOf = (err: unknown) => (err instanceof ApiError && err.code) || ''
const ERRORS: Record<string, string> = {
  ACCOUNT_IDENTITY_CHANGED: '这个账号的身份变了，不能用它重签：到「配置 → 网盘」重新绑定后再试',
  CREDENTIAL_UNAVAILABLE: '这个网盘账号现在用不了：先到「配置 → 网盘」重新核验',
}

export function useStrmSharePlayback(options: StrmActionOptions = {}) {
  const api = useStrmApi()
  const dirs = useMediaDirectoriesApi()
  const toast = useToast()
  const { confirm } = useConfirm()

  /** 账号筛选；空字符串是全部 */
  const account = ref('')
  const accounts = shallowRef<CloudAccountView[]>([])
  const items = shallowRef<SharePlaybackCopy[]>([])
  const cursor = ref<string | null>(null)
  const loading = ref(false)
  const loadingMore = ref(false)
  const loadError = shallowRef<MediaErrorView | null>(null)
  /** 正在写的：来源 ID，或者 cleanup */
  const busy = reactive<Record<string, boolean>>({})
  const pending = shallowRef<Pending | null>(null)
  let controller: AbortController | null = null
  /** 加载更多也会被换筛选打断：旧筛选的下一页不追加到新列表 */
  let moreController: AbortController | null = null

  function query(extra: Partial<ReceivesQuery> = {}): ReceivesQuery {
    const q: ReceivesQuery = { limit: PAGE, ...extra }
    if (account.value) q.binding_id = account.value
    return q
  }

  async function loadAccounts(): Promise<void> {
    try {
      accounts.value = await dirs.cloudAccounts()
    } catch {
      // 只影响账号名和筛选下拉，列表照常
      accounts.value = []
    }
  }

  async function load(): Promise<void> {
    controller?.abort('superseded')
    moreController?.abort('superseded')
    moreController = null
    loadingMore.value = false
    const request = new AbortController()
    controller = request
    loading.value = true
    loadError.value = null
    try {
      const view = await api.recentReceives(query(), request.signal)
      if (controller !== request) return
      items.value = view.items
      cursor.value = view.next_cursor ?? null
    } catch (err) {
      if (controller !== request || err instanceof AbortError) return
      loadError.value = describeMediaError(err)
    } finally {
      if (controller === request) {
        loading.value = false
        controller = null
      }
    }
  }

  async function more(): Promise<void> {
    if (!cursor.value || loadingMore.value || loading.value) return
    const request = new AbortController()
    moreController = request
    loadingMore.value = true
    try {
      const view = await api.recentReceives(query({ cursor: cursor.value }), request.signal)
      if (moreController !== request) return
      items.value = [...items.value, ...view.items]
      cursor.value = view.next_cursor ?? null
    } catch (err) {
      if (moreController !== request || err instanceof AbortError) return
      toast.error(`没读到更多：${errorText(err)}`)
    } finally {
      if (moreController === request) {
        loadingMore.value = false
        moreController = null
      }
    }
  }

  async function act<T>(key: string, intent: WriteIntent<T>, done: (result: T) => void) {
    busy[key] = true
    try {
      done(await api.send(intent))
      pending.value = null
    } catch (err) {
      if (err instanceof WriteOutcomeUnknownError) {
        pending.value = {
          intent: intent as WriteIntent<unknown>,
          done: done as (r: unknown) => void,
        }
        return
      }
      pending.value = null
      if (codeOf(err) === 'NOT_FOUND') {
        toast.error('这个授权已经不在了，已经重新读取')
        await load()
      } else {
        toast.error(ERRORS[codeOf(err)] ?? errorText(err))
      }
    } finally {
      busy[key] = false
    }
  }

  async function revoke(copy: SharePlaybackCopy): Promise<void> {
    const ok = await confirm({
      title: '撤销播放授权',
      message: `撤销「${copy.name}」的播放授权？它的 STRM 链接马上作废，本机的这个分享 STRM 文件也会删掉；网盘里转存的文件按保留天数清理。`,
      okText: '撤销',
      danger: true,
    })
    if (!ok) return
    await act(copy.source_id, api.revokeGrantIntent(copy.source_id, copy.name), () => {
      toast.success(`已撤销「${copy.name}」的播放授权`)
      void load()
    })
  }

  async function reissue(copy: SharePlaybackCopy): Promise<void> {
    const ok = await confirm({
      title: '重签播放授权',
      message: `给「${copy.name}」重签播放授权？旧的 STRM 链接作废，换一个新的 STRM 文件。`,
      okText: '重签',
    })
    if (!ok) return
    await act(copy.source_id, api.reissueGrantIntent(copy.source_id, copy.name), () => {
      toast.success(`已重签「${copy.name}」：旧链接作废，换了新的 STRM 文件`)
      void load()
    })
  }

  async function cleanup(): Promise<void> {
    const ok = await confirm({
      title: '立即清理',
      message:
        '删掉超过保留天数、现在没在播放的转存文件（从网盘里删）？分享 STRM 下次播放时会重新转存。保留天数在 STRM 设置里改。',
      okText: '清理',
      danger: true,
    })
    if (!ok) return
    await act('cleanup', api.cleanupIntent(), (receipt: ReceiptView) => {
      toastReceipt(toast, '立即清理', 'run', receipt, options.openJob)
    })
  }

  async function resend(): Promise<void> {
    const job = pending.value
    if (job) await act('pending', job.intent, job.done)
  }

  async function dismiss(): Promise<void> {
    const job = pending.value
    if (job) forgetPending(job.intent.key)
    pending.value = null
    await load()
  }

  return {
    account,
    accounts,
    items,
    cursor,
    loading,
    loadingMore,
    loadError,
    busy,
    pending,
    loadAccounts,
    load,
    more,
    revoke,
    reissue,
    cleanup,
    resend,
    dismiss,
  }
}
