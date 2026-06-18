<script setup lang="ts">
// components/CmdPalette.vue —— ⌘K 命令面板视图层
import { ref, watch, nextTick } from 'vue'
import { useCmdPalette } from '@/composables/useCmdPalette'
import Icon from './Icon.vue'

const cmd = useCmdPalette()
const inputRef = ref<HTMLInputElement | null>(null)
const activeIndex = ref(0)

watch(
  () => cmd.state.open,
  async (open) => {
    if (open) {
      activeIndex.value = 0
      await nextTick()
      inputRef.value?.focus()
    }
  },
)

watch(
  () => cmd.filtered.value,
  () => {
    activeIndex.value = 0
  },
)

function onKey(e: KeyboardEvent): void {
  const total = cmd.filtered.value.length
  if (!total) return
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % total
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + total) % total
  } else if (e.key === 'Enter') {
    e.preventDefault()
    const c = cmd.filtered.value[activeIndex.value]
    if (c) cmd.execute(c)
  }
}

function onBackdrop(e: MouseEvent): void {
  if (e.target === e.currentTarget) cmd.close()
}
</script>

<template>
  <Teleport to="body">
    <Transition name="cmd">
      <div v-if="cmd.state.open" class="cmd-overlay" @click="onBackdrop">
        <div class="cmd-panel" role="dialog" aria-modal="true" aria-label="命令面板">
          <div class="cmd-input-wrap">
            <Icon name="search" :size="16" />
            <input
              ref="inputRef"
              v-model="cmd.state.query"
              type="text"
              placeholder="搜索命令..."
              aria-label="搜索命令"
              autocomplete="off"
              spellcheck="false"
              @keydown="onKey"
            />
            <span class="kbd-hint">esc</span>
          </div>
          <div class="cmd-list" role="listbox">
            <button
              v-for="(c, i) in cmd.filtered.value"
              :key="c.id"
              class="cmd-item"
              :class="{ active: i === activeIndex }"
              type="button"
              role="option"
              :aria-selected="i === activeIndex"
              @click="cmd.execute(c)"
              @mouseenter="activeIndex = i"
            >
              <span v-if="c.icon" class="cmd-item-icon"><Icon :name="c.icon" /></span>
              <span class="cmd-item-title">{{ c.title }}</span>
              <span v-if="c.hint" class="cmd-item-hint">{{ c.hint }}</span>
              <span v-if="c.group" class="cmd-item-group">{{ c.group }}</span>
            </button>
            <div v-if="!cmd.filtered.value.length" class="cmd-empty">未找到命令</div>
          </div>
          <div class="cmd-footer">
            <span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
            <span><kbd>↵</kbd> 执行</span>
            <span><kbd>esc</kbd> 关闭</span>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.cmd-overlay {
  position: fixed;
  inset: 0;
  z-index: var(--z-cmd-palette);
  background: rgba(0, 0, 0, 0.5);
  backdrop-filter: blur(6px);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 12vh;
}
.cmd-panel {
  width: min(620px, 92vw);
  background: var(--glass-bg-strong);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
  overflow: hidden;
}
.cmd-input-wrap {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--divider);
  color: var(--text-faint);
}
.cmd-input-wrap input {
  flex: 1;
  background: transparent;
  border: 0;
  outline: 0;
  color: var(--text);
  font-size: var(--fs-md);
}
.kbd-hint {
  font-size: var(--fs-xs);
  color: var(--text-faint);
  padding: 2px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
.cmd-list {
  max-height: 48vh;
  overflow-y: auto;
  padding: var(--space-2);
}
.cmd-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  text-align: left;
  font-size: var(--fs-base);
  color: var(--text);
}
.cmd-item.active {
  background: var(--surface-2);
}
.cmd-item-icon {
  color: var(--text-faint);
  display: inline-flex;
}
.cmd-item-title {
  flex: 1;
}
.cmd-item-hint,
.cmd-item-group {
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.cmd-empty {
  padding: var(--space-4);
  text-align: center;
  color: var(--text-faint);
  font-size: var(--fs-sm);
}
.cmd-footer {
  display: flex;
  gap: var(--space-4);
  padding: var(--space-2) var(--space-5);
  border-top: 1px solid var(--divider);
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
kbd {
  display: inline-block;
  padding: 1px 5px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  margin-right: 2px;
  font-family: inherit;
  font-size: var(--fs-xs);
}

.cmd-enter-active,
.cmd-leave-active {
  transition: opacity var(--motion-fast) var(--easing);
}
.cmd-enter-active .cmd-panel,
.cmd-leave-active .cmd-panel {
  transition: transform var(--motion) var(--easing-out);
}
.cmd-enter-from,
.cmd-leave-to {
  opacity: 0;
}
.cmd-enter-from .cmd-panel,
.cmd-leave-to .cmd-panel {
  transform: translateY(-12px);
}
</style>
