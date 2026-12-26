import { fromCSV } from 'arquero'
import { describe, expect, it } from 'vitest'
import {
  convertObjectToCsvBlob,
  getErrorDetail,
  getErrorMessage,
  getRateLimitMessage,
  getRetryAfterSeconds,
  getSizeText,
} from './helpers'

describe('getSizeText', () => {
  it.each([
    [0, '0.00 B'],
    [999, '999.00 B'],
    [1000, '1.00 KB'],
    [999994, '999.99 KB'],
    [999995, '1.00 MB'],
    [999999, '1.00 MB'],
    [1000000, '1.00 MB'],
    [250000000, '250.00 MB'],
    [999999999, '1.00 GB'],
    [1000000000, '1.00 GB'],
    [1700000000, '1.70 GB'],
    [100000000000, '100.00 GB'],
    [999999999999, '1.00 TB'],
    [1500000000000, '1.50 TB'],
    [5000000000000, '5.00 TB'],
    [2000000000000000, '2000.00 TB'],
  ])('formats %i bytes as %s', (size, expected) => {
    expect(getSizeText(size)).toBe(expected)
  })
})

describe('getErrorDetail', () => {
  it('returns a string detail as is', () => {
    expect(getErrorDetail('Collection not found')).toBe('Collection not found')
  })

  it('formats a FastAPI validation error list with field names', () => {
    expect(
      getErrorDetail([
        {
          type: 'string_too_long',
          loc: ['body', 'description'],
          msg: 'String should have at most 1000 characters',
        },
        {
          type: 'string_too_long',
          loc: ['body', 'tags', 0],
          msg: 'String should have at most 64 characters',
        },
      ]),
    ).toBe(
      'description should have at most 1000 characters; tags.0 should have at most 64 characters',
    )
  })

  it('names the missing field', () => {
    expect(getErrorDetail([{ loc: ['body', 'name'], msg: 'Field required' }])).toBe(
      'name is required',
    )
  })

  it('prefixes a custom message that does not mention the field', () => {
    expect(
      getErrorDetail([
        { loc: ['body', 'tags'], msg: 'Value error, duplicate tags are not allowed' },
      ]),
    ).toBe('tags: duplicate tags are not allowed')
  })

  it('keeps only the message when the error is not tied to a field', () => {
    expect(getErrorDetail([{ loc: ['body'], msg: 'Field required' }])).toBe('Field required')
  })

  it('reads the message of an object detail', () => {
    expect(getErrorDetail({ message: 'Quota exceeded' })).toBe('Quota exceeded')
  })

  it.each([undefined, null, '', [], [{ loc: ['body', 'name'] }], { code: 1 }])(
    'returns undefined for %j',
    (detail) => {
      expect(getErrorDetail(detail)).toBeUndefined()
    },
  )
})

describe('getErrorMessage', () => {
  const tooManyRequests = (headers: Record<string, unknown>) => ({
    message: 'Request failed with status code 429',
    response: { status: 429, headers, data: { detail: 'Too many authentication attempts' } },
  })

  it('never renders a validation error list as [object Object]', () => {
    const error = {
      message: 'Request failed with status code 422',
      response: {
        data: { detail: [{ loc: ['body', 'name'], msg: 'Value error, name must not be empty' }] },
      },
    }

    expect(getErrorMessage(error)).toBe('name must not be empty')
  })

  it('falls back to the error message and then to the default', () => {
    expect(getErrorMessage({ message: 'Network Error' })).toBe('Network Error')
    expect(getErrorMessage({}, 'Failed to update collection')).toBe('Failed to update collection')
  })

  it.each([
    ['1', 'Too many requests. Try again in 1 second.'],
    ['40', 'Too many requests. Try again in 40 seconds.'],
    ['59', 'Too many requests. Try again in 59 seconds.'],
    ['60', 'Too many requests. Try again in 1 minute.'],
    ['61', 'Too many requests. Try again in 2 minutes.'],
    ['2400', 'Too many requests. Try again in 40 minutes.'],
    ['3600', 'Too many requests. Try again in 60 minutes.'],
  ])('shows the wait for a 429 with Retry-After %s', (retryAfter, expected) => {
    expect(getErrorMessage(tooManyRequests({ 'retry-after': retryAfter }), 'Fallback')).toBe(
      expected,
    )
  })

  it.each([
    ['missing', {}],
    ['empty', { 'retry-after': '' }],
    ['an HTTP date', { 'retry-after': 'Wed, 21 Oct 2026 07:28:00 GMT' }],
    ['negative', { 'retry-after': '-30' }],
    ['fractional', { 'retry-after': '1.5' }],
  ])('asks to try again later when Retry-After is %s', (_, headers) => {
    expect(getErrorMessage(tooManyRequests(headers), 'Fallback')).toBe(
      'Too many requests. Try again later.',
    )
  })

  it('asks to try again later for a 429 without headers', () => {
    expect(getErrorMessage({ response: { status: 429 } })).toBe(
      'Too many requests. Try again later.',
    )
  })
})

