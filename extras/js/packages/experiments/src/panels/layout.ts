export type PanelLayout = {
  pinned: string[]
  hidden: string[]
  wide: string[]
  log_scale: string[]
  added: Record<string, string[]>
}

export type LayoutCopy = {
  layout: PanelLayout | null
  group_id: string
  group_name: string
  group_layout: PanelLayout | null
  group_layout_ms?: number
}

export type PanelSource =
  | {
      kind: 'tracker'
      experimentId?: string
      load: () => Promise<LayoutCopy>
      save: (groupId: string, own: boolean, layout: PanelLayout | null) => Promise<void>
    }
  | { kind: 'groups' }
  | { kind: 'artifact' | 'collection'; id: string; name: string }

export const automatic: PanelLayout = { pinned: [], hidden: [], wide: [], log_scale: [], added: {} }

function names(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((name) => typeof name === 'string')
}

// A missing field means no changes of that kind. An empty object is an explicit layout.
export function parseLayout(value: unknown): PanelLayout | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const { pinned = [], hidden = [], wide = [], log_scale = [], added = {} } = value as PanelLayout
  if (
    ![pinned, hidden, wide, log_scale].every(names) ||
    !added ||
    typeof added !== 'object' ||
    Array.isArray(added) ||
    !Object.values(added).every(names)
  )
    return null
  return {
    pinned: [...new Set(pinned)],
    hidden: [...new Set(hidden)],
    wide: [...new Set(wide)],
    log_scale: [...new Set(log_scale)],
    added,
  }
}

function comparable(layout: PanelLayout) {
  return JSON.stringify([
    layout.pinned,
    [...layout.hidden].sort(),
    [...layout.wide].sort(),
    [...layout.log_scale].sort(),
    Object.entries(layout.added).sort(([a], [b]) => (a < b ? -1 : 1)),
  ])
}

export function snapshotLayout(
  source: Extract<PanelSource, { kind: 'artifact' | 'collection' }>,
  copies: (LayoutCopy | undefined)[],
) {
  const first = copies[0]
  const layout = first?.layout ?? automatic
  if (source.kind === 'artifact') return { ...source, layout }
  if (first?.group_id && copies.every((copy) => copy?.group_id === first.group_id)) {
    const newest = copies.reduce<LayoutCopy>(
      (latest, copy) =>
        copy && (copy.group_layout_ms ?? 0) > (latest.group_layout_ms ?? 0) ? copy : latest,
      first,
    )
    return {
      kind: 'group',
      id: first.group_id,
      name: newest.group_name || first.group_id,
      layout: newest.group_layout ?? automatic,
    }
  }
  const base = comparable(layout)
  const same = copies.every((copy) => comparable(copy?.layout ?? automatic) === base)
  return { ...source, layout: same ? layout : automatic }
}
