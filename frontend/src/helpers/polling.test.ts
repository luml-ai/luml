import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { startPolling } from './polling'

const tooManyRequests = (headers: Record<string, unknown>) => ({
  message: 'Request failed with status code 429',
  response: { status: 429, headers, data: { detail: 'Too many requests' } },
})

describe('startPolling', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('loads at once and then once per interval', async () => {
    const load = vi.fn().mockResolvedValue(undefined)
    const stop = startPolling(load, 10_000)

    expect(load).toHaveBeenCalledExactlyOnceWith(true)
    await vi.advanceTimersByTimeAsync(9_999)
    expect(load).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(1)
    expect(load).toHaveBeenCalledTimes(2)
    expect(load).toHaveBeenLastCalledWith(false)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(load).toHaveBeenCalledTimes(3)
    stop()
  })

  it('sends nothing until Retry-After has passed after a 429 and then resumes', async () => {
    const load = vi
      .fn()
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(tooManyRequests({ 'retry-after': '45' }))
      .mockResolvedValue(undefined)
    const stop = startPolling(load, 10_000)

    await vi.advanceTimersByTimeAsync(10_000)
    expect(load).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(44_999)
    expect(load).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(load).toHaveBeenCalledTimes(3)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(load).toHaveBeenCalledTimes(4)
    stop()
  })

  it('waits for Retry-After when the first load is refused', async () => {
    const load = vi
      .fn()
      .mockRejectedValueOnce(tooManyRequests({ 'retry-after': '30' }))
      .mockResolvedValue(undefined)
    const stop = startPolling(load, 10_000)

    await vi.advanceTimersByTimeAsync(29_999)
    expect(load).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(1)
    expect(load).toHaveBeenCalledTimes(2)
    stop()
  })

  it.each([
    ['a 429 asking for less than the interval', tooManyRequests({ 'retry-after': '3' })],
    ['a 429 without Retry-After', tooManyRequests({})],
    ['a network error', { message: 'Network Error' }],
  ])('keeps the interval after %s', async (_, error) => {
    const load = vi.fn().mockRejectedValueOnce(error).mockResolvedValue(undefined)
    const stop = startPolling(load, 10_000)

    await vi.advanceTimersByTimeAsync(9_999)
    expect(load).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(1)
    expect(load).toHaveBeenCalledTimes(2)
    stop()
  })

  it('sends nothing once stopped between loads', async () => {
    const load = vi.fn().mockResolvedValue(undefined)
    const stop = startPolling(load, 10_000)
    await vi.advanceTimersByTimeAsync(0)

    stop()
    await vi.advanceTimersByTimeAsync(60_000)

    expect(load).toHaveBeenCalledOnce()
  })

  it('sends nothing once stopped while a load was pending', async () => {
    let finish!: () => void
    const load = vi.fn().mockReturnValue(
      new Promise<void>((resolve) => {
        finish = resolve
      }),
    )
    const stop = startPolling(load, 10_000)

    stop()
    finish()
    await vi.advanceTimersByTimeAsync(60_000)

    expect(load).toHaveBeenCalledOnce()
  })
})