describe('getRateLimitMessage', () => {
  it('gives the wait for a 429', () => {
    const error = {
      message: 'Request failed with status code 429',
      response: { status: 429, headers: { 'retry-after': '2400' }, data: { detail: 'Slow down' } },
    }

    expect(getRateLimitMessage(error)).toBe('Too many requests. Try again in 40 minutes.')
  })

  it.each([
    [
      'a server error',
      { message: 'Request failed with status code 500', response: { status: 500, headers: {} } },
    ],
    ['a network error', { message: 'Network Error' }],
    ['a thrown string', 'Orbit not found'],
    ['nothing', undefined],
  ])('leaves the text of the caller for %s', (_, error) => {
    expect(getRateLimitMessage(error) ?? 'Failed to load tracks').toBe('Failed to load tracks')
  })
})

describe('getRetryAfterSeconds', () => {
  const tooManyRequests = (headers: Record<string, unknown>) => ({
    message: 'Request failed with status code 429',
    response: { status: 429, headers, data: { detail: 'Too many requests' } },
  })

  it('reads the wait of a 429 in seconds', () => {
    expect(getRetryAfterSeconds(tooManyRequests({ 'retry-after': '30' }))).toBe(30)
    expect(getRetryAfterSeconds(tooManyRequests({ 'retry-after': ' 2400 ' }))).toBe(2400)
  })

  it.each([
    ['missing', {}],
    ['empty', { 'retry-after': '' }],
    ['an HTTP date', { 'retry-after': 'Wed, 21 Oct 2026 07:28:00 GMT' }],
    ['negative', { 'retry-after': '-30' }],
    ['fractional', { 'retry-after': '1.5' }],
  ])('knows no wait when Retry-After is %s', (_, headers) => {
    expect(getRetryAfterSeconds(tooManyRequests(headers))).toBeUndefined()
  })

  it.each([
    [
      'a server error with Retry-After',
      { response: { status: 503, headers: { 'retry-after': '30' } } },
    ],
    ['a network error', { message: 'Network Error' }],
    ['nothing', undefined],
  ])('knows no wait for %s', (_, error) => {
    expect(getRetryAfterSeconds(error)).toBeUndefined()
  })
})

const readBlob = (blob: Blob): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.onerror = () => reject(reader.error)
    reader.readAsText(blob)
  })

describe('convertObjectToCsvBlob', () => {
  it('preserves generated values containing commas when parsed as CSV', async () => {
    const blob = convertObjectToCsvBlob({
      feature: ['first', 'second'],
      prediction: ['Yes, approved', 'No'],
    })

    expect(fromCSV(await readBlob(blob)).objects()).toEqual([
      { feature: 'first', prediction: 'Yes, approved' },
      { feature: 'second', prediction: 'No' },
    ])
  })

  it('escapes quotes and line breaks in headers and values', async () => {
    const blob = convertObjectToCsvBlob({ 'feature,name': ['He said "yes"\nthen left'] })

    expect(fromCSV(await readBlob(blob)).objects()).toEqual([
      { 'feature,name': 'He said "yes"\nthen left' },
    ])
  })

  it('keeps missing values in their columns', async () => {
    const blob = convertObjectToCsvBlob({ feature: ['first', 'second'], prediction: ['Yes'] })

    expect(fromCSV(await readBlob(blob)).objects()).toEqual([
      { feature: 'first', prediction: 'Yes' },
      { feature: 'second', prediction: null },
    ])
  })
})
