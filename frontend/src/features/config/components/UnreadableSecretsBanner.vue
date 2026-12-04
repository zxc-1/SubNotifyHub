<script setup lang="ts">
// features/config/components/UnreadableSecretsBanner.vue —— .env 里有解不开的密文时的提示
// 后端 GET /admin/api/config/get 返回 unreadable_secrets（只有键名和原因）。这些值在页面上显示为空，
// 看着像没配置过；这里说清楚是解不开、会按没配置处理，以及两条恢复路径。
// 密钥丢了时后端不肯只改其中一项（还有别的密文要靠旧密钥）：要么一起重新填写，要么先用工具删掉。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import Icon from '@/components/Icon.vue'
import { copyText } from '../copy'
import { fieldIdFor, serviceForFieldId } from '../fieldRegistry'
import { revealField } from '../reveal'
import { SERVICE_NAMES } from '../saveErrors'
import { useConfigStore } from '../store'

// 和后端 core/env_secrets.SEALED_ENV_KEYS 对应；没列到的显示环境变量名
const LABELS: Record<string, string> = {
  HDHIVE_ACCOUNTS: 'HDHive 账号',
  HDHIVE_PASSWORD: 'HDHive 旧版密码',
  MEDIAHELP_LOGIN_PASSWORD: 'MediaHelp 密码',
  MEDIAHELP_TOKEN: 'MediaHelp 登录 Token',
  CRAWLER_DELIVER_CD2_PASSWORD: 'CloudDrive2 密码',
  CRAWLER_DELIVER_CD2_TOKEN: 'CloudDrive2 Token',
  CRAWLER_DELIVER_CD2_WEBHOOK_SECRET: 'CloudDrive2 回调 Secret',
  EMBY_API_KEY: 'Emby API Key',
  TMDB_API_KEY: 'TMDB API Key',
  WEBHOOK_SECRET: 'Webhook Secret',
  METRICS_TOKEN: '监控指标 Token',
  TG_BOT_TOKEN: 'Telegram Bot Token',
  TG_BOT_WEBHOOK_SECRET: 'Telegram 回调路径密钥',
  CLOUD115_COOKIE: '115 网盘 Cookie',
  CLOUD115_OPEN_ACCESS_TOKEN: '115 开放平台授权',
  CLOUD115_OPEN_REFRESH_TOKEN: '115 开放平台刷新授权',
  FORWARD_BRIDGE_TOKEN: 'Forward Token',
}

const DROP_COMMAND =
  'docker exec -u appuser subnotifyhub python -m tools.env_secrets drop-unreadable --apply'

const store = useConfigStore()
const toast = useToast()
const { unreadableSecrets } = storeToRefs(store)

const items = computed(() =>
  unreadableSecrets.value.map((s) => {
    const fieldId = s.group && s.field ? fieldIdFor(s.group, s.field) : null
    const service = fieldId ? serviceForFieldId(fieldId) : null
    return {
      key: s.env_key,
      label: LABELS[s.env_key] ?? s.env_key,
      reason: s.reason,
      fieldId,
      service: service ? SERVICE_NAMES[service] : '',
    }
  }),
)
// 不在配置页上的（自动刷新的 Token 等）：只能用工具删掉
const offPage = computed(() => items.value.filter((i) => !i.fieldId))
// 原因都一样（通常是密钥文件丢了）时在标题下说一次，不逐项重复
const sharedReason = computed(() => {
  const reasons = new Set(items.value.map((i) => i.reason))
  return reasons.size === 1 ? [...reasons][0] : ''
})

async function reveal(fieldId: string): Promise<void> {
  await revealField(store, fieldId)
}

async function copyCommand(): Promise<void> {
  if (await copyText(DROP_COMMAND)) toast.info('已复制到剪贴板')
  else toast.error('复制失败：浏览器拒绝访问剪贴板，请手动选中复制')
}
</script>

