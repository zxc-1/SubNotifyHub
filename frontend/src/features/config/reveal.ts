// features/config/reveal.ts —— 切到某个字段所在的面板，展开折叠的分区并聚焦它
// 保存条的提示、后端拒绝某个字段、解不开的密钥横幅都用它。

import { nextTick } from 'vue'
import { serviceForFieldId } from './fieldRegistry'

interface ServiceSwitcher {
  setActiveService: (id: NonNullable<ReturnType<typeof serviceForFieldId>>) => void
}

/** 字段不在页面上（被别的选项藏起来了）时返回 false，调用方据此提示 */
export async function revealField(store: ServiceSwitcher, id: string): Promise<boolean> {
  const service = serviceForFieldId(id)
  if (service) store.setActiveService(service)
  // 先等一轮渲染：切面板要等新面板挂上；弹窗关闭时会把焦点还给「保存」，也要等它还完再聚焦字段。
  await nextTick()
  const el = document.getElementById(id) ?? document.getElementById(`${id}__input`)
  if (!el) return false
  const section = el.closest('details')
  if (section) section.open = true
  el.scrollIntoView?.({ block: 'center' })
  el.focus({ preventScroll: true })
  return true
}
