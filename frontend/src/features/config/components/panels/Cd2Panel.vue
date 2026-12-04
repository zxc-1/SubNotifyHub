<script setup lang="ts">
// features/config/components/panels/Cd2Panel.vue —— CloudDrive2（cd2）投递
// 主体是「怎么连」的二选一：两张方式卡（CloudAPI 账号登录 / gRPC 预签发 Token），选中的那张下面展开要填的字段，
// 底部一条测试结果；再下面是「存到哪」，把保存路径画成一串目录。
// CD2 是 NSFW 爬虫的两个离线投递目标之一（另一个是 115）。投递写入任务表，
// 后台循环把磁力链接提交给 CD2 并轮询进度；每一轮都重新读配置，所以字段改动不用重启。
// 两种连接方式底层都是不加密的 gRPC（integrations/cd2_transport.py），区别只在登录方式：
//   cloudapi：用户名 + 密码，第一次用到时调用 GetToken 登录（带超时，CD2 回 success=false 视为失败）；
//   grpc：预先签发的 Token，直接放进请求头。
// 测试接口 /admin/crawler/api/settings/test-cd2：两种方式都真正调一次 GetSubFiles，读已保存的保存路径
// （没设置时读根目录）的第一页；成功返回 {status:"OK", message}，失败抛带原因的错误。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useCrawlerApi } from '@/features/crawler/api'
import { useToast } from '@/composables/useToast'
import FieldInput from '../FieldInput.vue'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import CfgSection from '../CfgSection.vue'
import CfgNote from '../CfgNote.vue'
import CfgCopy from '../CfgCopy.vue'
import CfgHero from '../CfgHero.vue'
import { useConfigStore } from '../../store'
import { useProbe } from '../../probe'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'
import BrandLogo from '@/components/BrandLogo.vue'

