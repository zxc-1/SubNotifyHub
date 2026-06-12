<script setup lang="ts" generic="T">
// components/DataTable.vue —— dedup 三表共享表格骨架（card 壳 + 虚拟滚动 + 分页）
// 收敛 PendingTable / OperationsTable / WhitelistTable 的重复样板：
//   .dedup-card 壳、header、wrap、empty、<table class="dt-table">、虚拟 spacer 行、.dedup-pager。
//
// 设计边界（重要）：
// - 纯展示骨架，不含任何业务动作（approve/reject/undo/delete 全部留在 feature 组件的 slot 里）。
// - 不内建选择模型：多选的 select-all/行 checkbox 由调用方放进 header/cell slot
//   （保留 store 逻辑与 e2e 标记 .pd-check / #pd-check-all）。
// - 渲染于调用方已有的 .legacy-page-dedup 祖先内，命名空间 CSS（.dt-table/.dedup-card…）正常命中。
// - 保留 e2e/CSS 硬契约：wrap 的 id/class、行 data-* 属性、.dedup-pager。
//
// 列定义：columns: { key, header?, width?, align?, cellClass? }[]
//   表头默认渲染 header 文本，可用具名插槽 header-<key> 覆盖（如 select-all checkbox）。
//   单元格默认渲染 row[key]，可用具名插槽 cell-<key> 覆盖（绝大多数列都会用）。
import { computed } from 'vue'
import { useVirtualList } from '@/composables/useVirtualList'

export interface DataTableColumn {
  key: string
  header?: string
  width?: string
  align?: 'left' | 'right' | 'center'
  /** 单元格 td 的附加 class，如 dt-row-actions */
  cellClass?: string
}

export interface DataTablePagination {
  page: number
  total: number
  pageSize: number
}

const props = withDefaults(
  defineProps<{
    columns: DataTableColumn[]
    items: T[]
    rowKey: (row: T) => string
    loading?: boolean
    /** 行的 data-* 属性（如 { 'data-op-id': id }），用于保留 e2e 选择器 */
    rowAttrs?: (row: T) => Record<string, string>
    /** 表格外层 wrap 的 id（保留 e2e/CSS 契约，如 pd-wrap / ops-wrap） */
    wrapId?: string
    /** 表格外层 wrap 的 class（如 pd-wrap / ops-wrap / wl-table-wrap） */
    wrapClass?: string
    /** table 的附加 class（如 pd-table） */
    tableClass?: string
    /** 虚拟滚动配置；不传则全量渲染 */
    virtual?: { itemHeight: number; overscan?: number } | null
    /** 分页；不传则不渲染 pager */
    pagination?: DataTablePagination | null
  }>(),
  {
    loading: false,
    rowAttrs: undefined,
    wrapId: undefined,
    wrapClass: undefined,
    tableClass: undefined,
    virtual: null,
    pagination: null,
  },
)

const emit = defineEmits<{ 'update:page': [page: number] }>()

const colSpan = computed(() => props.columns.length)
const isEmpty = computed(() => !props.items.length && !props.loading)

// useVirtualList 不能条件调用：始终实例化，仅在 props.virtual 存在时使用其输出。
const itemsRef = computed(() => props.items)
const {
  containerRef,
  visibleItems,
  containerStyle,
  paddingTop,
  paddingBottom,
} = useVirtualList<T>({
  items: itemsRef,
  itemHeight: computed(() => props.virtual?.itemHeight ?? 1),
  overscan: computed(() => props.virtual?.overscan ?? 5),
})

// 虚拟模式下渲染可见项；否则全量。统一成 { data } 形态供模板用。
const renderRows = computed(() =>
  props.virtual ? visibleItems.value : props.items.map((data) => ({ data })),
)

const totalPages = computed(() =>
  props.pagination
    ? Math.max(1, Math.ceil(props.pagination.total / Math.max(1, props.pagination.pageSize)))
    : 1,
)

function goPage(p: number): void {
  if (!props.pagination) return
  emit('update:page', Math.max(1, Math.min(totalPages.value, p)))
}
</script>

<template>
  <div class="dedup-card">
    <div class="dedup-card-header">
      <div class="dedup-card-title"><slot name="title" /></div>
      <div class="dedup-card-actions"><slot name="actions" /></div>
    </div>
    <div class="dedup-card-body" style="padding: 0">
      <div
        :id="wrapId"
        ref="containerRef"
        :class="wrapClass"
        :style="virtual ? containerStyle : undefined"
      >
        <slot v-if="isEmpty" name="empty">
          <div class="empty-state"><h3>暂无数据</h3></div>
        </slot>
        <table v-else class="dt-table" :class="tableClass">
          <thead>
            <tr>
              <th
                v-for="col in columns"
                :key="col.key"
                :style="col.width ? { width: col.width } : undefined"
              >
                <slot :name="`header-${col.key}`">{{ col.header }}</slot>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-if="virtual && paddingTop !== '0px'"
              class="virtual-spacer"
              aria-hidden="true"
            >
              <td :style="{ height: paddingTop, padding: 0, borderBottom: 0 }" :colspan="colSpan"></td>
            </tr>
            <tr
              v-for="{ data: row } in renderRows"
              :key="rowKey(row as T)"
              v-bind="rowAttrs ? rowAttrs(row as T) : undefined"
            >
              <td
                v-for="col in columns"
                :key="col.key"
                :class="col.cellClass"
                :style="col.align ? { textAlign: col.align } : undefined"
              >
                <slot :name="`cell-${col.key}`" :row="row as T">{{
                  (row as Record<string, unknown>)[col.key]
                }}</slot>
              </td>
            </tr>
            <tr
              v-if="virtual && paddingBottom !== '0px'"
              class="virtual-spacer"
              aria-hidden="true"
            >
              <td
                :style="{ height: paddingBottom, padding: 0, borderBottom: 0 }"
                :colspan="colSpan"
              ></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="pagination" class="dedup-pager">
        <template v-if="pagination.total > 0">
          <button
            class="btn btn-secondary btn-sm"
            type="button"
            data-act="prev"
            :disabled="pagination.page <= 1"
            @click="goPage(pagination.page - 1)"
          >
            上一页
          </button>
          <span class="pager-info"><slot name="pager-info" :total-pages="totalPages" /></span>
          <button
            class="btn btn-secondary btn-sm"
            type="button"
            data-act="next"
            :disabled="pagination.page >= totalPages"
            @click="goPage(pagination.page + 1)"
          >
            下一页
          </button>
        </template>
      </div>
    </div>
  </div>
</template>
