const PREVIEW_CHARACTERS = 2_000

export function isLargeText(text: string): boolean {
  return text.length > PREVIEW_CHARACTERS
}

const isHighSurrogate = (code: number) => code >= 0xd800 && code <= 0xdbff

/** A cut of `text` at `end`, moved back one code unit when it would split a surrogate pair. */
function surrogateSafeEnd(text: string, end: number): number {
  if (end >= text.length) return text.length
  return isHighSurrogate(text.charCodeAt(end - 1)) ? end - 1 : end
}

/** The first PREVIEW_CHARACTERS code units, without splitting a surrogate pair at the end. */
export function previewText(text: string): string {
  if (!isLargeText(text)) return text
  return text.slice(0, surrogateSafeEnd(text, PREVIEW_CHARACTERS))
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB']
  let size = bytes / 1024
  let unit = 0
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024
    unit++
  }
  return `${size.toFixed(1)} ${units[unit]}`
}
