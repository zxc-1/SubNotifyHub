<script setup lang="ts">
// features/crawler/components/CrawlerSettingsModal.vue —— 设置 modal
// 旧版蓝本：templates/pages/admin_crawler.html #settingsModal + static/admin_crawler/src/api/settings.js
// 字段：默认投递目标、保存路径、115 cookie + 测试、CD2 url + 测试、浏览器类型、通知开关
import { ref, watch } from 'vue'
import { useCrawlerApi } from '../api'
import { useToast } from '@/composables/useToast'

interface Props {
  open: boolean
}
const props = defineProps<Props>()
const emit = defineEmits<{ (e: 'close'): void }>()

const api = useCrawlerApi()
const toast = useToast()

const target = ref<'115' | 'cd2'>('115')
const savePath = ref('')
// 旧 SSR 行为：表单只显示当前 target 对应的 save_path；
// 另一侧的路径从后端读到后保留在内存里，保存时一起回传，避免被 patch 清空。
const savePath115 = ref('')
const savePathCd2 = ref('')
const cookie115 = ref('') // 仅本地一次性输入，从不读后端、从不发到 /settings
const cd2Url = ref('')
const browserType = ref<'chromium' | 'firefox'>('chromium')
const notifyEnabled = ref(true)
const loading = ref(false)
const saving = ref(false)
const testing115 = ref(false)
const testingCd2 = ref(false)

interface SettingsView {
  defaults?: {
    target?: string
    save_path?: string
    save_path_115?: string
    save_path_cd2?: string
  }
  notify_enabled?: boolean
  browser_type?: string
  cd2_url?: string
  [key: string]: unknown
}

function fillForm(s: SettingsView): void {
  const defaults = s.defaults ?? {}
  target.value = String(defaults.target ?? '115') === 'cd2' ? 'cd2' : '115'
  savePath115.value = String(defaults.save_path_115 ?? '')
  savePathCd2.value = String(defaults.save_path_cd2 ?? '')
  savePath.value = String(defaults.save_path ?? '')
  cookie115.value = '' // 与旧 SSR 一致：每次打开都清空
  cd2Url.value = String(s.cd2_url ?? '')
  browserType.value = String(s.browser_type ?? 'chromium') === 'firefox' ? 'firefox' : 'chromium'
  notifyEnabled.value = s.notify_enabled !== false
}

async function loadSettings(): Promise<void> {
  loading.value = true
  try {
    const s = (await api.settings.load()) as SettingsView
    fillForm(s)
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
)

async function onSave(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    // 与旧 SSR readSettingsPayload 对齐：当前 target 的路径来自 savePath 输入框，
    // 另一侧从内存里取（首次加载时由 fillForm 注入），避免后端 patch 把另一边清空。
    const path = savePath.value.trim()
    const path115 = target.value === '115' ? path : savePath115.value
    const pathCd2 = target.value === 'cd2' ? path : savePathCd2.value
    const saved = (await api.settings.save({
      target: target.value,
      save_path: path,
      save_path_115: path115,
      save_path_cd2: pathCd2,
      cd2_url: cd2Url.value.trim(),
      browser_type: browserType.value,
      notify_enabled: notifyEnabled.value,
    })) as SettingsView
    fillForm(saved)
    toast.success('设置已保存')
    emit('close')
  } catch (err) {
    toast.error(`保存失败：${err instanceof Error ? err.message : String(err)}`)
  } finally {
    saving.value = false
  }
}

async function onTest115(): Promise<void> {
  if (testing115.value) return
  testing115.value = true
  try {
    const r = await api.settings.test115(cookie115.value)
    if (r.ok) toast.success(r.message || '115 测试通过')
    else toast.error(r.message || '115 测试失败')
  } catch (err) {
    toast.error(`测试失败：${err instanceof Error ? err.message : String(err)}`)
  } finally {
    testing115.value = false
  }
}

async function onTestCd2(): Promise<void> {
  if (testingCd2.value) return
  testingCd2.value = true
  try {
    // 后端 /settings/test-cd2 把整个 body 当 cfg 转发；旧 SSR 只发 base_url 让后端用其他默认值兜底。
    const r = await api.settings.testCd2({
      base_url: cd2Url.value.trim(),
    })
    if (r.ok) toast.success(r.message || 'CloudDrive2 连接成功')
    else toast.error(r.message || 'CloudDrive2 连接失败')
  } catch (err) {
    toast.error(`测试失败：${err instanceof Error ? err.message : String(err)}`)
  } finally {
    testingCd2.value = false
  }
}
</script>

<template>
  <div v-if="open" class="modal-overlay open" id="settingsModal" @click.self="emit('close')">
    <div
      class="modal modal-md"
      role="dialog"
      aria-modal="true"
      aria-labelledby="crawlerSettingsTitle"
    >
      <div class="modal-header">
        <h3 id="crawlerSettingsTitle">设置</h3>
        <button class="modal-close" type="button" @click="emit('close')" aria-label="关闭">
          ×
        </button>
      </div>
      <div class="modal-body">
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
          />
        </div>

        <div class="form-divider">115 凭据</div>
        <div class="form-group">
          <label class="form-label" for="settingsCookie115">Cookie（仅测试使用）</label>
          <div class="form-row">
            <input
              id="settingsCookie115"
              v-model="cookie115"
              class="form-input"
              type="password"
              placeholder="粘贴 Cookie"
              autocomplete="off"
            />
            <button
              class="btn btn-secondary"
              type="button"
              :disabled="testing115"
              @click="onTest115"
            >
              {{ testing115 ? '测试中…' : '测试' }}
            </button>
          </div>
        </div>

        <div class="form-divider">CloudDrive2</div>
        <div class="form-group">
          <label class="form-label" for="settingsCd2Url">服务地址</label>
          <input
            id="settingsCd2Url"
            v-model="cd2Url"
            class="form-input"
            type="text"
            placeholder="http://..."
          />
        </div>
        <div class="form-group">
          <div class="form-row">
            <button
              class="btn btn-secondary"
              type="button"
              :disabled="testingCd2"
              @click="onTestCd2"
            >
              {{ testingCd2 ? '测试中…' : '测试连接' }}
            </button>
          </div>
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
      </div>
      <div class="modal-footer">
        <button class="btn btn-secondary" type="button" @click="emit('close')">取消</button>
        <button class="btn btn-primary" type="button" :disabled="saving" @click="onSave">
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </div>
    </div>
  </div>
</template>
