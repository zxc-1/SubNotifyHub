// pages/builtins/addSubModal.js —— 添加订阅 modal 提交逻辑 + inline 校验
import { $ } from '../../utils/dom.js';
import { openModal, closeModal } from '../../components/modal.js';
import { state } from '../../store/state.js';
import { toast } from '../../components/toast.js';
import * as SubsAPI from '../../api/subscriptions.js';
import { loadDeliveryPrefs } from '../defaults.js';

let _bound = false;
let _onAdded = null;

// 接受: http(s):// 完整链接, 或榜单 Key (a-z0-9_-, 4-64 字符)
const URL_RE = /^https?:\/\/[^\s]+$/i;
const KEY_RE = /^[a-z0-9][a-z0-9_-]{2,63}$/i;

function validateUrl(value) {
    const v = String(value || '').trim();
    if (!v) return '请输入榜单链接或 Key';
    if (URL_RE.test(v)) return '';
    if (KEY_RE.test(v)) return '';
    return '链接需以 http(s):// 开头, 或为榜单 Key (例: movie_top250)';
}

function setUrlError(msg) {
    const input = $('#addSubUrl');
    const err = $('#addSubUrlError');
    if (!input || !err) return;
    if (msg) {
        input.classList.add('is-invalid');
        input.setAttribute('aria-invalid', 'true');
        err.textContent = msg;
        err.hidden = false;
    } else {
        input.classList.remove('is-invalid');
        input.removeAttribute('aria-invalid');
        err.textContent = '';
        err.hidden = true;
    }
}

export function initAddSubModal({ onAdded } = {}) {
    _onAdded = onAdded || null;
    if (_bound) return;
    _bound = true;
    const submitBtn = $('#btnSubmitAdd');
    if (submitBtn) submitBtn.addEventListener('click', () => submit());
    const trigger = $('#btnAddSub');
    if (trigger) trigger.addEventListener('click', () => open());
    const urlInput = $('#addSubUrl');
    if (urlInput) {
        // onBlur 才报错 (避免输入中骚扰); 输入时若已有错误则即时清除
        urlInput.addEventListener('blur', () => {
            const msg = validateUrl(urlInput.value);
            if (msg) setUrlError(msg);
        });
        urlInput.addEventListener('input', () => {
            if (urlInput.classList.contains('is-invalid')) {
                const msg = validateUrl(urlInput.value);
                if (!msg) setUrlError('');
            }
        });
    }
}

export function open() {
    const prefs = loadDeliveryPrefs();
    const chatInput = $('#addSubChatId');
    if (chatInput) chatInput.value = state.prefChatId ? String(state.prefChatId) : '';
    const urlInput = $('#addSubUrl');
    if (urlInput) urlInput.value = '';
    setUrlError('');
    const useDefaults = $('#addSubUseDefaultRules');
    if (useDefaults) useDefaults.checked = true;
    const policyRadio = document.querySelector(`input[name="addPolicy"][value="${prefs.sub_policy}"]`);
    if (policyRadio) policyRadio.checked = true;
    openModal('addSubModal');
    setTimeout(() => urlInput && urlInput.focus(), 30);
}

async function submit() {
    const urlInput = $('#addSubUrl');
    const url = (urlInput?.value || '').trim();
    const chatId = parseInt($('#addSubChatId')?.value || state.prefChatId || 0, 10);
    const policy = document.querySelector('input[name="addPolicy"]:checked')?.value || 'new_only';
    const useDefaults = !!$('#addSubUseDefaultRules')?.checked;
    const prefs = loadDeliveryPrefs();

    // inline 校验: 失败聚焦字段 + 字段下错误提示, 不弹 toast
    const urlErr = validateUrl(url);
    if (urlErr) {
        setUrlError(urlErr);
        urlInput?.focus();
        return;
    }
    if (!chatId) { toast('缺少 Chat ID, 请先配置 TG_CHAT_ID', 'error'); return; }

    const btn = $('#btnSubmitAdd');
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner-small"></span> 添加中...'; }

    const filters = useDefaults && Object.keys(state.defaultRules || {}).length
        ? { auto_rules: state.defaultRules, notify_new_items: true }
        : undefined;

    const res = await SubsAPI.addSubscription({
        chat_id: chatId, url, mode: prefs.mode || 'incremental',
        sub_policy: policy, backfill_first: policy === 'paged', filters,
    });

    if (btn) { btn.disabled = false; btn.textContent = '添加'; }

    if (res.ok) {
        toast('添加成功', 'success');
        closeModal('addSubModal');
        if (typeof _onAdded === 'function') await _onAdded();
    } else {
        toast('添加失败: ' + (res.detail || ''), 'error');
    }
}
