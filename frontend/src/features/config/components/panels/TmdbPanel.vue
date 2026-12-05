<script setup lang="ts">
// features/config/components/panels/TmdbPanel.vue —— TMDB
// 主体两块：左边一张凭证卡（只有一个 v3 API Key），右边列出用到它的地方；下面把匹配流程画成 5 步。
// 所有调用都用 v3 的 api_key 查询参数（integrations/tmdb_gateway.py）；「测试 Key」调用 /test/tmdb，
// 后端直接请求 TMDB /3/authentication（不走缓存），结果绑定 store.services.tmdb。
// 匹配流程按 integrations/tmdb_match/tmdb_match_guess.py 的顺序：标题搜索（可提前停止）→ 别名补全
// → 外部 ID 兜底召回 → 打分选出最佳；四个开关和参数分别挂在对应的步骤上。

import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import FieldSecret from '../FieldSecret.vue'
import FieldSwitch from '../FieldSwitch.vue'
import FieldChoice from '../FieldChoice.vue'
import FieldTune from '../FieldTune.vue'
import CfgNote from '../CfgNote.vue'
import CfgHero from '../CfgHero.vue'
import { useConfigStore } from '../../store'
import { ICON } from '../../icons'
import { isPhantom } from '../../utils'
// TMDB 官方标志（themoviedb.org/about/logos-attribution 的 blue_short），按要求原样使用、不改颜色
import tmdbLogo from '@/assets/brands/tmdb.svg'

const store = useConfigStore()
const { current, original, services } = storeToRefs(store)
const toast = useToast()

const TMDB_ICON = `<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18"/><path d="M9 9v12"/></svg>`

const PROVIDER_OPTIONS = [
  {
    value: 'imdb_suggest,douban_suggest',
    label: 'IMDb → 豆瓣',
    desc: '先查 IMDb，查不到再查豆瓣（默认）。',
  },
  {
    value: 'douban_suggest,imdb_suggest',
    label: '豆瓣 → IMDb',
    desc: '先查豆瓣，查不到再查 IMDb。',
  },
  { value: 'imdb_suggest', label: '只用 IMDb', desc: '只查 IMDb。' },
  { value: 'douban_suggest', label: '只用豆瓣', desc: '只查豆瓣。' },
]

const TIMEOUT_PRESETS = [
  { value: 3, label: '3 秒' },
  { value: 6, label: '6 秒' },
  { value: 10, label: '10 秒' },
]

// 用到这个 Key 的地方，以及缺 Key 时的表现（逐项核对过调用方）
const USES = [
  {
    key: 'emby',
    icon: ICON.send,
    name: 'Emby 入库通知',
    missing: '照常发出，但没有 TMDB 元数据和横图',
  },
  {
    key: 'share',
    icon: ICON.share,
    name: 'TG 识别 115 分享',
    missing: '无法自动匹配，要手动 /bind',
  },
  { key: 'search', icon: ICON.search, name: 'TG /search', missing: '直接提示未配置 Key，不搜索' },
  { key: 'hot', icon: ICON.film, name: '豆瓣热榜订阅', missing: '订阅需要 tmdb_id，匹配失败' },
  {
    key: 'art',
    icon: ICON.image,
    name: '海报和标题',
    missing: 'Rapid、首页发现、去重分组显示为空',
  },
]

function truthy(v: unknown, fallback: boolean): boolean {
  if (v == null || v === '') return fallback
  return v === true || v === 'true' || v === 1 || v === '1'
}

const keyText = computed(() => String(current.value.settings_tmdb_api_key ?? '').trim())
const keyFilled = computed(() => keyText.value.length > 0)
// 只检查本次新输入的值：已保存的值前端拿到的是脱敏串。
const looksLikeV4Token = computed(() => {
  const saved = String(original.value.settings_tmdb_api_key ?? '')
  return keyText.value !== saved && !isPhantom(keyText.value) && keyText.value.startsWith('eyJ')
})

