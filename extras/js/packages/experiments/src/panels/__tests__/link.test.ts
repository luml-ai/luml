import { describe, expect, it } from 'vitest'
import { automatic } from '../layout'
import { makeLayoutLink, readLayoutLink } from '../link'

const href = 'https://app.example/compare?artifact=a&artifact=b'
const names = Array.from({ length: 10 }, (_, i) => 'train/' + i).concat('accuracy/Δ', '__proto__')

describe('links to panel layouts', () => {
  it('round trips bitsets, pin order and metric pairs by sorted name', async () => {
    const layout = {
      pinned: ['accuracy/Δ', 'train/0'],
      hidden: ['train/2', 'train/8'],
      wide: ['train/0', 'accuracy/Δ'],
      log_scale: ['train/3', 'train/9'],
      added: { ['__proto__']: ['train/9', 'train/6'], 'train/0': ['accuracy/Δ'] },
    }
    const url = new URL((await makeLayoutLink(href + '#old', names, layout))!)
    expect(url.href.split('#')[0]).toBe(href)
    expect(url.hash).toMatch(/^#layout=[a-zA-Z0-9_-]+$/)
    const restored = await readLayoutLink(url.hash, [...names].reverse())
    // Bitsets preserve membership. Only the pins have an explicit order.
    expect(restored).toEqual({ ...layout, wide: [...layout.wide].sort() })
  })

  it('omits absent metrics and rejects different names and corrupt links', async () => {
    const layout = { ...automatic, hidden: ['absent'], added: { 'train/2': ['absent'] } }
    const url = new URL((await makeLayoutLink(href, names, layout))!)
    expect(await readLayoutLink(url.hash, names)).toEqual(automatic)
    expect(await readLayoutLink(url.hash, names.slice(1))).toBeNull()
    expect(await readLayoutLink(url.hash, ['other', ...names.slice(1)])).toBeNull()
    expect(await readLayoutLink(url.hash.slice(0, -3), names)).toBeNull()
    expect(await readLayoutLink('#layout=*!', names)).toBeNull()
  })

  it('compresses large sets and limits the entire address to 2000 characters', async () => {
    const many = Array.from({ length: 30000 }, (_, i) => 'panel/' + i)
    const layout = { ...automatic, wide: many }
    const link = (await makeLayoutLink(href, many, layout))!
    expect((await readLayoutLink(new URL(link).hash, many))?.wide).toHaveLength(many.length)
    const exact = href + 'x'.repeat(2000 - link.length)
    expect(await makeLayoutLink(exact, many, layout)).toHaveLength(2000)
    expect(await makeLayoutLink(exact + 'x', many, layout)).toBeNull()
    expect(await makeLayoutLink(href, many, { ...automatic, pinned: many })).toBeNull()
  })
})
