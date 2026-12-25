import { afterEach, describe, expect, it, vi } from 'vitest'
import { automatic } from '../layout'
import { openView, saveView } from '../storage'

const key = 'luml.experiments.view.artifact.a'
const view = { folded: ['traces'], layout: { ...automatic, pinned: ['train/loss'] } }
const empty = { folded: [], layout: null }

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
})

describe('panel view storage', () => {
  it('only creates a record after an edit and can remove a layout without losing folds', () => {
    expect(openView(key)).toEqual(empty)
    expect(localStorage.getItem(key)).toBeNull()
    expect(saveView(key, 'a', view)).toEqual([])
    sessionStorage.clear()
    expect(openView(key)).toEqual(view)
    saveView(key, 'a', { ...view, layout: null })
    expect(openView(key)).toEqual({ ...view, layout: null })
    saveView(key, 'a', empty)
    expect(localStorage.getItem(key)).toBeNull()
    localStorage.setItem(key, 'invalid')
    expect(openView(key)).toEqual(empty)
  })

  it('evicts the least recently opened of 100, protecting the active entry and tab', () => {
    let time = Date.now()
    vi.spyOn(Date, 'now').mockImplementation(() => ++time)
    for (let i = 0; i < 100; i++) saveView(key + i, 'run' + i, view)
    sessionStorage.clear()
    openView(key + 1)
    localStorage.setItem('unrelated', 'keep me')
    expect(saveView(key + 0, 'run0', view)).toEqual([])
    expect(saveView(key, 'a', view)).toEqual([
      {
        severity: 'info',
        summary: 'Older layouts cleared',
        detail: 'To make room, saved layouts were cleared for: run2.',
      },
    ])
    expect(openView(key + 2)).toEqual(empty)
    expect(openView(key + 1)).toEqual(view)
    expect(localStorage.length).toBe(101)
    expect(localStorage.getItem('unrelated')).toBe('keep me')
  })

  it('evicts entries opened in another session before older ones opened here', () => {
    saveView(key, 'a', view)
    for (let i = 1; i < 100; i++) saveView(key + i, 'run' + i, view)
    sessionStorage.removeItem(key + 99)
    saveView(key + 100, 'new', view)
    expect(openView(key + 99)).toEqual(empty)
    expect(openView(key)).toEqual(view)
  })

  it('counts UTF-8 bytes and summarizes more than three evictions', () => {
    let time = Date.now()
    vi.spyOn(Date, 'now').mockImplementation(() => ++time)
    const large = { ...view, folded: ['€'.repeat(33000)] }
    for (let i = 0; i < 5; i++) saveView(key + i, 'run' + i, view)
    for (let i = 5; i < 15; i++) saveView(key + i, 'run' + i, large)
    expect(saveView(key, 'a', large)[0]?.detail).toBe(
      'To make room, saved layouts were cleared for: run0, run1, run2 and 3 more.',
    )
    expect(openView(key)).toEqual(large)
    expect(localStorage.length).toBe(10)
  })

  it('keeps oversized changes in the tab without disturbing the persistent record', () => {
    saveView(key, 'a', view)
    const huge = { ...view, folded: ['€'.repeat(35000)] }
    expect(saveView(key, 'a', huge)[0]?.detail).toBe(
      'This layout could not be saved in this browser.',
    )
    expect(openView(key)).toEqual(huge)
    sessionStorage.clear()
    expect(openView(key)).toEqual(view)
  })

  it('keeps changes in memory if both storage APIs are blocked', () => {
    vi.stubGlobal('localStorage', undefined)
    vi.stubGlobal('sessionStorage', undefined)
    expect(saveView(key + 'blocked', 'a', view)[0]?.severity).toBe('warn')
    expect(openView(key + 'blocked')).toEqual(view)
  })
})
