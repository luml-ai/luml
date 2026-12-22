import { describe, expect, it } from 'vitest'
import { TarHandler } from '../TarHandler'

function tarOf(files: Record<string, unknown>): ArrayBuffer {
  const encoder = new TextEncoder()
  const blocks: Uint8Array[] = []
  for (const [name, content] of Object.entries(files)) {
    const data = encoder.encode(JSON.stringify(content))
    const header = new Uint8Array(512)
    header.set(encoder.encode(name), 0)
    header.set(encoder.encode(data.length.toString(8).padStart(11, '0')), 124)
    header[156] = 0x30
    blocks.push(header)
    const body = new Uint8Array(Math.ceil(data.length / 512) * 512)
    body.set(data)
    blocks.push(body)
  }
  blocks.push(new Uint8Array(1024))
  const tar = new Uint8Array(blocks.reduce((total, block) => total + block.length, 0))
  let offset = 0
  for (const block of blocks) {
    tar.set(block, offset)
    offset += block.length
  }
  return tar.buffer
}

function addTag(tag: string) {
  return [{ op: 'add', path: '/producer_tags/-', value: tag }]
}

function manifestOf(files: Record<string, unknown>) {
  const handler = new TarHandler(tarOf(files))
  handler.scan()
  return handler.getManifest()
}

describe('TarHandler.getManifest', () => {
  it('applies manifest patches in filename order', () => {
    const manifest = manifestOf({
      'manifest.json': { producer_tags: ['a'] },
      'manifest-b.patch.json': addTag('c'),
      'manifest-a.patch.json': addTag('b'),
    })

    expect(manifest).toEqual({ producer_tags: ['a', 'b', 'c'] })
  })

  it('reads only the root manifest', () => {
    const manifest = manifestOf({
      'variant_artifacts/manifest.json': { producer_tags: ['nested'] },
      'manifest.json': { producer_tags: ['root'] },
    })

    expect(manifest).toEqual({ producer_tags: ['root'] })
  })

  it('rejects a patch with a forbidden op', () => {
    expect(() =>
      manifestOf({
        'manifest.json': { producer_tags: ['a'] },
        'manifest-a.patch.json': [{ op: 'remove', path: '/producer_tags/0' }],
      }),
    ).toThrow(/remove/)
  })

  it('fails without a root manifest', () => {
    expect(() => manifestOf({ 'meta.json': [] })).toThrow('Manifest not found')
  })
})
