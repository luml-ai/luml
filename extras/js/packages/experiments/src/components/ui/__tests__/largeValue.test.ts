import { expect, it } from 'vitest'
import { previewText } from '../largeValue'

it('cuts a preview at 2,000 characters, one earlier before a surrogate pair', () => {
  expect(previewText('a'.repeat(2_000))).toBe('a'.repeat(2_000))
  expect(previewText('a'.repeat(2_001))).toBe('a'.repeat(2_000))
  expect(previewText('a'.repeat(1_998) + '😀😀')).toBe('a'.repeat(1_998) + '😀')
  expect(previewText('a'.repeat(1_999) + '😀😀')).toBe('a'.repeat(1_999))
})
