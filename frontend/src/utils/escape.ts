// utils/escape.ts —— HTML/属性转义
const ESC: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}

export function escapeHtml(s: string | null | undefined): string {
  if (s == null) return ''
  return String(s).replace(/[&<>"']/g, (c) => ESC[c])
}

export function escapeAttr(s: string | null | undefined): string {
  return escapeHtml(s)
}
