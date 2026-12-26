import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ITerms } from '@/lib/api/api.interfaces'

const getTerms = vi.hoisted(() => vi.fn())

vi.mock('@/lib/api', () => ({ api: { getTerms } }))

import { useTermsStore } from '../terms'

const TERMS: ITerms = {
  version: '2026-12-06',
  terms_url: 'https://example.com/terms',
  privacy_policy_url: 'https://example.com/privacy',
}

describe('terms store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('loads the Terms once for all callers', async () => {
    getTerms.mockResolvedValue(TERMS)
    const store = useTermsStore()

    await Promise.all([store.loadTerms(), store.loadTerms()])
    await store.loadTerms()

    expect(store.terms).toEqual(TERMS)
    expect(getTerms).toHaveBeenCalledOnce()
  })

  it('keeps no Terms when none are set up', async () => {
    getTerms.mockResolvedValue(null)
    const store = useTermsStore()

    await store.loadTerms()

    expect(store.terms).toBeNull()
    expect(store.status).toBe('loaded')
  })

  it('tells a load in progress from a finished one', async () => {
    let finish = (_terms: ITerms) => {}
    getTerms.mockReturnValue(
      new Promise<ITerms>((resolve) => {
        finish = resolve
      }),
    )
    const store = useTermsStore()
    expect(store.status).toBe('idle')

    const request = store.loadTerms()
    expect(store.status).toBe('loading')

    finish(TERMS)
    await request
    expect(store.status).toBe('loaded')
  })

  it('tells a failed load from Terms that are not set up', async () => {
    getTerms.mockRejectedValueOnce(new Error('Network unavailable')).mockResolvedValue(null)
    const store = useTermsStore()

    await store.loadTerms()
    expect([store.terms, store.status]).toEqual([null, 'failed'])

    await store.loadTerms()
    expect([store.terms, store.status]).toEqual([null, 'loaded'])
  })

  it('keeps the result of a reload when the request before it fails later', async () => {
    let failFirst = (_error: Error) => {}
    getTerms
      .mockReturnValueOnce(
        new Promise((_resolve, reject) => {
          failFirst = reject
        }),
      )
      .mockResolvedValue(TERMS)
    const store = useTermsStore()
    const first = store.loadTerms()

    await store.reloadTerms()
    failFirst(new Error('Network unavailable'))
    await first
    await store.loadTerms()

    expect([store.terms, store.status]).toEqual([TERMS, 'loaded'])
    expect(getTerms).toHaveBeenCalledTimes(2)
  })

  it('keeps the result of a reload when the request before it answers later', async () => {
    const next = { ...TERMS, version: '2027-03-01' }
    let answerFirst = (_terms: ITerms) => {}
    getTerms
      .mockReturnValueOnce(
        new Promise<ITerms>((resolve) => {
          answerFirst = resolve
        }),
      )
      .mockResolvedValue(next)
    const store = useTermsStore()
    const first = store.loadTerms()

    await store.reloadTerms()
    answerFirst(TERMS)
    await first

    expect([store.terms, store.status]).toEqual([next, 'loaded'])
  })

  it('tries again after a failed load', async () => {
    getTerms.mockRejectedValueOnce(new Error('Network unavailable')).mockResolvedValue(TERMS)
    const store = useTermsStore()

    await store.loadTerms()
    expect(store.terms).toBeNull()
    await store.loadTerms()

    expect(store.terms).toEqual(TERMS)
    expect(getTerms).toHaveBeenCalledTimes(2)
  })

  it('reloads the Terms on demand', async () => {
    const next = { ...TERMS, version: '2027-03-01' }
    getTerms.mockResolvedValueOnce(TERMS).mockResolvedValue(next)
    const store = useTermsStore()

    await store.loadTerms()
    await store.reloadTerms()

    expect(store.terms).toEqual(next)
  })
})
