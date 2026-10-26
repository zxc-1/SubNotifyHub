<script setup lang="ts">
// features/config/components/panels/Cd2Panel.vue —— CloudDrive2（cd2）投递
// CD2 是 NSFW 爬虫的两个离线投递目标之一（另一个是 115）。投递写入任务表，
// 后台循环把磁力链接提交给 CD2 并轮询进度；每一轮都重新读配置，所以字段改动不用重启。
// 两种连接方式底层都是不加密的 gRPC（integrations/cd2_transport.py），区别只在登录方式：
//   cloudapi：用户名 + 密码，构造客户端时同步调用 GetToken 登录；
//   grpc：预先签发的 Token，测试时只检查非空、不发 RPC（stat("/") 直接返回）。
// 测试接口 /admin/crawler/api/settings/test-cd2：成功返回 {status:"OK"}，失败抛带原因的错误。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useCrawlerApi } from '@/features/crawler/api'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgCopy from '../CfgCopy.vue'
import PanelHeader from '../PanelHeader.vue'
import ProbeCard, { type ProbeFact } from '../ProbeCard.vue'
import { useConfigStore } from '../../store'
import { isPhantom } from '../../utils'

const CD2_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/><path d="M9 13l2 2 4-4"/></svg>`

const MODE_OPTIONS = [
  { value: 'cloudapi', label: 'CloudAPI', hint: '账号登录' },
  { value: 'grpc', label: 'gRPC', hint: 'Token' },
]

const store = useConfigStore()
const crawlerApi = useCrawlerApi()
const toast = useToast()
const { current, original, services } = storeToRefs(store)

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

function text(id: string): string {
  return String(current.value[id] ?? '').trim()
}

const enabled = computed(() => truthy(current.value.crawler_cd2_enabled))
const mode = computed(() => (text('crawler_cd2_mode') === 'grpc' ? 'grpc' : 'cloudapi'))
const testing = computed(() => services.value.cd2?.status === 'loading')

// 和后端 cd2_client._norm_path 一致：补开头的 /，去末尾的 /。
const savePathPreview = computed(() => {
  const raw = text('crawler_cd2_save_path')
  if (!raw) return ''
  let p = raw.startsWith('/') ? raw : `/${raw}`
  if (p.length > 1 && p.endsWith('/')) p = p.slice(0, -1)
  return p
})

const target = computed(() => {
  if (mode.value === 'grpc') {
    const addr = text('crawler_cd2_grpc_addr')
    if (addr) return addr
    return text('crawler_cd2_base_url')
      .replace(/^[a-z]+:\/\//i, '')
      .split('/')[0]
  }
  return text('crawler_cd2_base_url')
})

const missing = computed<string[]>(() => {
  const out: string[] = []
  if (mode.value === 'cloudapi') {
    if (!text('crawler_cd2_base_url')) out.push('服务地址')
    if (!text('crawler_cd2_username')) out.push('用户名')
    if (!text('crawler_cd2_password')) out.push('密码')
  } else {
    if (!target.value) out.push('gRPC 地址或服务地址')
    if (!text('crawler_cd2_token')) out.push('Token')
  }
  if (!savePathPreview.value) out.push('保存路径')
  return out
})

const facts = computed<ProbeFact[]>(() => [
  { label: '连接方式', value: mode.value === 'grpc' ? 'gRPC · Token' : 'CloudAPI · 账号登录' },
  { label: '目标地址', value: target.value || '未填写', mono: !!target.value },
  { label: '保存路径', value: savePathPreview.value || '未填写', mono: !!savePathPreview.value },
])

// 整句在脚本里拼好：模板里分支之间的换行会被渲染成空格，显示成「可用。 两种方式」。
const testNote = computed(() => {
  const head =
    mode.value === 'grpc'
      ? 'gRPC 模式下这一步只检查 Token 和地址不为空，没有真正连接 CD2；实际投递一次才能确认连通。'
      : '用表单里的地址和账号登录 CD2，登录成功说明两者可用。'
  return `${head}两种方式都不检查保存路径是否存在。`
})

const callbackUrl = `${window.location.origin}/cd2/task`

// 只提交本次新输入的密码和 Token；没改过时不传，由后端用已保存的值，避免把脱敏串当成真实密码。
function changedSecret(id: string): string | null {
  const now = String(current.value[id] ?? '')
  const saved = String(original.value[id] ?? '')
  if (!now || now === saved || isPhantom(now)) return null
  return now
}

async function onTest(): Promise<void> {
  store.setServiceState('cd2', { status: 'loading' })
  const t0 = performance.now()
  const testedMode = mode.value
  const payload: Record<string, unknown> = {
    mode: testedMode,
    base_url: text('crawler_cd2_base_url'),
    grpc_addr: text('crawler_cd2_grpc_addr'),
    username: text('crawler_cd2_username'),
  }
  const password = changedSecret('crawler_cd2_password')
  if (password) payload.password = password
  const token = changedSecret('crawler_cd2_token')
  if (token) payload.token = token
  try {
    await crawlerApi.settings.testCd2(payload)
    const ms = performance.now() - t0
    if (testedMode === 'grpc') {
      store.setServiceState('cd2', {
        status: 'warn',
        latency_ms: ms,
        message: 'Token 和地址都已填写，但这一步没有真正连接 CD2',
        facts: { mode: testedMode },
      })
      toast.warn('配置完整，但没有真正连接 CD2；实际投递一次才能确认连通')
    } else {
      store.setServiceState('cd2', {
        status: 'ok',
        latency_ms: ms,
        message: '登录成功',
        facts: { mode: testedMode },
      })
      toast.success('CloudDrive2 登录成功')
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('cd2', { status: 'err', message: msg, facts: { mode: testedMode } })
    toast.error(`CloudDrive2 不可用：${msg}`)
  }
}
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="cd2">
    <PanelHeader
      :icon="CD2_ICON"
      service="cd2"
      title="CloudDrive2"
      subtitle="NSFW 离线投递 · 连接 · 回调"
      :show-status-pill="false"
    >
      <template #actions>
        <FieldSwitch
          id="crawler_cd2_enabled"
          :label="enabled ? '投递已启用' : '投递已关闭'"
          compact
        />
      </template>
    </PanelHeader>
    <div class="svc-panel-body">
      <div class="cfg-overview">
        <ProbeCard
          service="cd2"
          :ok-text="'登录成功'"
          warn-text="配置完整 · 未连接"
          :facts="facts"
          :action-text="mode === 'grpc' ? '检查配置' : '测试登录'"
          :action-busy="testing"
          @action="onTest"
        >
          <CfgNote v-if="!enabled" tone="warn">
            投递已关闭：拒绝新的 CD2
            投递；已经排队或已提交的任务保持原状态，不会变成失败，重新开启后继续处理。
          </CfgNote>
          <CfgNote v-else-if="missing.length" tone="warn">
            还缺：{{ missing.join('、') }}。
          </CfgNote>
          <template #note>{{ testNote }}</template>
        </ProbeCard>
      </div>

      <CfgSection title="连接" :collapsible="false">
        <FieldChoice
          id="crawler_cd2_mode"
          label="连接方式"
          :options="MODE_OPTIONS"
          fallback="cloudapi"
          unknown-hint="后端会按 CloudAPI 处理"
        />
        <!-- CloudAPI 只有一个地址字段，占满整行；gRPC 时和 gRPC 地址并排。 -->
        <div :class="mode === 'grpc' ? 'cfg-grid' : 'cfg-stack'">
          <FieldInput
            id="crawler_cd2_base_url"
            label="服务地址"
            type="url"
            placeholder="http://127.0.0.1:19798"
            :required="mode === 'cloudapi'"
            :hint="
              mode === 'grpc' ? 'gRPC 地址留空时，用这里的 host:port。' : 'CloudDrive2 的访问地址。'
            "
          />
          <FieldInput
            v-if="mode === 'grpc'"
            id="crawler_cd2_grpc_addr"
            label="gRPC 地址"
            placeholder="127.0.0.1:19798"
            hint="会去掉协议头和路径，只保留 host:port。"
          />
        </div>
        <div v-if="mode === 'cloudapi'" class="cfg-grid">
          <FieldInput
            id="crawler_cd2_username"
            label="用户名"
            placeholder="CloudDrive2 登录账号"
            required
          />
          <FieldSecret id="crawler_cd2_password" label="密码" placeholder="CloudDrive2 登录密码" />
        </div>
        <FieldSecret
          v-else
          id="crawler_cd2_token"
          label="Token"
          placeholder="CloudDrive2 预先签发的 API Token"
        />
        <CfgNote>
          两种方式都是不加密的 gRPC，把地址写成
          <code>https://</code>
          也不会加密；只建议在本机或可信内网使用。切换方式时，另一种方式的字段会隐藏，但已填的值保留。
        </CfgNote>
      </CfgSection>

      <CfgSection title="投递目标" :collapsible="false">
        <FieldInput
          id="crawler_cd2_save_path"
          label="保存路径"
          placeholder="/115/NSFW"
          required
          :hint="
            savePathPreview
              ? `实际使用：${savePathPreview}。修改只影响之后入队的任务，已排队的任务优先用入队时记下的路径。`
              : 'CD2 虚拟目录里的默认目标目录。会自动补上开头的 /、去掉末尾的 /。'
          "
        />
        <FieldSwitch
          id="crawler_cd2_auto_mkdir"
          label="自动创建目录"
          desc="开启时，提交前逐级查找目录，缺的就创建。"
        />
      </CfgSection>

      <CfgSection title="任务进度查询">
        <p class="cfg-sec-desc">
          只在查询任务进度的最后一级兜底里使用：某些 CD2 gRPC
          版本要填了才能查到离线任务进度。和提交无关。
        </p>
        <div class="cfg-grid">
          <FieldInput id="crawler_cd2_cloud_name" label="云盘名称" placeholder="例如 115" />
          <FieldInput
            id="crawler_cd2_cloud_account_id"
            label="云盘账号 ID"
            placeholder="cloud account id"
          />
        </div>
      </CfgSection>

      <CfgSection title="回调鉴权">
        <CfgCopy label="回调地址" code-id="cd2-callback" :value="callbackUrl" />
        <FieldSecret
          id="crawler_cd2_webhook_secret"
          label="回调 Secret"
          placeholder="留空表示不鉴权"
          hint="保护 POST /cd2/task：调用方把 token 放在 X-CD2-Token 请求头或 ?token= 参数里。"
        />
        <CfgNote tone="warn">
          留空表示不鉴权，任何能访问这个接口的人都能伪造任务状态并触发通知。
        </CfgNote>
        <p class="cfg-sec-desc">
          任务完成主要靠后台轮询发现；CD2 不一定会调用这个接口，回调只是补充。
        </p>
      </CfgSection>
    </div>
  </article>
</template>
