// features/config/layout.ts —— 字段排版上下文
// CfgGroup 里的字段按设置行排版（左边标签和说明，右边控件）；
// 不在 CfgGroup 里时（Rapid 面板、账号弹窗）保持原来的上下排列。

import { inject, provide, type InjectionKey } from 'vue'

const ROW_LAYOUT: InjectionKey<boolean> = Symbol('cfg-row-layout')

export function provideRowLayout(): void {
  provide(ROW_LAYOUT, true)
}

export function useRowLayout(): boolean {
  return inject(ROW_LAYOUT, false)
}