async function onTest(): Promise<void> {
  if (!keyFilled.value) {
    toast.warn('请先填写 TMDB v3 API Key')
    return
  }
  const before = { ...store.services.tmdb }
  store.setServiceState('tmdb', { status: 'loading' })
  const t0 = performance.now()
  try {
    // 表单里是脱敏的已保存值时传空串，后端改用已保存的 Key
    const r = await store.api.tests.tmdb({ key: isPhantom(keyText.value) ? '' : keyText.value })
    const message = r?.message || 'TMDB 已接受这个 v3 API Key'
    store.setServiceState('tmdb', { status: 'ok', latency_ms: performance.now() - t0, message })
    toast.success('TMDB Key 可用')
  } catch (err) {
    if (store.restoreIfTestCancelled('tmdb', before, err)) return
    const msg = err instanceof Error ? err.message : '测试失败'
    store.setServiceState('tmdb', { status: 'err', message: msg })
    toast.error(`TMDB Key 测试失败：${msg}`)
  }
}

const recallOn = computed(() => truthy(current.value.settings_tmdb_enable_external_id_recall, true))
const providersEmpty = computed(
  () => String(current.value.settings_tmdb_external_id_recall_providers ?? '').trim() === '',
)
</script>

<template>
  <article class="svc-panel cfg-panel" data-panel="tmdb">
    <CfgHero
      :icon="TMDB_ICON"
      title="TMDB"
      subtitle="元数据 · 分享识别 · 热榜"
      service="tmdb"
      :tone="keyFilled ? undefined : 'warn'"
      :label="keyFilled ? undefined : '未填写 API Key'"
      ok-text="Key 可用"
      action-text="测试 Key"
      action-title="用表单里的 Key（未改动时用已保存的 Key）请求一次 TMDB /3/authentication，确认 TMDB 接受这个 v3 API Key"
      :action-busy="services.tmdb?.status === 'loading'"
      @action="onTest"
    />
    <div class="svc-panel-body tmdb">
      <section class="svc-section tmdb-top">
        <div class="cfg-card tmdb-pass" :class="{ empty: !keyFilled }">
          <div class="tmdb-pass-head">
            <img class="tmdb-pass-logo" :src="tmdbLogo" alt="TMDB" draggable="false" />
            <span class="tmdb-pass-chip" :data-on="keyFilled">
              {{ keyFilled ? '已填写 v3 Key' : '未填写' }}
            </span>
          </div>
          <FieldSecret
            id="settings_tmdb_api_key"
            label="API Key"
            placeholder="v3 API Key"
            hint="只能用 v3 API Key；v4 读取令牌会被 TMDB 拒绝，相关功能静默拿不到结果。保存后立即生效。"
          />
          <CfgNote v-if="looksLikeV4Token" tone="warn">
            这个值以 <code>eyJ</code> 开头，像是 v4 读取令牌，不是 v3 API Key。
          </CfgNote>
          <p class="tmdb-pass-foot">
            <span class="tmdb-pass-foot-icon" aria-hidden="true" v-html="ICON.clock" />
            <span>
              点右上角「测试 Key」会向 TMDB 发一次校验请求，确认这个 Key 能用。缺 Key
              后补上时，别名补全会停用 30 分钟、Rapid 的未匹配结果缓存 1
              小时、热榜里失败的条目按退避重试，所以不会马上全部恢复。
            </span>
          </p>
        </div>

        <div class="cfg-card tmdb-uses">
          <div class="tmdb-uses-head">
            <span class="cfg-eyebrow">用到这个 KEY 的地方</span>
            <span class="tmdb-uses-sum" :data-on="keyFilled">
              {{ keyFilled ? `${USES.length} 处都可用` : `缺 Key 时这 ${USES.length} 处受影响` }}
            </span>
          </div>
          <ul>
            <li v-for="u in USES" :key="u.key" :data-missing="!keyFilled">
              <span class="tmdb-use-icon" aria-hidden="true" v-html="u.icon" />
              <span class="tmdb-use-name">{{ u.name }}</span>
              <span v-if="keyFilled" class="tmdb-use-ok" title="可用" v-html="ICON.check" />
              <span v-else class="tmdb-use-state">{{ u.missing }}</span>
            </li>
          </ul>
          <p class="tmdb-credit">本产品使用 TMDB API，但未经 TMDB 认可或认证。</p>
        </div>
      </section>

      <section class="svc-section tmdb-match">
        <div class="svc-section-head">
          <span class="svc-section-title">匹配流程</span>
          <span class="svc-section-meta">TG 识别分享和热榜订阅时，按这个顺序找 TMDB 条目</span>
        </div>
        <ol class="tmdb-steps">
          <li class="tmdb-step">
            <span class="tmdb-step-no">1</span>
            <div class="tmdb-step-main">
              <div class="tmdb-step-head">
                <b>按标题和年份搜索</b>
              </div>
              <p>用多个标题变体搜 TMDB，收集候选并打分。</p>
              <div class="tmdb-step-opt">
                <FieldSwitch
                  id="settings_tmdb_safe_early_stop"
                  :fallback="true"
                  plain
                  label="安全提前停止"
                  desc="已有明显胜出的候选时不再搜剩下的变体，少发请求；关闭后总是搜完，更慢但更全。"
                />
              </div>
            </div>
          </li>
          <li class="tmdb-step">
            <span class="tmdb-step-no">2</span>
            <div class="tmdb-step-main">
              <div class="tmdb-step-head"><b>别名补全</b></div>
              <p>候选还不可靠时，取候选的别名和译名再比一次。缺 Key 时这一步停用 30 分钟。</p>
            </div>
          </li>
          <li class="tmdb-step" :class="{ off: !recallOn }">
            <span class="tmdb-step-no">3</span>
            <div class="tmdb-step-main">
              <div class="tmdb-step-head">
                <b>外部 ID 兜底召回</b>
              </div>
              <p>
                仍不可靠时，按标题和年份去 IMDb / 豆瓣查 IMDb ID，再用 TMDB /find
                反查。命中只作为高分候选，不直接锁定；类型不一致的命中会丢弃。
              </p>
              <div class="tmdb-step-opt">
                <FieldSwitch
                  id="settings_tmdb_enable_external_id_recall"
                  :fallback="true"
                  plain
                  label="启用兜底召回"
                />
                <div v-if="recallOn" class="tmdb-step-grid">
                  <FieldChoice
                    id="settings_tmdb_external_id_recall_providers"
                    label="来源顺序"
                    variant="chips"
                    :options="PROVIDER_OPTIONS"
                    unknown-hint="自定义顺序"
                  />
                  <FieldTune
                    id="settings_tmdb_external_id_recall_timeout_sec"
                    label="每次查询超时"
                    unit="秒"
                    :min="0.1"
                    :max="60"
                    :step="0.1"
                    strict
                    :presets="TIMEOUT_PRESETS"
                    hint="0.1–60 秒。"
                  />
                </div>
                <CfgNote v-if="recallOn && providersEmpty" tone="warn">
                  来源为空：兜底召回开着，但一个来源都不会尝试。
                </CfgNote>
              </div>
            </div>
          </li>
          <li class="tmdb-step last">
            <span class="tmdb-step-no">4</span>
            <div class="tmdb-step-main">
              <div class="tmdb-step-head"><b>打分，选出最佳候选</b></div>
              <p>得到 tmdb_id，用于海报、标题和订阅。</p>
            </div>
          </li>
        </ol>
      </section>
    </div>
  </article>
