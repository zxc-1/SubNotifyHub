// 极简 DOM helpers
export const $  = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
export const on = (el, evt, handler, opts) => el && el.addEventListener(evt, handler, opts);
