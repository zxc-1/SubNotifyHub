<script setup lang="ts">
// features/config/components/native/NativeAccountsCard.vue —— 原生媒体用的网盘账号（设计 6.6「115 网盘」）
// 订阅、STRM、整理选「存到哪个账号」都从这里的账号里选。账号不收凭据：添加、核对时用这个网盘
// 唯一的凭据来源确认是哪个账号（115 是面板上面的 Cookie，夸克、UC、天翼是秒传里配的凭据）。
// 115 面板只列 115；秒传面板列夸克、UC、天翼（设计写秒传「不变」，但这三家的原生账号没有别处能建）。
// 读写见 useCloudAccounts.ts。
import { computed, onMounted } from 'vue'
import { providerLabel } from '@/api/media/directories'
import CloudDirPicker from '@/features/media/components/CloudDirPicker.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import type { CloudAccountView, CloudProvider } from '@/types/media'
import NativeCard from './NativeCard.vue'
import { accountState, credentialHint } from './cloudAccountsView'
import { spaceCjk } from './nativeText'
import { useCloudAccounts } from './useCloudAccounts'

const props = defineProps<{ providers: CloudProvider[] }>()
const cards = useCloudAccounts(props.providers)
const { accounts, loading, loadError, passwords, adding, canAdd } = cards

const names = computed(() => props.providers.map(providerLabel).join('、'))
const only115 = computed(() => props.providers.length === 1 && props.providers[0] === 'pan115')
const source = computed(() =>
  only115.value ? credentialHint('pan115') : `秒传里配的${names.value}凭据`,
)
const title = computed(() => spaceCjk(`原生媒体用的${names.value}账号`))
const desc = computed(() =>
  spaceCjk(
    `订阅、STRM、整理把文件存进这些账号。账号不另存凭据：添加和核对时用${source.value}确认是哪个账号，换了凭据以后点「核对」确认还是同一个账号。`,
  ),
)
const empty = computed(() =>
  spaceCjk(`还没有${names.value}账号。先配好${source.value}，再在下面起个名字添加。`),
)
const dirOf = (a: CloudAccountView) => ({ binding_id: a.binding_id, root_id: a.default_root_id })
const canDefault = (a: CloudAccountView) => a.enabled && a.state === 'verified' && !a.is_default
const recycleReady = (a: CloudAccountView) => a.enabled && a.state === 'verified'

onMounted(() => void cards.load())
</script>