</template>

<style scoped>
.tmdb {
  --brand: #01b4e4;
  --brand-2: #90cea1;
}
.tmdb-top {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 16px;
  padding-top: 20px;
}

/* 凭证卡：像一张通行证，左边一条品牌色渐变 */
.tmdb-pass {
  --brand: #01b4e4;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 22px 22px 20px 30px;
  overflow: hidden;
}
.tmdb-pass::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 6px;
  background: linear-gradient(180deg, #90cea1, #01b4e4);
}
.tmdb-pass.empty::before {
  background: linear-gradient(
    180deg,
    var(--state-warning),
    color-mix(in srgb, var(--state-warning) 30%, transparent)
  );
}
.tmdb-pass-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
/* TMDB 官方字标：原样显示；没填 Key 的状态由左边色条和右边徽标表达，不改标志的颜色 */
.tmdb-pass-logo {
  display: block;
  height: 18px;
  width: auto;
  user-select: none;
}
.tmdb-pass-chip {
  height: 24px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  font-weight: 600;
  line-height: 24px;
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 13%, transparent);
}
.tmdb-pass-chip[data-on='true'] {
  color: #4fc8ea;
  background: color-mix(in srgb, #01b4e4 14%, transparent);
}
/* 底注压在卡片底边：浅底小块，和上面的表单分开 */
.tmdb-pass-foot {
  display: flex;
  gap: 10px;
  margin-top: auto;
  padding: 12px 14px;
  border-radius: 12px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
  background: color-mix(in srgb, var(--text) 3.5%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 5%, transparent);
  text-wrap: pretty;
}
.tmdb-pass-foot-icon {
  flex: 0 0 auto;
  display: inline-flex;
  padding-top: 3px;
  color: var(--muted);
}
.tmdb-pass-foot-icon :deep(svg) {
  width: 13px;
  height: 13px;
}

/* 用到 Key 的地方 */
.tmdb-uses {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 20px;
}
.tmdb-uses-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.tmdb-credit {
  margin-top: auto;
  padding-top: 10px;
  font-size: var(--fs-xs);
  color: var(--text-faint);
}
.tmdb-uses-sum {
  font-size: var(--fs-xs);
  color: var(--state-warning);
  white-space: nowrap;
}
.tmdb-uses-sum[data-on='true'] {
  color: var(--state-success);
}
.tmdb-uses ul {
  display: flex;
  flex-direction: column;
  list-style: none;
}
.tmdb-uses li {
  display: grid;
  grid-template-columns: 30px minmax(0, auto) minmax(0, 1fr);
  align-items: center;
  gap: 10px;
  padding: 10px 0;
  border-top: 1px solid var(--border);
}
.tmdb-uses li:first-child {
  border-top: 0;
}
.tmdb-use-icon {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  color: #4fc8ea;
  background: color-mix(in srgb, #01b4e4 13%, transparent);
}
.tmdb-use-icon :deep(svg) {
  width: 15px;
  height: 15px;
}
.tmdb-use-name {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text);
  white-space: nowrap;
}
.tmdb-use-state {
  justify-self: end;
  text-align: right;
  font-size: var(--fs-sm);
  color: var(--state-warning);
}
.tmdb-use-ok {
  justify-self: end;
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  color: var(--state-success);
  background: color-mix(in srgb, var(--state-success) 13%, transparent);
}
.tmdb-use-ok :deep(svg) {
  width: 11px;
  height: 11px;
  stroke-width: 3;
}
.tmdb-uses li[data-missing='true'] .tmdb-use-icon {
  color: var(--state-warning);
  background: color-mix(in srgb, var(--state-warning) 12%, transparent);
}

/* 匹配流程：竖排步骤，序号之间连一条线 */
.tmdb-steps {
  display: flex;
  flex-direction: column;
  list-style: none;
}
.tmdb-step {
  position: relative;
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr);
  gap: 16px;
  padding-bottom: 22px;
}
.tmdb-step::before {
  content: '';
  position: absolute;
  left: 15.5px;
  top: 32px;
  bottom: 0;
  width: 1px;
  background: linear-gradient(
    180deg,
    color-mix(in srgb, #01b4e4 70%, transparent),
    color-mix(in srgb, #90cea1 45%, transparent)
  );
}
.tmdb-step.last {
  padding-bottom: 0;
}
.tmdb-step.last::before {
  display: none;
}
.tmdb-step-no {
  position: relative;
  z-index: 1;
  display: inline-grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  font-size: var(--fs-sm);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #4fc8ea;
  background: color-mix(in srgb, #01b4e4 10%, var(--surface-2));
  box-shadow: inset 0 0 0 1px color-mix(in srgb, #01b4e4 55%, transparent);
}
.tmdb-step.last .tmdb-step-no {
  color: #0d1a14;
  background: linear-gradient(135deg, #90cea1, #01b4e4);
  box-shadow: 0 6px 16px -8px #01b4e4;
}
.tmdb-step-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-top: 5px;
}
.tmdb-step-head b {
  font-size: var(--fs-md);
  font-weight: 650;
  color: var(--text-strong);
}
.tmdb-step-main > p {
  max-width: 820px;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-faint);
  text-wrap: pretty;
}
.tmdb-step-opt {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin-top: 10px;
  padding: 14px 16px;
  border-radius: 13px;
  border: 1px solid var(--border);
  background: var(--surface-2);
}
.tmdb-step-opt :deep(.cfg-switch .cfg-switch-label) {
  font-size: var(--fs-base);
}
.tmdb-step-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px 20px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.tmdb-step.off .tmdb-step-no {
  color: var(--text-faint);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border-strong);
}
.tmdb-step.off::before {
  background: repeating-linear-gradient(180deg, var(--border-strong) 0 4px, transparent 4px 8px);
}

@media (max-width: 960px) {
  .tmdb-top {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 640px) {
  .tmdb-step-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .tmdb-uses li {
    grid-template-columns: 30px minmax(0, 1fr) auto;
  }
  .tmdb-use-state {
    grid-column: 2 / -1;
    justify-self: start;
    text-align: left;
  }
}
</style>
