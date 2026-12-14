import type { InjectionKey } from 'vue'

export type ValueFormat = 'raw' | 'json' | 'yaml' | 'markdown'
export const MarkdownRendererKey: InjectionKey<(source: string) => string> = Symbol('lui-markdown')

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
