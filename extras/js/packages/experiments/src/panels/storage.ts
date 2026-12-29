import { parseLayout, type PanelLayout } from './layout'

export type MediaSettings = {
  view: 'step' | 'grid' | 'compare'
  picked: { modelId: string; item: string; step: number }[]
  /** The panel's step slider moves apart from the other media panels. */
  ownStep?: boolean
}

export type PanelView = {
  media?: Record<string, MediaSettings>
  folded: string[]
  smoothing?: number
  xAxis?: 'step' | 'time'
  archive?: Pick<PanelLayout, 'log_scale' | 'added'>
  layout: PanelLayout | null
}

export type PanelNotice = {
  severity: 'info' | 'warn'
  summary: string
  detail: string
}

const PREFIX = 'luml.experiments.view.'
const MAX_ENTRIES = 100
const MAX_ENTRY_BYTES = 100 * 1024
const MAX_BYTES = 1024 * 1024
const encoder = new TextEncoder()

// An empty string marks an entry opened in this tab. A nonempty one holds
// changes that couldn't be persisted. Some browsers block both storage APIs.
const memory = new Map<string, string>()
function tabValue(key: string) {
  try {
    return memory.get(key) ?? sessionStorage.getItem(key)
  } catch {
    return memory.get(key) ?? null
  }
}

function remember(key: string, value: string) {
  try {
    sessionStorage.setItem(key, value)
    memory.delete(key)
  } catch {
    memory.set(key, value)
  }
}

function readEntry(raw: string) {
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

export function openView(key: string): PanelView {
  const empty = { folded: [], layout: null }
  const temporary = tabValue(key)
  let entry
  try {
    entry = readEntry(temporary || localStorage.getItem(key) || '')
  } catch {
    return empty
  }
  if (
    !entry ||
    !Array.isArray(entry.folded) ||
    !entry.folded.every((s: unknown) => typeof s === 'string')
  ) {
    return empty
  }
  if (!temporary) {
    remember(key, '')
    try {
      localStorage.setItem(key, JSON.stringify({ ...entry, opened: Date.now() }))
    } catch {
      // Read access may still work when the browser refuses writes.
    }
  }
  const view: PanelView = { folded: entry.folded, layout: parseLayout(entry.layout) }
  if (entry.xAxis === 'time') view.xAxis = 'time'
  if (Number.isFinite(entry.smoothing) && entry.smoothing > 0 && entry.smoothing <= 0.99)
    view.smoothing = entry.smoothing
  if (entry.media && typeof entry.media === 'object') {
    const settings = Object.entries(entry.media as Record<string, MediaSettings>).filter(
      ([, value]) =>
        value &&
        ['step', 'grid', 'compare'].includes(value.view) &&
        (value.ownStep === undefined || value.ownStep === true) &&
        Array.isArray(value.picked) &&
        value.picked.length <= 4 &&
        value.picked.every(
          (p) =>
            p &&
            typeof p.modelId === 'string' &&
            typeof p.item === 'string' &&
            Number.isSafeInteger(p.step),
        ),
    )
    if (settings.length) view.media = Object.fromEntries(settings)
  }
  const archive = parseLayout(entry.archive)
  if (archive) view.archive = { log_scale: archive.log_scale, added: archive.added }
  return view
}

function entryBytes(key: string, raw: string) {
  return encoder.encode(key).byteLength + encoder.encode(raw).byteLength
}

function otherEntries(key: string) {
  const entries = []
  for (let i = 0; i < localStorage.length; i++) {
    const id = localStorage.key(i)
    if (!id?.startsWith(PREFIX) || id === key) continue
    const raw = localStorage.getItem(id)
    if (raw === null) continue
    const entry = readEntry(raw)
    entries.push({
      key: id,
      name: typeof entry?.name === 'string' ? entry.name : id.slice(PREFIX.length),
      opened: Number(entry?.opened) || 0,
      session: Number(tabValue(id) !== null),
      bytes: entryBytes(id, raw),
    })
  }
  return entries.sort((a, b) => a.session - b.session || a.opened - b.opened)
}

export function saveView(key: string, name: string, view: PanelView): PanelNotice[] {
  const raw = JSON.stringify({ ...view, name, opened: Date.now() })
  const bytes = entryBytes(key, raw)
  if (bytes <= MAX_ENTRY_BYTES) {
    try {
      if (
        !view.layout &&
        !view.folded.length &&
        !view.archive &&
        !view.media &&
        !view.smoothing &&
        view.xAxis !== 'time'
      ) {
        localStorage.removeItem(key)
        remember(key, '')
        return []
      }
      const entries = otherEntries(key)
      let total = entries.reduce((sum, entry) => sum + entry.bytes, bytes)
      // Write first so blocked storage never costs the user an existing layout.
      localStorage.setItem(key, raw)
      remember(key, '')
      const cleared: string[] = []
      while (entries.length >= MAX_ENTRIES || total > MAX_BYTES) {
        const oldest = entries.shift()!
        localStorage.removeItem(oldest.key)
        total -= oldest.bytes
        cleared.push(oldest.name)
      }
      if (!cleared.length) return []
      const more = cleared.length > 3 ? ` and ${cleared.length - 3} more` : ''
      return [
        {
          severity: 'info',
          summary: 'Older layouts cleared',
          detail: `To make room, saved layouts were cleared for: ${cleared.slice(0, 3).join(', ')}${more}.`,
        },
      ]
    } catch {
      // Quota and privacy settings can block access even within the app limits.
    }
  }
  remember(key, raw)
  return [
    {
      severity: 'warn',
      summary: 'Layout not saved',
      detail: 'This layout could not be saved in this browser.',
    },
  ]
}
