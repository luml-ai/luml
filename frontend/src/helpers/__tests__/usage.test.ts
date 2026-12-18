import { describe, expect, it } from 'vitest'

import { usageRing } from '../usage'

describe('usageRing', () => {
  it('keeps the default colour below 80% of the limit', () => {
    expect(usageRing(0, 5)).toEqual({ progress: 0, color: undefined })
    expect(usageRing(7, 10)).toEqual({ progress: 70, color: undefined })
  })

  it('turns yellow from 80% of the limit', () => {
    expect(usageRing(4, 5)).toEqual({ progress: 80, color: 'var(--p-yellow-500)' })
    expect(usageRing(9, 10)).toEqual({ progress: 90, color: 'var(--p-yellow-500)' })
  })

  it('turns orange at the limit', () => {
    expect(usageRing(5, 5)).toEqual({ progress: 100, color: 'var(--p-orange-500)' })
  })

  it('stays a full orange ring above the limit', () => {
    expect(usageRing(8, 5)).toEqual({ progress: 100, color: 'var(--p-orange-500)' })
  })

  it('treats a zero limit as no usage', () => {
    expect(usageRing(0, 0)).toEqual({ progress: 0, color: undefined })
  })
})
