// utils/dom.js —— 极简 DOM helpers, 与 NSFW 同源
export const $  = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
export const on = (el, evt, handler, opts) => el && el.addEventListener(evt, handler, opts);
export const off = (el, evt, handler, opts) => el && el.removeEventListener(evt, handler, opts);

export function delegate(root, evt, selector, handler) {
    on(root, evt, (e) => {
        const target = e.target.closest(selector);
        if (target && root.contains(target)) handler(e, target);
    });
}
