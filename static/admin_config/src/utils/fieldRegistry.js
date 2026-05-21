// 字段元数据：搬移自 static/js/config.js 的 ConfigPage.fieldMappings，
// 增加 service / type / sensitive 维度，便于 rail / diff / 字段渲染统一处理。
//
// type:    'string' | 'number' | 'checkbox' | 'list' | 'enum' | 'time'
// sensitive: 标记为 secret 字段（password 框 + 脱敏 diff）
// service: 该字段所属 service id（与左侧 rail 一一对应）
//
// 严格保持 group/field 名称与后端 services/admin_config/field_registry 一致。

export const FIELD_REGISTRY = {
    // ===== Emby（service: emby） =====
    settings_emby_base_url:        { group: 'settings', field: 'emby_base_url',        service: 'emby',     type: 'string' },
    settings_emby_api_key:         { group: 'settings', field: 'emby_api_key',         service: 'emby',     type: 'string', sensitive: true },
    settings_emby_wait_image:      { group: 'settings', field: 'emby_wait_image',      service: 'emby',     type: 'checkbox' },
    settings_emby_wait_image_max:  { group: 'settings', field: 'emby_wait_image_max',  service: 'emby',     type: 'number' },

    // ===== TMDB（service: tmdb） =====
    settings_tmdb_api_key:         { group: 'settings', field: 'tmdb_api_key',         service: 'tmdb',     type: 'string', sensitive: true },

    // ===== Webhook（service: webhook） =====
    settings_webhook_secret:       { group: 'settings', field: 'webhook_secret',       service: 'webhook',  type: 'string', sensitive: true },
    settings_webhook_allowed_ips:  { group: 'settings', field: 'webhook_allowed_ips',  service: 'webhook',  type: 'list' },
    settings_webhook_trust_proxy:  { group: 'settings', field: 'webhook_trust_proxy',  service: 'webhook',  type: 'checkbox' },

    // ===== Notifier（service: notifier） =====
    notifier_notifier_types:               { group: 'notifier', field: 'notifier_types',           service: 'notifier', type: 'list' },
    notifier_notifier_queue_size:          { group: 'notifier', field: 'notifier_queue_size',      service: 'notifier', type: 'number' },
    notifier_notifier_concurrency:         { group: 'notifier', field: 'notifier_concurrency',     service: 'notifier', type: 'number' },
    notifier_notifier_timeout:             { group: 'notifier', field: 'notifier_timeout',         service: 'notifier', type: 'number' },
    notifier_notifier_enqueue_timeout:     { group: 'notifier', field: 'notifier_enqueue_timeout', service: 'notifier', type: 'number' },
    notifier_notifier_parallel:            { group: 'notifier', field: 'notifier_parallel',        service: 'notifier', type: 'checkbox' },
    notifier_notifier_require_all:         { group: 'notifier', field: 'notifier_require_all',     service: 'notifier', type: 'checkbox' },
    notifier_notifier_dry_run:             { group: 'notifier', field: 'notifier_dry_run',         service: 'notifier', type: 'checkbox' },
    notifier_notifier_max_retry:           { group: 'notifier', field: 'notifier_max_retry',       service: 'notifier', type: 'number' },
    notifier_notifier_backoff_base:        { group: 'notifier', field: 'notifier_backoff_base',    service: 'notifier', type: 'number' },
    notifier_notifier_backoff_max:         { group: 'notifier', field: 'notifier_backoff_max',     service: 'notifier', type: 'number' },
    notifier_notifier_jitter:              { group: 'notifier', field: 'notifier_jitter',          service: 'notifier', type: 'number' },
    notifier_notifier_agg_window:          { group: 'notifier', field: 'notifier_agg_window',      service: 'notifier', type: 'number' },
    notifier_notifier_agg_max:             { group: 'notifier', field: 'notifier_agg_max',         service: 'notifier', type: 'number' },
    notifier_episode_dedup_strategy:       { group: 'notifier', field: 'episode_dedup_strategy',   service: 'notifier', type: 'enum' },
    notifier_dedup_ttl:                    { group: 'notifier', field: 'dedup_ttl',                service: 'notifier', type: 'number' },
    notifier_dedup_max_size:               { group: 'notifier', field: 'dedup_max_size',           service: 'notifier', type: 'number' },
    notifier_dedup_persistent:             { group: 'notifier', field: 'dedup_persistent',         service: 'notifier', type: 'checkbox' },

    // ===== Telegram（service: telegram） =====
    telegram_bot_token:           { group: 'telegram', field: 'bot_token',         service: 'telegram', type: 'string', sensitive: true },
    telegram_chat_id:             { group: 'telegram', field: 'chat_id',           service: 'telegram', type: 'string' },
    telegram_bot_mode:            { group: 'telegram', field: 'bot_mode',          service: 'telegram', type: 'enum' },
    telegram_poll_timeout:        { group: 'telegram', field: 'poll_timeout',      service: 'telegram', type: 'number' },
    telegram_inbound_enabled:     { group: 'telegram', field: 'inbound_enabled',   service: 'telegram', type: 'checkbox' },
    telegram_outbox_enabled:      { group: 'telegram', field: 'outbox_enabled',    service: 'telegram', type: 'checkbox' },
    telegram_allowed_user_ids:    { group: 'telegram', field: 'allowed_user_ids',  service: 'telegram', type: 'list' },
    telegram_webhook_secret:      { group: 'telegram', field: 'webhook_secret',    service: 'telegram', type: 'string', sensitive: true },

    // ===== Cloud 115（service: cloud115） =====
    cloud115_cookie:              { group: 'cloud115', field: 'cookie',           service: 'cloud115', type: 'string', sensitive: true },
    cloud115_qr_app:              { group: 'cloud115', field: 'qr_app',           service: 'cloud115', type: 'enum' },
    cloud115_dup_mode:            { group: 'cloud115', field: 'dup_mode',         service: 'cloud115', type: 'enum' },
    cloud115_dup_window:          { group: 'cloud115', field: 'dup_window',       service: 'cloud115', type: 'number' },
    cloud115_health_enabled:      { group: 'cloud115', field: 'health_enabled',   service: 'cloud115', type: 'checkbox' },
    cloud115_poll_on_submit:      { group: 'cloud115', field: 'poll_on_submit',   service: 'cloud115', type: 'checkbox' },
    cloud115_rapid_enabled:                     { group: 'cloud115', field: 'rapid_enabled',                     service: 'cloud115', type: 'checkbox' },
    cloud115_rapid_openlist_base_url:           { group: 'cloud115', field: 'rapid_openlist_base_url',           service: 'cloud115', type: 'string' },
    cloud115_rapid_openlist_token:              { group: 'cloud115', field: 'rapid_openlist_token',              service: 'cloud115', type: 'string', sensitive: true },
    cloud115_rapid_allow_hybrid_hash:           { group: 'cloud115', field: 'rapid_allow_hybrid_hash',           service: 'cloud115', type: 'checkbox' },
    cloud115_rapid_hybrid_max_bytes:            { group: 'cloud115', field: 'rapid_hybrid_max_bytes',            service: 'cloud115', type: 'number' },
    cloud115_rapid_upload_fallback_enabled:     { group: 'cloud115', field: 'rapid_upload_fallback_enabled',     service: 'cloud115', type: 'checkbox' },
    cloud115_rapid_upload_fallback_max_bytes:   { group: 'cloud115', field: 'rapid_upload_fallback_max_bytes',   service: 'cloud115', type: 'number' },
    cloud115_rapid_dynamic_openlist_providers:  { group: 'cloud115', field: 'rapid_dynamic_openlist_providers',  service: 'cloud115', type: 'list' },
    cloud115_rapid_batch_max_concurrency:        { group: 'cloud115', field: 'rapid_batch_max_concurrency',        service: 'cloud115', type: 'number' },
    cloud115_rapid_temp_resource_ttl_seconds:    { group: 'cloud115', field: 'rapid_temp_resource_ttl_seconds',    service: 'cloud115', type: 'number' },
    cloud115_rapid_cleanup_batch_size:           { group: 'cloud115', field: 'rapid_cleanup_batch_size',           service: 'cloud115', type: 'number' },

    // ===== Forward（service: forward） =====
    forward_enabled:              { group: 'forward', field: 'enabled',           service: 'forward', type: 'checkbox' },
    forward_debug:                { group: 'forward', field: 'debug',             service: 'forward', type: 'checkbox' },
    forward_season_filter:        { group: 'forward', field: 'season_filter',     service: 'forward', type: 'checkbox' },
    forward_sub_cache_ttl:        { group: 'forward', field: 'sub_cache_ttl',     service: 'forward', type: 'number' },
    forward_mediahelp_base:       { group: 'forward', field: 'mediahelp_base',    service: 'forward', type: 'string' },
    forward_mediahelp_username:   { group: 'forward', field: 'mediahelp_username', service: 'forward', type: 'string' },
    forward_mediahelp_password:   { group: 'forward', field: 'mediahelp_password', service: 'forward', type: 'string', sensitive: true },
    forward_token:                { group: 'forward', field: 'token',             service: 'forward', type: 'string', sensitive: true },
    forward_allow_no_token:       { group: 'forward', field: 'allow_no_token',    service: 'forward', type: 'checkbox' },
    forward_allow_public_notify:  { group: 'forward', field: 'allow_public_notify', service: 'forward', type: 'checkbox' },

    // ===== HDHive（service: hdhive） =====
    hdhive_checkin_enabled:               { group: 'hdhive', field: 'checkin_enabled',                service: 'hdhive', type: 'checkbox' },
    hdhive_login_discovery_enabled:       { group: 'hdhive', field: 'login_discovery_enabled',        service: 'hdhive', type: 'checkbox' },
    hdhive_login_action_id_override:      { group: 'hdhive', field: 'login_action_id_override',       service: 'hdhive', type: 'string' },
    hdhive_login_discovery_ttl_sec:       { group: 'hdhive', field: 'login_discovery_ttl_sec',        service: 'hdhive', type: 'number' },
    hdhive_checkin_schedule_mode:         { group: 'hdhive', field: 'checkin_schedule_mode',          service: 'hdhive', type: 'enum' },
    hdhive_checkin_random_window_start:   { group: 'hdhive', field: 'checkin_random_window_start',    service: 'hdhive', type: 'time' },
    hdhive_checkin_random_window_end:     { group: 'hdhive', field: 'checkin_random_window_end',      service: 'hdhive', type: 'time' },
    hdhive_checkin_cron:                  { group: 'hdhive', field: 'checkin_cron',                   service: 'hdhive', type: 'string' },
    hdhive_checkin_discovery_enabled:     { group: 'hdhive', field: 'checkin_discovery_enabled',      service: 'hdhive', type: 'checkbox' },
    hdhive_checkin_action_id_override:    { group: 'hdhive', field: 'checkin_action_id_override',     service: 'hdhive', type: 'string' },
    hdhive_checkin_discovery_ttl_sec:     { group: 'hdhive', field: 'checkin_discovery_ttl_sec',      service: 'hdhive', type: 'number' },
};