<template>
  <NativeCard
    :title="title"
    :desc="desc"
    :loading="loading && accounts.length === 0 && !loadError"
    :error="accounts.length === 0 ? loadError : null"
    @retry="cards.load()"
  >
    <p v-if="accounts.length === 0" class="na-empty">{{ empty }}</p>
    <ul v-else class="na-list">
      <li v-for="a in accounts" :key="a.binding_id" class="na-row" :data-account="a.binding_id">
        <div class="na-head">
          <span class="na-name">{{ cards.label(a) }}</span>
          <span v-if="a.is_default" class="cfg-badge" data-tone="accent">默认账号</span>
          <span class="cfg-badge" :data-tone="accountState(a).tone">{{
            accountState(a).label
          }}</span>
          <span v-if="cards.rowOf(a.binding_id).busy" class="na-busy" role="status">处理中…</span>
          <div class="na-actions">
            <button
              type="button"
              class="btn btn-sm btn-secondary"
              data-action="verify"
              :disabled="!a.enabled || !!cards.rowOf(a.binding_id).busy"
              title="用现在的凭据确认还是不是这个账号"
              @click="cards.verify(a)"
            >
              核对
            </button>
            <button
              v-if="canDefault(a)"
              type="button"
              class="btn btn-sm btn-secondary"
              data-action="default"
              :disabled="!!cards.rowOf(a.binding_id).busy"
              @click="cards.makeDefault(a)"
            >
              设为默认
            </button>
            <button
              type="button"
              class="btn btn-sm btn-ghost"
              data-action="rename"
              :disabled="!!cards.rowOf(a.binding_id).busy"
              @click="cards.rename(a)"
            >
              改名
            </button>
            <button
              type="button"
              class="btn btn-sm btn-ghost"
              data-action="toggle"
              :disabled="!!cards.rowOf(a.binding_id).busy"
              @click="cards.toggle(a)"
            >
              {{ a.enabled ? '停用' : '启用' }}
            </button>
            <button
              type="button"
              class="btn btn-sm btn-danger-ghost"
              data-action="delete"
              :disabled="!!cards.rowOf(a.binding_id).busy"
              @click="cards.remove(a)"
            >
              删除
            </button>
          </div>
        </div>

        <div class="na-field">
          <span class="na-key">默认目录</span>
          <CloudDirPicker
            v-if="a.enabled"
            :accounts="[a]"
            :model-value="dirOf(a)"
            hide-account
            :disabled="!!cards.rowOf(a.binding_id).busy"
            @update:model-value="cards.pickDir(a, $event)"
          />
          <span v-else class="na-note">停用的账号不能改默认目录。</span>
        </div>

        <div v-if="a.provider_id === 'pan115'" class="na-field" data-role="recycle">
          <span class="na-key">回收站密码</span>
          <span class="na-value">{{
            passwords[a.binding_id]?.configured ? '已设置' : '没设'
          }}</span>
          <button
            type="button"
            class="btn btn-sm btn-ghost"
            data-action="recycle-set"
            :disabled="!recycleReady(a) || !!cards.rowOf(a.binding_id).busy"
            :title="recycleReady(a) ? '' : '账号要开着并且核对过才能设'"
            @click="cards.setRecycle(a)"
          >
            {{ passwords[a.binding_id]?.configured ? '改密码' : '设置' }}
          </button>
          <button
            v-if="passwords[a.binding_id]?.configured"
            type="button"
            class="btn btn-sm btn-ghost"
            data-action="recycle-clear"
            :disabled="!recycleReady(a) || !!cards.rowOf(a.binding_id).busy"
            @click="cards.clearRecycle(a)"
          >
            清掉
          </button>
          <small class="na-note">115 设置了回收站密码时，清空回收站要用它。</small>
        </div>

        <p v-if="cards.rowOf(a.binding_id).error" class="na-error" role="alert">
          {{ cards.rowOf(a.binding_id).error }}
        </p>
        <UnknownOutcome
          v-if="cards.rowOf(a.binding_id).pending"
          :description="cards.rowOf(a.binding_id).pending!.intent.description"
          can-resend
          :busy="!!cards.rowOf(a.binding_id).busy"
          @resend="cards.resend(a)"
          @dismiss="cards.dismiss(a)"
        />
      </li>
    </ul>

    <form class="na-add" @submit.prevent="cards.add()">
      <select
        v-if="providers.length > 1"
        v-model="adding.provider"
        class="form-input na-provider"
        data-role="add-provider"
        aria-label="网盘"
      >
        <option v-for="p in providers" :key="p" :value="p">{{ providerLabel(p) }}</option>
      </select>
      <input
        v-model="adding.name"
        class="form-input"
        data-role="add-name"
        maxlength="200"
        placeholder="账号名，例如「主账号」"
        aria-label="新账号的名字"
        autocomplete="off"
      />
      <button
        type="button"
        class="btn btn-sm btn-primary"
        data-action="add"
        :disabled="!canAdd"
        @click="cards.add()"
      >
        {{ adding.busy ? '添加中…' : '添加账号' }}
      </button>
    </form>
    <p v-if="adding.error" class="na-error" data-role="add-error" role="alert">
      {{ adding.error }}
    </p>
    <UnknownOutcome
      v-if="adding.pending"
      :description="adding.pending.description"
      can-resend
      :busy="adding.busy"
      @resend="cards.resendAdd()"
      @dismiss="cards.dismissAdd()"
    />
  </NativeCard>
</template>

<style scoped>
.na-empty {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--muted);
}
.na-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.na-row {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--surface-1);
  min-width: 0;
}
.na-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}
.na-name {
  font-weight: 600;
  color: var(--text-strong);
  overflow-wrap: anywhere;
}
.na-busy {
  font-size: var(--fs-xs);
  color: var(--muted);
}
.na-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-left: auto;
}
.na-field {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  min-width: 0;
  font-size: var(--fs-sm);
}
.na-key {
  flex: 0 0 72px;
  color: var(--muted);
}
.na-value {
  color: var(--text);
}
.na-note {
  flex-basis: 100%;
  color: var(--muted);
  font-size: var(--fs-xs);
}
.na-field > .na-note:not(small) {
  flex-basis: auto;
}
.na-error {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--state-error);
}
.na-add {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.na-add .form-input {
  flex: 1 1 200px;
  min-width: 0;
}
.na-add .na-provider {
  flex: 0 0 auto;
  width: auto;
}
@media (max-width: 600px) {
  .na-actions {
    margin-left: 0;
  }
  .na-key {
    flex-basis: 100%;
  }
}
</style>