<template>
  <section v-if="items.length" class="unreadable" data-role="unreadable-secrets" role="alert">
    <header class="unreadable-head">
      <span class="unreadable-icon" aria-hidden="true"><Icon name="alert" /></span>
      <div class="unreadable-title">
        <b>{{ items.length }} 项保存的密钥解不开</b>
        <span v-if="sharedReason" class="unreadable-reason">{{ sharedReason }}</span>
      </div>
    </header>
    <p class="unreadable-lead">
      这些值在页面上显示为空，现在按没配置处理：用到它们的登录、通知或接口会失败。
    </p>

    <ul class="unreadable-list">
      <li v-for="item in items" :key="item.key">
        <span class="unreadable-name">
          <template v-if="item.service">{{ item.service }} · </template>{{ item.label }}
          <code v-if="!item.fieldId">{{ item.key }}</code>
        </span>
        <span v-if="!sharedReason" class="unreadable-item-reason">{{ item.reason }}</span>
        <button
          v-if="item.fieldId"
          class="unreadable-go"
          type="button"
          data-action="reveal-unreadable"
          @click="reveal(item.fieldId)"
        >
          去填写
        </button>
      </li>
    </ul>

    <ol class="unreadable-steps">
      <li>有备份：从备份恢复密钥文件（默认是 .env 旁边的 .env.key），再重启服务。</li>
      <li v-if="!offPage.length && items.length === 1">
        没有备份：重新填写这一项再保存，会换一把新密钥；或者先运行下面的命令删掉它，再重新填写。
      </li>
      <li v-else-if="!offPage.length">
        没有备份：把上面这几项一起重新填写，一次保存（只改其中一项会被拒绝，因为别的值还要靠旧密钥）；或者先运行下面的命令删掉它们，再逐项填写。
      </li>
      <li v-else>
        没有备份：先运行下面的命令删掉解不开的值，再在配置页重新填写。没在配置页上的 Token（{{
          offPage.map((i) => i.key).join('、')
        }}）会在下次登录或扫码时重新获取。
      </li>
    </ol>
    <div class="unreadable-command">
      <code>{{ DROP_COMMAND }}</code>
      <button class="unreadable-copy" type="button" aria-label="复制命令" @click="copyCommand">
        <Icon name="copy" />
      </button>
    </div>
  </section>
</template>

<style scoped>
.unreadable {
  margin-bottom: 16px;
  padding: 14px 16px;
  border: 1px solid color-mix(in srgb, var(--state-error) 38%, var(--border));
  border-radius: 14px;
  background:
    linear-gradient(
      135deg,
      color-mix(in srgb, var(--state-error) 11%, transparent),
      transparent 60%
    ),
    var(--glass-bg-strong, var(--bg));
  box-shadow: var(--shadow-md);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--muted);
}
.unreadable-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.unreadable-icon {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: color-mix(in srgb, var(--state-error) 16%, transparent);
  color: var(--state-error);
}
.unreadable-title {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.unreadable-title b {
  color: var(--text-strong);
  font-size: var(--fs-base);
}
.unreadable-reason,
.unreadable-item-reason {
  color: color-mix(in srgb, var(--state-error) 65%, var(--text-strong));
  overflow-wrap: anywhere;
}
.unreadable-lead {
  margin: 8px 0 10px 40px;
}
.unreadable-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0 0 12px 40px;
  padding: 0;
  list-style: none;
}
.unreadable-list li {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 6px 4px 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--bg);
  color: var(--text);
}
.unreadable-name code,
.unreadable-command code {
  font-family: 'SFMono-Regular', 'Menlo', monospace;
  font-size: 0.92em;
}
.unreadable-name code {
  margin-left: 6px;
  color: var(--muted);
}
.unreadable-go {
  padding: 1px 10px;
  border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--border));
  border-radius: 999px;
  background: transparent;
  color: var(--accent-text, var(--accent));
  font: inherit;
  font-size: var(--fs-xs);
  font-weight: 600;
  cursor: pointer;
}
.unreadable-go:hover {
  background: color-mix(in srgb, var(--accent) 12%, transparent);
}
.unreadable-steps {
  margin: 0 0 8px 40px;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.unreadable-command {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: 40px;
  padding: 6px 6px 6px 12px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--text-strong) 6%, transparent);
}
.unreadable-command code {
  flex: 1;
  min-width: 0;
  overflow-x: auto;
  white-space: nowrap;
  color: var(--text-strong);
}
.unreadable-copy {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}
.unreadable-copy:hover {
  background: color-mix(in srgb, var(--text-strong) 8%, transparent);
  color: var(--text-strong);
}
.unreadable-go:focus-visible,
.unreadable-copy:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
@media (max-width: 720px) {
  .unreadable-lead,
  .unreadable-list,
  .unreadable-steps,
  .unreadable-command {
    margin-left: 0;
  }
}
</style>
