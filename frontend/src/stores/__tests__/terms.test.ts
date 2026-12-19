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
