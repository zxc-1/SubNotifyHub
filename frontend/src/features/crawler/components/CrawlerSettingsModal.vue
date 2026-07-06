<script setup lang="ts">
// features/crawler/components/CrawlerSettingsModal.vue —— 设置 modal
// 字段：默认投递目标、保存路径、浏览器类型、通知开关、外部搜索站点（P1-B）。
// 注意：115 凭据测试与 cd2 连接配置已迁移到「配置页」统一管理（115 面板 / cd2 面板）。
// 本弹窗只保留快速投递相关的偏好（投递目标、115 保存路径、浏览器、通知）+ 全局搜索站点。
// target=cd2 时保存路径仅作只读回填展示，cd2 的保存路径由配置页统一管理。
// settings 单一来源在 store：开时 store.loadSettings，保存走 store.saveSettingsPatch，
// 成功后 store 立即 applySettings，让已打开的详情页立即用新 provider，无需整页刷新。
import { ref, watch } from 'vue'
import { useCrawlerStore } from '../store'
import { useToast } from '@/composables/useToast'
import Modal from '@/components/Modal.vue'
import {
  DEFAULT_SEARCH_PROVIDERS,
  normalizeSearchProviders,
  type SearchProvider,
} from '../searchProviders'

interface Props {
  open: boolean
}
const props = defineProps<Props>()
const emit = defineEmits<{ (e: 'close'): void }>()

const store = useCrawlerStore()
const toast = useToast()

const target = ref<'115' | 'cd2'>('115')
const savePath = ref('')
// 旧 SSR 行为：表单只显示当前 target 对应的 save_path；
// 115 一侧的路径从后端读到后保留在内存里，保存时一起回传，避免被 patch 清空。
// cd2 一侧的保存路径已迁移到配置页统一管理，这里只读回填。
const savePath115 = ref('')
const savePathCd2 = ref('')
const browserType = ref<'chromium' | 'firefox'>('chromium')
const notifyEnabled = ref(true)
// 外部搜索站点行（可编辑草稿，保存前 normalize）。
const providerRows = ref<SearchProvider[]>([])
const loading = ref(false)
const saving = ref(false)

interface SettingsView {
  defaults?: {
    target?: string
    save_path?: string
    save_path_115?: string
    save_path_cd2?: string
  }
  notify_enabled?: boolean
  browser_type?: string
  [key: string]: unknown
}

function fillForm(): void {
  const s = (store.settings ?? {}) as SettingsView
  const defaults = s.defaults ?? {}
  target.value = String(defaults.target ?? '115') === 'cd2' ? 'cd2' : '115'
  savePath115.value = String(defaults.save_path_115 ?? '')
  savePathCd2.value = String(defaults.save_path_cd2 ?? '')
  savePath.value = String(defaults.save_path ?? '')
  browserType.value = String(s.browser_type ?? 'chromium') === 'firefox' ? 'firefox' : 'chromium'
  notifyEnabled.value = s.notify_enabled !== false
  // 搜索站点用 store 已归一化的 searchProviders 做草稿初值（深拷贝，避免直接改 store）。
  providerRows.value = store.searchProviders.map((p) => ({ name: p.name, url: p.url }))
}

async function loadSettings(): Promise<void> {
  loading.value = true
  try {
    await store.loadSettings()
    fillForm()
  } catch (err) {
    toast.error(`加载设置失败：${err instanceof Error ? err.message : String(err)}`)
  } finally {
    loading.value = false
  }
}

watch(
  () => props.open,
  (v) => {
    if (v) void loadSettings()
  },
  { immediate: true },
)

function addProviderRow(): void {
  providerRows.value = [...providerRows.value, { name: '', url: '' }]
}

function removeProviderRow(index: number): void {
  providerRows.value = providerRows.value.filter((_, i) => i !== index)
}

function restoreDefaultProviders(): void {
  providerRows.value = DEFAULT_SEARCH_PROVIDERS.map((p) => ({ name: p.name, url: p.url }))
}