const CD2_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/><path d="M9 13l2 2 4-4"/></svg>`

const MODES = [
  {
    value: 'cloudapi',
    title: 'CloudAPI',
    sub: '账号登录',
    icon: ICON.user,
    points: ['填 CloudDrive2 的用户名和密码', '测试时真正登录并读一次目录'],
  },
  {
    value: 'grpc',
    title: 'gRPC',
    sub: '预签发 Token',
    icon: ICON.key,
    points: ['填 Token 和 gRPC 地址', '测试时带 Token 真正读一次目录'],
  },
] as const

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

// 和后端 cd2_client._norm_path 一致：补开头的 /，合并连续的 /，去末尾的 /。
const savePathPreview = computed(() => {
  const raw = text('crawler_cd2_save_path')
  if (!raw) return ''
  let p = raw.replace(/\/+/g, '/')
  if (!p.startsWith('/')) p = `/${p}`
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

const rawMode = computed(() => text('crawler_cd2_mode'))
const unknownMode = computed(() => !!rawMode.value && !['cloudapi', 'grpc'].includes(rawMode.value))

function pickMode(v: string): void {
  if (v !== mode.value || unknownMode.value) store.setField('crawler_cd2_mode', v)
}

const pathParts = computed(() => savePathPreview.value.split('/').filter(Boolean))

// gRPC 方式没有登录这一步，成功文案按方式区分。
const okText = computed(() => (mode.value === 'grpc' ? '连接成功' : '登录成功'))

const result = computed(() => {
  const p = probe.value
  if (p.status === 'ok') {
    return {
      tone: 'ok',
      text: [okText.value, p.latency != null ? `${p.latency}ms` : '', p.when]
        .filter(Boolean)
        .join(' · '),
    }
  }
  if (p.status === 'warn' || p.status === 'err')
    return { tone: p.status, text: p.message || '测试失败' }
  if (p.status === 'loading') return { tone: 'loading', text: '正在测试…' }
  if (missing.value.length) return { tone: 'idle', text: `还缺：${missing.value.join('、')}` }
  return { tone: 'idle', text: '还没测试' }
})

// 测试证明了什么：放在按钮的悬停提示里。
const testNote = computed(() => {
  const head =
    mode.value === 'grpc'
      ? '用表单里的地址和 Token 连接 CD2，读一次目录：成功说明地址可达、Token 有效。'
      : '用表单里的地址和账号登录 CD2，再读一次目录：成功说明地址可达、账号可用。'
  return `${head}读的是已保存的保存路径（没设置时读根目录），改了路径要先保存再测。`
})

const callbackUrl = `${window.location.origin}/cd2/task`
// 「回调会被拒绝」只在真的没设置时提示：已保存的 Secret 在输入框里显示为空，但仍然有效。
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
  const before = { ...store.services.cd2 }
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
    const done = testedMode === 'grpc' ? '连接成功' : '登录成功'
    store.setServiceState('cd2', {
      status: 'ok',
      latency_ms: performance.now() - t0,
      message: done,
      facts: { mode: testedMode },
    })
    toast.success(`CloudDrive2 ${done}`)
  } catch (err) {
    if (store.restoreIfTestCancelled('cd2', before, err)) return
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
      :ok-text="okText"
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
      <section class="svc-section cd2-body">
        <CfgNote v-if="!enabled" tone="warn">
          投递已关闭：拒绝新的 CD2
          投递；已经排队或已提交的任务保持原状态，不会变成失败，重新开启后继续处理。
        </CfgNote>

        <div class="cfg-card cd2-conn">
          <div class="cd2-conn-head">
            <h3 id="cd2-mode-label">怎么连到 CloudDrive2</h3>
            <span>两种方式都是不加密的 gRPC，只建议在本机或可信内网使用</span>
          </div>
          <div class="cd2-modes" role="radiogroup" aria-labelledby="cd2-mode-label">
            <button
              v-for="m in MODES"
              :key="m.value"
              type="button"
              role="radio"
              class="cd2-mode"
              :class="{ active: mode === m.value }"
              :aria-checked="mode === m.value"
              @click="pickMode(m.value)"
            >
              <span class="cd2-mode-icon" aria-hidden="true" v-html="m.icon" />
              <span class="cd2-mode-text">
                <b>{{ m.title }}</b>
                <small>{{ m.sub }}</small>
              </span>
              <span class="cd2-mode-radio" aria-hidden="true" />
              <ul class="cd2-mode-points">
                <li v-for="pt in m.points" :key="pt">{{ pt }}</li>
              </ul>
            </button>
          </div>
          <CfgNote v-if="unknownMode" tone="warn">
            当前配置值 <code>{{ rawMode }}</code> 无法识别，后端会按 CloudAPI 处理。
          </CfgNote>
          <div class="cd2-fields">
            <FieldInput
              id="crawler_cd2_base_url"
              label="服务地址"
              wide
              type="url"
              placeholder="http://127.0.0.1:19798"
              :required="mode === 'cloudapi'"
              :hint="
                mode === 'grpc'
                  ? 'gRPC 地址留空时，用这里的 host:port。'
                  : '写成 https:// 也不会加密。'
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
              <FieldSecret
                id="crawler_cd2_password"
                label="密码"
                placeholder="CloudDrive2 登录密码"
              />
            </template>
            <FieldSecret
              v-else
              id="crawler_cd2_token"
              label="Token"
              placeholder="预先签发的 API Token"
            />
          </div>
          <div class="cd2-result" :data-tone="result.tone">
            <i />
            <span>{{ result.text }}</span>
            <button
              type="button"
              class="cfg-hero-btn"
              :title="testNote"
              :disabled="testing"
              @click="onTest"
            >
              {{ testing ? '检测中…' : mode === 'grpc' ? '测试连接' : '测试登录' }}
            </button>
          </div>
          <p class="cd2-foot">切换方式时，另一种方式的字段会隐藏，但已填的值保留。</p>
        </div>

        <div class="cfg-card cd2-dest">
          <div class="cd2-conn-head">
            <h3>存到哪</h3>
            <span>爬虫的磁力链接会离线下载到 CD2 虚拟目录里的这个位置</span>
          </div>
          <div class="cd2-trail">
            <div class="cd2-crumbs" :data-empty="!pathParts.length" aria-hidden="true">
              <BrandLogo class="cd2-crumb-root" name="clouddrive2" :size="32" />
              <template v-for="(seg, i) in pathParts" :key="i">
                <span class="cd2-crumb-sep" v-html="ICON.chevron" />
                <span class="cd2-crumb" :class="{ last: i === pathParts.length - 1 }">
                  <span v-html="ICON.folder" />{{ seg }}
                </span>
              </template>
              <template v-if="!pathParts.length">
                <span class="cd2-crumb-sep" v-html="ICON.chevron" />
                <span class="cd2-crumb ghost"><span v-html="ICON.folder" />填下面的保存路径</span>
              </template>
            </div>
            <FieldSwitch
              id="crawler_cd2_auto_mkdir"
              class="cd2-mkdir"
              :fallback="true"
              plain
              label="自动创建目录"
              desc="提交前逐级查找，缺的就创建。"
            />
          </div>
          <FieldInput
            id="crawler_cd2_save_path"
            label="保存路径"
            placeholder="/115/NSFW"
            required
            :hint="
              savePathPreview
                ? '只影响之后入队的任务；已排队的任务用入队时记下的路径。'
                : '会自动补上开头的 /、合并连续的 /、去掉末尾的 /。'
            "
          />
        </div>
      </section>

      <CfgSection
        title="任务进度查询"
        :icon="ICON.activity"
        collapsible
        footnote="保存目录的离线列表里找不到任务时，用这两项翻整个网盘账号的离线列表。和提交无关。"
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
        :icon="ICON.key"
        :meta="secretMissing ? '未设置 Secret' : '已设置 Secret'"
        collapsible
        footnote="CD2 自己不会调用这个接口，任务完成靠后台轮询；只有自建脚本上报状态才需要它。"
      >
        <CfgCopy label="回调地址" code-id="cd2-callback" :value="callbackUrl" />
        <FieldSecret
          id="crawler_cd2_webhook_secret"
          label="回调 Secret"
          placeholder="未设置时拒绝所有回调"
          hint="保护 POST /cd2/task：调用方把 token 放在 X-CD2-Token 请求头或 ?token= 参数里。"
        />
        <CfgNote v-if="secretMissing">
          没有设置 Secret：这个接口会拒绝所有回调（返回 403），任务状态仍由后台轮询更新。
        </CfgNote>
      </CfgSection>
    </div>
  </article>
</template>

<style scoped>
.cd2-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-top: 20px;
}
.cd2-conn,
.cd2-dest {
  --brand: #4f8cff;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 22px 24px;
}
.cd2-conn-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 4px 16px;
}
.cd2-conn-head h3 {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.cd2-conn-head span {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
/* 两张方式卡：选中的描边点亮，右上角一个单选圆点 */
.cd2-modes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.cd2-mode {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  grid-template-areas: 'icon text radio' 'points points points';
  align-items: center;
  gap: 12px 12px;
  padding: 16px;
  text-align: left;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  cursor: pointer;
  transition: border-color var(--motion-fast) var(--easing);
}
.cd2-mode:hover {
  border-color: var(--border-strong);
}
.cd2-mode.active {
  border-color: color-mix(in srgb, #4f8cff 50%, transparent);
  background:
    radial-gradient(
      300px 120px at 0% 0%,
      color-mix(in srgb, #4f8cff 13%, transparent),
      transparent 75%
    ),
    var(--surface-1);
}
.cd2-mode:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.cd2-mode-icon {
  grid-area: icon;
  display: inline-grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  color: var(--muted);
  background: color-mix(in srgb, var(--text) 7%, transparent);
}
.cd2-mode.active .cd2-mode-icon {
  color: #7aa7ff;
  background: color-mix(in srgb, #4f8cff 16%, transparent);
}
.cd2-mode-icon :deep(svg) {
  width: 18px;
  height: 18px;
}
.cd2-mode-text {
  grid-area: text;
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}
.cd2-mode-text b {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.cd2-mode-text small {
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.cd2-mode-radio {
  grid-area: radio;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  box-shadow: inset 0 0 0 2px var(--border-strong);
}
.cd2-mode.active .cd2-mode-radio {
  box-shadow:
    inset 0 0 0 2px #4f8cff,
    inset 0 0 0 5px var(--surface-1),
    inset 0 0 0 9px #4f8cff;
}
.cd2-mode-points {
  grid-area: points;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-left: 52px;
  list-style: none;
  font-size: var(--fs-sm);
  color: var(--text-faint);
}
.cd2-mode.active .cd2-mode-points {
  color: var(--muted);
}
.cd2-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 20px;
  align-items: start;
}
/* 服务地址独占一行，账号密码（或 gRPC 地址和 Token）两两成对 */
.cd2-fields > :deep(.cfg-span) {
  grid-column: 1 / -1;
}
/* 测试结果条 */
.cd2-result {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 10px 10px 14px;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  font-size: var(--fs-sm);
  color: var(--muted);
}
.cd2-result i {
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--state-idle);
}
.cd2-result span {
  flex: 1 1 auto;
  min-width: 0;
  overflow-wrap: anywhere;
}
.cd2-result[data-tone='ok'] {
  color: var(--text);
}
.cd2-result[data-tone='ok'] i {
  background: var(--state-success);
  box-shadow: 0 0 8px color-mix(in srgb, var(--state-success) 70%, transparent);
}
.cd2-result[data-tone='warn'] {
  color: var(--state-warning);
  border-color: color-mix(in srgb, var(--state-warning) 35%, var(--border));
}
.cd2-result[data-tone='warn'] i {
  background: var(--state-warning);
}
.cd2-result[data-tone='err'] {
  color: var(--state-error);
  border-color: color-mix(in srgb, var(--state-error) 35%, var(--border));
}
.cd2-result[data-tone='err'] i {
  background: var(--state-error);
}
.cd2-foot {
  margin-top: -6px;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
/* 保存路径：左边一串目录，右边「缺了就建」的开关 */
.cd2-trail {
  display: flex;
  align-items: center;
  border-radius: 13px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.12);
}
.cd2-crumbs {
  flex: 1 1 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
  padding: 14px 16px;
}
.cd2-trail :deep(.cfg-switch.cd2-mkdir) {
  flex: 0 0 272px;
  align-self: stretch;
  padding: 12px 16px;
  border-left: 1px solid var(--border);
}
.cd2-crumb {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border-radius: 9px;
  font-size: var(--fs-base);
  font-weight: 500;
  color: var(--text);
  background: color-mix(in srgb, var(--text) 6%, transparent);
}
.cd2-crumb :deep(svg) {
  width: 14px;
  height: 14px;
  color: var(--text-faint);
}
/* 目录串的根：CloudDrive2 官方图标，表示这是 CD2 的虚拟目录 */
.cd2-crumb-root {
  border-radius: 9px;
}
.cd2-crumb.last {
  color: var(--text-strong);
  background: color-mix(in srgb, #4f8cff 16%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, #4f8cff 40%, transparent);
}
.cd2-crumb.last :deep(svg) {
  color: #7aa7ff;
}
.cd2-crumb-sep {
  display: inline-flex;
  color: var(--text-faint);
}
.cd2-crumb-sep :deep(svg) {
  width: 12px;
  height: 12px;
}
.cd2-crumb.ghost {
  font-size: var(--fs-sm);
  font-weight: 400;
  color: var(--text-faint);
  background: transparent;
  border: 1px dashed var(--border-strong);
}
@media (max-width: 720px) {
  .cd2-modes,
  .cd2-fields {
    grid-template-columns: minmax(0, 1fr);
  }
  .cd2-trail {
    flex-direction: column;
    align-items: stretch;
  }
  .cd2-trail :deep(.cfg-switch.cd2-mkdir) {
    flex: 0 0 auto;
    border-left: 0;
    border-top: 1px solid var(--border);
  }
  .cd2-conn,
  .cd2-dest {
    padding: 18px;
  }
  .cd2-mode-points {
    padding-left: 0;
  }
}
</style>
