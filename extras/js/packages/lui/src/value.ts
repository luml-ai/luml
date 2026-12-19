import { defineAsyncComponent, h, type InjectionKey } from 'vue'
import LuiMessage from './LuiMessage.vue'

export type ValueFormat = 'raw' | 'json' | 'yaml' | 'markdown'
export const MarkdownRendererKey: InjectionKey<(source: string) => string> = Symbol('lui-markdown')

export const markdownStates = {
  delay: 0,
  timeout: 15000,
  suspensible: false,
  loadingComponent: () => h('div', { role: 'status' }, 'Loading Markdown…'),
  errorComponent: () => h(LuiMessage, { severity: 'error' }, () => 'Could not display Markdown.'),
}

export const LuiMarkdown = defineAsyncComponent({
  loader: () => import('./MarkdownValue.vue'),
  ...markdownStates,
})

export function hasMarkdownContent(html: string): boolean {
  const template = document.createElement('template')
  template.innerHTML = html
  const fragment = template.content
  fragment.querySelectorAll('style, title, desc, defs, [hidden]').forEach((node) => node.remove())
  return (
    !!fragment.textContent?.trim() ||
    !!fragment.querySelector(
      'hr, img[src]:not([src=""]), img[alt]:not([alt=""]), input:not([type=hidden]), audio[controls], video, svg :is(path, rect, circle, ellipse, line, polyline, polygon, use)',
    )
  )
}

export function safeEnd(text: string, end: number): number {
  if (end >= text.length) return text.length
  const code = text.charCodeAt(end - 1)
  return code >= 0xd800 && code <= 0xdbff ? end - 1 : end
}

export function valueRows(text: string): string[] {
  const rows: string[] = []
  for (const line of text.split('\n')) {
    if (!line) rows.push('')
    for (let start = 0; start < line.length; ) {
      const end = safeEnd(line, start + 1000)
      rows.push(line.slice(start, end))
      start = end
    }
  }
  return rows
}
