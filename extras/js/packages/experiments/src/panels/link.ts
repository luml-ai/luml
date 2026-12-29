import type { PanelLayout } from './layout'

const PREFIX = '#layout='
const MAX_LENGTH = 2000
const flags = ['hidden', 'wide', 'log_scale'] as const

// FNV-1a over the sorted, unambiguously delimited names.
function checksum(names: string[]) {
  let hash = 0x811c9dc5
  for (const byte of new TextEncoder().encode(JSON.stringify(names))) {
    hash = Math.imul(hash ^ byte, 0x01000193)
  }
  return hash >>> 0
}

async function transform(
  bytes: Uint8Array<ArrayBuffer>,
  stream: CompressionStream | DecompressionStream,
) {
  const body = new Response(bytes).body!.pipeThrough(stream)
  return new Uint8Array(await new Response(body).arrayBuffer())
}

export async function makeLayoutLink(href: string, names: string[], layout: PanelLayout) {
  const sorted = [...new Set(names)].sort()
  const ids = new Map(sorted.map((name, index) => [name, index]))
  const pinned = layout.pinned.map((name) => ids.get(name)).filter((id) => id !== undefined)
  const pairs: number[] = []
  for (const [source, targets] of Object.entries(layout.added)) {
    const from = ids.get(source)
    if (from === undefined) continue
    for (const target of targets) {
      const to = ids.get(target)
      if (to !== undefined) pairs.push(from, to)
    }
  }

  // Three bitsets followed by big-endian uint32s for the checksum, pin count,
  // ordered pin indices and a sequence of (chart, metric) pairs.
  const stride = Math.ceil(sorted.length / 8)
  const bytes = new Uint8Array(3 * stride + 4 * (2 + pinned.length + pairs.length))
  flags.forEach((field, row) => {
    for (const name of layout[field]) {
      const id = ids.get(name)
      if (id === undefined) continue
      const offset = row * stride + (id >> 3)
      bytes[offset] = bytes[offset]! | (1 << (id % 8))
    }
  })
  const data = new DataView(bytes.buffer, 3 * stride)
  const numbers = [checksum(sorted), pinned.length, ...pinned, ...pairs]
  numbers.forEach((id, i) => data.setUint32(i * 4, id))

  const packed = await transform(bytes, new CompressionStream('deflate'))
  if (packed.length > MAX_LENGTH) return null
  const base64 = btoa(String.fromCharCode(...packed))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
  const url = new URL(href)
  url.hash = PREFIX + base64
  return url.href.length <= MAX_LENGTH ? url.href : null
}

export async function readLayoutLink(hash: string, names: string[]): Promise<PanelLayout | null> {
  if (!hash.startsWith(PREFIX) || hash.length > MAX_LENGTH) return null
  try {
    const encoded = hash.slice(PREFIX.length).replace(/-/g, '+').replace(/_/g, '/')
    const packed = Uint8Array.from(atob(encoded), (c) => c.charCodeAt(0))
    const bytes = await transform(packed, new DecompressionStream('deflate'))
    const sorted = [...new Set(names)].sort()
    const stride = Math.ceil(sorted.length / 8)
    const data = new DataView(bytes.buffer, 3 * stride)
    if (data.getUint32(0) !== checksum(sorted)) return null
    const count = data.getUint32(4)
    if (count > sorted.length || (data.byteLength - 8 - count * 4) % 8 !== 0) return null

    function nameAt(offset: number) {
      const name = sorted[data.getUint32(offset)]
      if (name === undefined) throw new RangeError('Invalid panel index')
      return name
    }
    const pinned = Array.from({ length: count }, (_, i) => nameAt(8 + i * 4))
    const added = new Map<string, string[]>()
    for (let offset = 8 + count * 4; offset < data.byteLength; offset += 8) {
      const name = nameAt(offset)
      if (!added.has(name)) added.set(name, [])
      added.get(name)!.push(nameAt(offset + 4))
    }
    const layout: PanelLayout = {
      pinned,
      added: Object.fromEntries(added),
      hidden: [],
      wide: [],
      log_scale: [],
    }
    flags.forEach((field, row) => {
      layout[field] = sorted.filter((_, id) => bytes[row * stride + (id >> 3)]! & (1 << (id % 8)))
    })
    return layout
  } catch {
    return null
  }
}