async function onSave(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    // 当前 target 的路径来自 savePath 输入框。
    // 115 一侧另存内存值回传，避免后端 patch 把另一边清空；
    // cd2 的保存路径由配置页统一管理，这里不回传（后端也已忽略）。
    const path = savePath.value.trim()
    const path115 = target.value === '115' ? path : savePath115.value
    // 搜索站点保存前前端 normalize（镜像后端强校验），非法行丢弃；后端仍做最终强校验。
    const searchProviders = normalizeSearchProviders(providerRows.value)
    const res = await store.saveSettingsPatch({
      target: target.value,
      save_path: path,
      save_path_115: path115,
      browser_type: browserType.value,
      notify_enabled: notifyEnabled.value,
      searchProviders,
    })
    if (!res.ok) {
      toast.error(`保存失败：${res.detail ?? '未知错误'}`)
      return
    }
    fillForm()
    toast.success('设置已保存')
    emit('close')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Modal :open="open" id="settingsModal" title="设置" feature="crawler" @close="emit('close')">
    <div class="form-divider">默认投递目标</div>
    <div class="form-group">
      <div class="radio-group">
        <label class="radio-option">
          <input type="radio" v-model="target" value="115" />
          <span>115 网盘</span>
        </label>
        <label class="radio-option">
          <input type="radio" v-model="target" value="cd2" />
          <span>CloudDrive2</span>
        </label>
      </div>
    </div>
    <div class="form-group">
      <label class="form-label" for="settingsSavePath">保存路径</label>
      <input
        id="settingsSavePath"
        v-model="savePath"
        class="form-input"
        type="text"
        placeholder="/path/to/save"
        :readonly="target === 'cd2'"
      />
      <p v-if="target === 'cd2'" class="form-hint">
        CloudDrive2 的连接配置与保存路径已迁移到「配置页 → CloudDrive2」统一管理，此处仅作只读展示。
      </p>
    </div>

    <div class="form-group">
      <label class="form-label">浏览器类型</label>
      <div class="radio-group">
        <label class="radio-option">
          <input type="radio" v-model="browserType" value="chromium" />
          <span>Chromium</span>
        </label>
        <label class="radio-option">
          <input type="radio" v-model="browserType" value="firefox" />
          <span>Firefox</span>
        </label>
      </div>
    </div>
    <div class="form-group">
      <label class="radio-option">
        <input v-model="notifyEnabled" type="checkbox" />
        <span>开启投递结果通知</span>
      </label>
    </div>

    <div class="form-divider">外部搜索站点</div>
    <div class="form-group">
      <p class="form-hint">
        详情页外部搜索按钮使用的站点。URL 模板须含且仅含一个 %s 作为搜索词占位。改动全局生效。
      </p>
      <div
        v-for="(row, i) in providerRows"
        :key="i"
        class="search-provider-row"
        data-test="search-provider-row"
      >
        <input
          v-model="row.name"
          class="form-input search-provider-name"
          type="text"
          placeholder="名称"
          data-test="search-provider-name"
        />
        <input
          v-model="row.url"
          class="form-input search-provider-url"
          type="text"
          placeholder="https://example.com/search/%s"
          data-test="search-provider-url"
        />
        <button
          class="btn btn-secondary search-provider-remove"
          type="button"
          aria-label="删除站点"
          data-test="search-provider-remove"
          @click="removeProviderRow(i)"
        >
          删除
        </button>
      </div>
      <div class="search-provider-actions">
        <button
          class="btn btn-secondary"
          type="button"
          data-test="search-provider-add"
          @click="addProviderRow"
        >
          + 添加站点
        </button>
        <button
          class="btn btn-secondary"
          type="button"
          data-test="search-provider-restore"
          @click="restoreDefaultProviders"
        >
          恢复默认
        </button>
      </div>
    </div>

    <template #footer>
      <button class="btn btn-secondary" type="button" @click="emit('close')">取消</button>
      <button class="btn btn-primary" type="button" :disabled="saving" @click="onSave">
        {{ saving ? '保存中…' : '保存' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
/* 设置弹层分组标题分隔线私有样式（从 crawler.css forms 段迁入，去 .legacy-page-crawler 前缀）。
   .modal/.form-* 等容器与原子仍由 crawler.css 全局提供（多组件共享）。 */
.form-divider {
  font-size: var(--fs-xs);
  font-weight: 700;
  color: var(--accent-text);
  text-transform: uppercase;
  letter-spacing: 1.5px;
  margin: 22px 0 14px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}
.form-divider:first-child {
  margin-top: 0;
}
.search-provider-row {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
  align-items: center;
}
.search-provider-name {
  flex: 0 0 30%;
}
.search-provider-url {
  flex: 1 1 auto;
}
.search-provider-remove {
  flex: 0 0 auto;
}
.search-provider-actions {
  display: flex;
  gap: 8px;
}
</style>
