<script setup lang="ts">
// features/config/components/native/NativeRe0OAuthCard.vue —— HDHive 面板：官方接口授权（设计 6.6「HDHive」）
// 只有「官方接口」搜索方式（或「自动」时填了应用的任何一项）用得到。三块各存各的：
//   授权应用：应用 ID、回调地址存在全局配置的 search.re0（useConfigSection，和别的原生卡片共用版本号）；
//   应用密钥：凭据接口，配置里只留引用，界面上看不到原文；
//   授权账号：发起 → 用户在 HDHive 同意 → 贴回跳转地址 → 已授权，可以断开（useRe0OAuth.ts）。
// 配置的版本号变了（这里或同一页别的卡片存过）就重读授权状态：应用信息变了，已授权的账号会要求重新授权。
import { computed, onMounted, watch } from 'vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { formatDateTime } from '@/utils/format'
import CfgField from '../CfgField.vue'
import CfgNote from '../CfgNote.vue'
import NativeCard from './NativeCard.vue'
import { useNativeConfig } from './nativeConfig'
import {
  ACCOUNT_BADGE,
  accountLine,
  canAuthorize,
  canDisconnect,
  oauthNote,
  re0AppSection,
} from './re0OAuthView'
import { useConfigSection } from './useConfigSection'
import { useRe0Account, useRe0Secret } from './useRe0OAuth'

const store = useNativeConfig()
const app = useConfigSection(re0AppSection)
const { draft, saving, errors, changed, message: appMessage, pending: appPending } = app
const secret = useRe0Secret()
const {
  secret: secretValue,
  busy: secretBusy,
  message: secretMessage,
  pending: secretPending,
  configured,
} = secret
const acct = useRe0Account()
const {
  account,
  loading: accountLoading,
  loadError,
  busy: accountBusy,
  message: accountMessage,
  challenge,
  callback,
  callbackError,
  pending: accountPending,
} = acct

const badge = computed(() => (account.value ? ACCOUNT_BADGE[account.value.state] : null))
const line = computed(() => (account.value ? accountLine(account.value, !!challenge.value) : ''))
// 按存着的搜索方式说：同一页的搜索卡片存了新的方式，这里跟着换
const note = computed(() => oauthNote(account.value, store.values?.search?.re0))
const showAuthorize = computed(
  () => !!account.value && canAuthorize(account.value) && !challenge.value,
)
// 「授权账号」这一块只在有事可做时出现；没配应用、接口没核实时，为什么授权不了上面的状态行已经写了
const showAccount = computed(
  () =>
    showAuthorize.value ||
    (!!account.value && canDisconnect(account.value)) ||
    !!challenge.value ||
    !!accountPending.value ||
    !!accountMessage.value,
)
const authorizeLabel = computed(() =>
  account.value?.state === 'disconnected' ? '去授权' : '重新授权',
)
const appHint = computed(() => changed.value && account.value?.state === 'ready')
const cardError = computed(() => {
  if (!draft.value && store.error) return store.error
  return account.value ? null : loadError.value
})

function reload(): void {
  void store.load()
  void acct.load()
}

watch(
  () => store.revision,
  (next, prev) => {
    if (prev > 0 && next !== prev) void acct.load()
  },
)
onMounted(() => void acct.load())
</script>

