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
import CfgHero from '../CfgHero.vue'
import CfgFlow, { type FlowNode } from '../CfgFlow.vue'
import { useConfigStore } from '../../store'
import { useProbe } from '../../probe'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'

const CD2_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/><path d="M9 13l2 2 4-4"/></svg>`

const MODE_OPTIONS = [
  {
    value: 'cloudapi',
    label: 'CloudAPI',
    hint: '账号登录',
    desc: '用 CloudDrive2 的用户名和密码登录。',
  },
  { value: 'grpc', label: 'gRPC', hint: 'Token', desc: '用 CloudDrive2 预先签发的 API Token。' },
]

const store = useConfigStore()
const crawlerApi = useCrawlerApi()
const toast = useToast()
const { current, original, services } = storeToRefs(store)
const probe = useProbe('cd2')

function truthy(v: unknown): boolean {
  return v === true || v === 'true' || v === 1 || v === '1'
}

function text(id: string): string {
  return String(current.value[id] ?? '').trim()
}

const enabled = computed(() => truthy(current.value.crawler_cd2_enabled))
const mode = computed(() => (text('crawler_cd2_mode') === 'grpc' ? 'grpc' : 'cloudapi'))
const testing = computed(() => services.value.cd2?.status === 'loading')
// CRAWLER_DELIVER_CD2_AUTO_MKDIR 后端默认 True：字段缺失时按开启显示。
const autoMkdir = computed(() => {
  const v = current.value.crawler_cd2_auto_mkdir
  return v == null || v === '' ? true : truthy(v)
})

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

// 概览：爬虫投递 → CloudDrive2 → 保存到哪个目录。
const nodes = computed<FlowNode[]>(() => {
  const p = probe.value
  const conn: FlowNode = {
    key: 'cd2',
    label: 'CLOUDDRIVE2',
    icon: ICON.cloud,
    focus: enabled.value,
    text: true,
    value:
      p.status === 'ok'
        ? '登录成功'
        : p.status === 'warn'
          ? '配置完整 · 未连接'
          : p.status === 'err'
            ? '不可用'
            : p.status === 'loading'
              ? '检测中…'
              : missing.value.length
                ? '配置不完整'
                : '未测试',
    tone:
      p.status === 'ok'
        ? 'ok'
        : p.status === 'warn'
          ? 'warn'
          : p.status === 'err'
            ? 'err'
            : missing.value.length && enabled.value
              ? 'warn'
              : undefined,
    lines: [
      {
        text: mode.value === 'grpc' ? 'gRPC · 预签发 Token' : 'CloudAPI · 账号登录',
        tone: 'accent',
      },
      { text: target.value || '未填写地址' },
    ],
  }
  if (p.message) conn.lines!.push({ text: p.message, tone: p.status === 'err' ? 'err' : 'warn' })
  else if (missing.value.length)
    conn.lines!.push({ text: `还缺：${missing.value.join('、')}`, tone: 'warn' })
  return [
    {
      key: 'source',
      label: 'NSFW 投递',
      icon: ICON.download,
      text: true,
      value: enabled.value ? '已启用' : '已关闭',
      tone: enabled.value ? 'ok' : 'warn',
      lines: enabled.value
        ? [
            { text: '爬虫的磁力链接提交到 CD2', tone: 'accent' },
            { text: '后台轮询进度，每一轮重新读配置' },
          ]
        : [{ text: '拒绝新的投递；已排队的任务保持原状态', tone: 'warn' }],
    },
    conn,
    {
      key: 'path',
      label: '保存到',
      icon: ICON.folder,
      text: true,
      value: savePathPreview.value || '未填写',
      tone: savePathPreview.value ? undefined : 'warn',
      lines: [
        {
          text: autoMkdir.value ? '目录不存在时自动创建' : '目录要事先建好',
          tone: autoMkdir.value ? 'accent' : undefined,
        },
        { text: 'CD2 虚拟目录里的路径' },
      ],
    },
  ]
})

// 测试证明了什么：放在按钮的悬停提示里。
const testNote = computed(() => {
  const head =
    mode.value === 'grpc'
      ? 'gRPC 模式下这一步只检查 Token 和地址不为空，没有真正连接 CD2；实际投递一次才能确认连通。'
      : '用表单里的地址和账号登录 CD2，登录成功说明两者可用。'
  return `${head}两种方式都不检查保存路径是否存在。`
})

const callbackUrl = `${window.location.origin}/cd2/task`
// 留空不鉴权的风险只在真的没设置时提示：已保存的 Secret 在输入框里显示为空，但仍然有效。
const secretMissing = computed(
  () =>
    !text('crawler_cd2_webhook_secret') &&
    !String(original.value.crawler_cd2_webhook_secret ?? '').trim(),
)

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
    <CfgHero
      :icon="CD2_ICON"
      title="CloudDrive2"
      subtitle="NSFW 离线投递 · 连接 · 回调"
      service="cd2"
      ok-text="登录成功"
      warn-text="配置完整 · 未连接"
      :action-text="mode === 'grpc' ? '检查配置' : '测试登录'"
      :action-title="testNote"
      :action-busy="testing"
      @action="onTest"
    >
      <template #switch>
        <FieldSwitch
          id="crawler_cd2_enabled"
          :label="enabled ? '投递已启用' : '投递已关闭'"
          compact
        />
      </template>
    </CfgHero>
    <div class="svc-panel-body">
      <section class="svc-section cfg-overview">
        <CfgFlow :nodes="nodes" label="NSFW 离线投递经过 CloudDrive2 的路径" />
      </section>

      <CfgSection
        title="连接"
        :meta="mode === 'grpc' ? 'gRPC · Token' : 'CloudAPI · 账号登录'"
        footnote="两种方式都是不加密的 gRPC，地址写成 https:// 也不会加密，只建议在本机或可信内网使用。切换方式时另一种方式的字段会隐藏，已填的值保留。"
      >
        <FieldChoice
          id="crawler_cd2_mode"
          label="连接方式"
          :options="MODE_OPTIONS"
          fallback="cloudapi"
          unknown-hint="后端会按 CloudAPI 处理"
        />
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
        <template v-if="mode === 'cloudapi'">
          <FieldInput
            id="crawler_cd2_username"
            label="用户名"
            placeholder="CloudDrive2 登录账号"
            required
          />
          <FieldSecret id="crawler_cd2_password" label="密码" placeholder="CloudDrive2 登录密码" />
        </template>
        <FieldSecret
          v-else
          id="crawler_cd2_token"
          label="Token"
          placeholder="预先签发的 API Token"
        />
      </CfgSection>

      <CfgSection title="投递目标">
        <FieldInput
          id="crawler_cd2_save_path"
          label="保存路径"
          placeholder="/115/NSFW"
          required
          :hint="
            savePathPreview
              ? `实际使用 ${savePathPreview}。只影响之后入队的任务，已排队的任务用入队时记下的路径。`
              : 'CD2 虚拟目录里的目标目录，会自动补上开头的 /、去掉末尾的 /。'
          "
        />
        <FieldSwitch
          id="crawler_cd2_auto_mkdir"
          :fallback="true"
          label="自动创建目录"
          desc="提交前逐级查找目录，缺的就创建。"
        />
      </CfgSection>

      <CfgSection
        title="任务进度查询"
        collapsible
        footnote="只在查询任务进度的最后一级兜底里使用：某些 CD2 gRPC 版本要填了才能查到离线任务进度。和提交无关。"
      >
        <FieldInput id="crawler_cd2_cloud_name" label="云盘名称" placeholder="例如 115" />
        <FieldInput
          id="crawler_cd2_cloud_account_id"
          label="云盘账号 ID"
          placeholder="cloud account id"
        />
      </CfgSection>

      <CfgSection
        title="回调鉴权"
        :meta="secretMissing ? '未设置 Secret' : '已设置 Secret'"
        collapsible
        footnote="任务完成主要靠后台轮询发现；CD2 不一定会调用这个接口，回调只是补充。"
      >
        <CfgCopy label="回调地址" code-id="cd2-callback" :value="callbackUrl" />
        <FieldSecret
          id="crawler_cd2_webhook_secret"
          label="回调 Secret"
          placeholder="留空表示不鉴权"
          wide
          hint="保护 POST /cd2/task：调用方把 token 放在 X-CD2-Token 请求头或 ?token= 参数里。"
        />
        <CfgNote v-if="secretMissing" tone="warn">
          没有设置 Secret：任何能访问这个接口的人都能伪造任务状态并触发通知。
        </CfgNote>
      </CfgSection>
    </div>
  </article>
</template>
