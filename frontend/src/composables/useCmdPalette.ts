// composables/useCmdPalette.ts —— ⌘K 命令面板
// 全局命令 + 路由级命令；路由切换时由 router.afterEach 清理路由级

import { reactive, computed } from 'vue'

export interface Command {
  id: string
  title: string
  hint?: string
  icon?: string
  group?: string
  scope?: 'global' | 'route'
  action: () => void | Promise<void>
}

const state = reactive<{
  open: boolean
  query: string
  globalCmds: Command[]
  routeCmds: Command[]
}>({
  open: false,
  query: '',
  globalCmds: [],
  routeCmds: [],
})

const allCommands = computed<Command[]>(() => [...state.globalCmds, ...state.routeCmds])

const filtered = computed<Command[]>(() => {
  const q = state.query.trim().toLowerCase()
  if (!q) return allCommands.value
  return allCommands.value.filter(
    (c) => c.title.toLowerCase().includes(q) || c.hint?.toLowerCase().includes(q),
  )
})

export function useCmdPalette() {
  function registerGlobal(cmds: Command[]): () => void {
    state.globalCmds.push(...cmds)
    return () => {
      const ids = new Set(cmds.map((c) => c.id))
      state.globalCmds = state.globalCmds.filter((c) => !ids.has(c.id))
    }
  }
  function registerRoute(cmds: Command[]): void {
    state.routeCmds.push(...cmds)
  }
  function clearRoute(): void {
    state.routeCmds = []
  }
  function open(): void {
    state.open = true
    state.query = ''
  }
  function close(): void {
    state.open = false
  }
  function toggle(): void {
    if (state.open) close()
    else open()
  }
  async function execute(cmd: Command): Promise<void> {
    close()
    await cmd.action()
  }
  return {
    state,
    filtered,
    registerGlobal,
    registerRoute,
    clearRoute,
    open,
    close,
    toggle,
    execute,
  }
}