export const SERVICE_GROUPS = ['settings', 'notifier', 'telegram', 'cloud115', 'forward', 'hdhive'];

// 反查索引：O(1) 判断 (group, field) 是否在 FIELD_REGISTRY 已注册
// 给 importConfig / renderableDiff 共用，避免每次扫整张表。
const _GROUP_FIELD_TO_ID = (() => {
    const map = {};
    for (const [id, meta] of Object.entries(FIELD_REGISTRY)) {
        map[meta.group + ':' + meta.field] = id;
    }
    return map;
})();

export const KNOWN_GROUP_FIELDS = (() => {
    const map = {};
    for (const meta of Object.values(FIELD_REGISTRY)) {
        if (!map[meta.group]) map[meta.group] = new Set();
        map[meta.group].add(meta.field);
    }
    // 不在 FIELD_REGISTRY 里但属于合法 config 的扩展字段
    // - hdhive_accounts 是账号数组，由 hdhive_ui.js 管理（不是单一 input 元素）
    if (!map.hdhive) map.hdhive = new Set();
    map.hdhive.add('hdhive_accounts');
    return map;
})();

export function elementIdFor(group, field) {
    return _GROUP_FIELD_TO_ID[group + ':' + field] || null;
}

export function fieldsForService(serviceId) {
    return Object.entries(FIELD_REGISTRY)
        .filter(([, meta]) => meta.service === serviceId)
        .map(([id, meta]) => ({ id, ...meta }));
}