<template>
  <NativeCard
    title="HDHive 官方接口授权"
    desc="只有「官方接口」搜索方式用得到：在 HDHive 开放平台建一个应用，填下面的应用 ID、回调地址和应用密钥，再授权你的 HDHive 账号。"
    :badge="badge?.label ?? ''"
    :badge-tone="badge?.tone ?? 'idle'"
    :loading="(store.loading && !draft) || (accountLoading && !account)"
    :error="cardError"
    @retry="reload"
  >
    <p class="native-status" data-role="re0-account" :data-tone="badge?.tone ?? 'idle'">
      {{ line }}
    </p>
    <CfgNote v-if="note" tone="warn" :data-role="note.role">{{ note.text }}</CfgNote>

    <div class="ro-block" data-role="app">
      <h4 class="ro-sub">授权应用</h4>
      <UnknownOutcome
        v-if="appPending"
        :description="appPending.description"
        can-resend
        :busy="saving"
        @resend="app.resend()"
        @dismiss="app.dismiss()"
      />
      <p v-if="appMessage" class="native-msg" role="alert">{{ appMessage }}</p>
      <div v-if="draft" class="native-grid">
        <CfgField
          label="应用 ID（client_id）"
          label-for="native-re0-client"
          desc="HDHive 开放平台里这个应用的 ID。"
        >
          <input
            id="native-re0-client"
            v-model="draft.client"
            class="form-input"
            autocomplete="off"
            spellcheck="false"
          />
        </CfgField>
        <CfgField
          label="回调地址"
          label-for="native-re0-redirect"
          desc="和开放平台里登记的回调地址完全一样。同意授权以后浏览器会跳到这里，页面打不开也没关系。"
        >
          <input
            id="native-re0-redirect"
            v-model="draft.redirect"
            class="form-input"
            :class="{ 'input-error': !!errors.redirect }"
            placeholder="https://"
            autocomplete="off"
            spellcheck="false"
            :aria-invalid="errors.redirect ? 'true' : undefined"
          />
          <template #below>
            <span v-if="errors.redirect" class="form-error">{{ errors.redirect }}</span>
          </template>
        </CfgField>
      </div>
      <p v-if="appHint" class="ro-hint" data-role="app-hint">
        改了应用信息，存了以后已授权的账号要重新授权
      </p>
      <div class="ro-actions">
        <span class="native-rev">配置版本 {{ store.revision }}</span>
        <button
          type="button"
          class="btn btn-sm btn-ghost"
          :disabled="!changed || saving"
          @click="app.discard()"
        >
          放弃改动
        </button>
        <button
          type="button"
          class="btn btn-sm btn-primary"
          data-action="save-app"
          :disabled="!changed || saving"
          @click="app.save()"
        >
          {{ saving ? '保存中…' : '保存应用' }}
        </button>
      </div>
    </div>

    <div class="ro-block" data-role="secret">
      <CfgField label="应用密钥" label-for="native-re0-secret">
        <div class="ro-inline">
          <input
            id="native-re0-secret"
            v-model="secretValue"
            type="password"
            class="form-input"
            autocomplete="new-password"
            spellcheck="false"
            :placeholder="configured ? '填新的密钥会换掉现在的' : ''"
          />
          <button
            type="button"
            class="btn btn-sm btn-secondary"
            data-action="save-secret"
            :disabled="!secretValue.trim() || !!secretBusy"
            @click="secret.save()"
          >
            {{ secretBusy === 'save' ? '保存中…' : '保存密钥' }}
          </button>
          <button
            v-if="configured"
            type="button"
            class="btn btn-sm btn-ghost"
            data-action="revoke-secret"
            :disabled="!!secretBusy"
            @click="secret.revoke()"
          >
            撤销密钥
          </button>
        </div>
        <template #below>
          <span class="ro-note" data-role="secret-status">
            {{
              configured
                ? '已保存（界面上看不到原文）；撤销以后要重新授权。'
                : '还没保存。保存后只存在本机的加密保管箱里，界面上看不到原文。'
            }}
          </span>
        </template>
      </CfgField>
      <UnknownOutcome
        v-if="secretPending"
        :description="secretPending.intent.description"
        can-resend
        :busy="!!secretBusy"
        @resend="secret.resend()"
        @dismiss="secret.dismiss()"
      />
      <p v-if="secretMessage" class="native-msg" role="alert">{{ secretMessage }}</p>
    </div>

    <div v-if="showAccount" class="ro-block" data-role="account">
      <h4 class="ro-sub">授权账号</h4>
      <div v-if="showAuthorize || (account && canDisconnect(account))" class="ro-actions">
        <button
          v-if="account && canDisconnect(account)"
          type="button"
          class="btn btn-sm btn-ghost"
          data-action="disconnect"
          :disabled="!!accountBusy"
          @click="acct.disconnect()"
        >
          断开
        </button>
        <button
          v-if="showAuthorize"
          type="button"
          class="btn btn-sm btn-primary"
          data-action="authorize"
          :disabled="!!accountBusy"
          @click="acct.authorize()"
        >
          {{ accountBusy === 'authorize' ? '正在发起…' : authorizeLabel }}
        </button>
      </div>
      <div v-if="challenge" class="ro-challenge" data-role="challenge">
        <ol class="ro-steps">
          <li>
            <a :href="challenge.authorization_url" target="_blank" rel="noopener noreferrer"
              >打开 HDHive 授权页</a
            >，登录并同意授权。
          </li>
          <li>
            同意以后浏览器会跳到回调地址（页面打不开也没关系），把地址栏里的完整地址复制下来贴到下面；只有授权码也行。
          </li>
        </ol>
        <p class="ro-note">这次授权 {{ formatDateTime(challenge.expires_at) }} 前有效。</p>
        <CfgField label="跳转以后的地址" label-for="native-re0-callback">
          <input
            id="native-re0-callback"
            v-model="callback"
            class="form-input"
            :class="{ 'input-error': !!callbackError }"
            placeholder="https://…?code=…&state=…"
            autocomplete="off"
            spellcheck="false"
            :aria-invalid="callbackError ? 'true' : undefined"
          />
          <template #below>
            <span v-if="callbackError" class="form-error" data-role="callback-error">
              {{ callbackError }}
            </span>
          </template>
        </CfgField>
        <div class="ro-actions">
          <button
            type="button"
            class="btn btn-sm btn-ghost"
            data-action="cancel-authorize"
            :disabled="!!accountBusy"
            @click="acct.cancel()"
          >
            取消
          </button>
          <button
            type="button"
            class="btn btn-sm btn-primary"
            data-action="confirm"
            :disabled="!!accountBusy"
            @click="acct.finish()"
          >
            {{ accountBusy === 'confirm' ? '正在完成…' : '完成授权' }}
          </button>
        </div>
      </div>
      <UnknownOutcome
        v-if="accountPending"
        :description="accountPending.intent.description"
        can-resend
        :busy="!!accountBusy"
        @resend="acct.resend()"
        @dismiss="acct.dismiss()"
      />
      <p v-if="accountMessage" class="native-msg" role="alert">{{ accountMessage }}</p>
    </div>
  </NativeCard>
</template>

<style scoped>
.ro-block {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  min-width: 0;
}
.ro-sub {
  margin: 0;
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--text-strong);
}
.ro-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 10px;
}
.ro-inline {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.ro-inline .form-input {
  flex: 1 1 220px;
  min-width: 0;
}
.ro-note {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--muted);
}
.ro-hint {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--state-warning);
}
.ro-challenge {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--accent) 35%, var(--border));
  background: color-mix(in srgb, var(--accent) 6%, transparent);
}
.ro-steps {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text);
}
.ro-steps a {
  color: var(--accent);
  font-weight: 600;
}
@media (max-width: 600px) {
  .ro-actions {
    justify-content: stretch;
  }
  .ro-actions .btn {
    flex: 1 1 auto;
  }
}
</style>
