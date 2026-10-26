// features/config/layout.ts —— 字段排版上下文
// CfgSection 里的字段渲染成设置卡片（CfgTile：标题、读数、控件、说明）；
// 不在 CfgSection 里时（Rapid 面板、账号弹窗）保持原来的上下排列。

import { inject, provide, type InjectionKey } from 'vue'

const TILE_LAYOUT: InjectionKey<boolean> = Symbol('cfg-tile-layout')

export function provideTileLayout(): void {
  provide(TILE_LAYOUT, true)
}

export function useTileLayout(): boolean {
  return inject(TILE_LAYOUT, false)
}