export function readElementValue(elementId) {
    const meta = FIELD_REGISTRY[elementId];
    if (!meta) return undefined;
    const el = document.getElementById(elementId);
    if (!el) return undefined;
    if (meta.type === 'checkbox') return !!el.checked;
    if (meta.type === 'number') {
        const n = parseFloat(el.value);
        return Number.isFinite(n) ? n : 0;
    }
    if (meta.type === 'list') {
        return String(el.value || '').split(',').map(s => s.trim()).filter(Boolean);
    }
    return el.value;
}

export function writeElementValue(elementId, value) {
    const meta = FIELD_REGISTRY[elementId];
    if (!meta) return;
    const el = document.getElementById(elementId);
    if (!el) return;
    if (value === undefined || value === null) {
        value = meta.type === 'checkbox' ? false : '';
    }
    if (meta.type === 'checkbox') {
        el.checked = !!value;
    } else if (meta.type === 'list' && Array.isArray(value)) {
        el.value = value.join(', ');
    } else {
        el.value = value;
    }
}

/**
 * 把后端返回的 config 规范化：list 类型的字段，把逗号分隔字符串转成数组。
 * 调用方对 originalData 和 currentData 都各自调一次，确保 diff 比较的两侧形态一致。
 */
export function normalizeConfigForList(config) {
    if (!config || typeof config !== 'object') return config;
    for (const meta of Object.values(FIELD_REGISTRY)) {
        if (meta.type !== 'list') continue;
        const group = config[meta.group];
        if (!group || typeof group !== 'object') continue;
        const v = group[meta.field];
        if (typeof v === 'string') {
            group[meta.field] = v.split(',').map(s => s.trim()).filter(Boolean);
        } else if (v == null) {
            group[meta.field] = [];
        }
    }
    return config;
}
