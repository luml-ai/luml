import { getRetryAfterSeconds } from './helpers'

export function startPolling(load: (first: boolean) => Promise<unknown>, interval: number) {
  let stopped = false
  let timer: ReturnType<typeof setTimeout> | undefined

  const run = async (first: boolean) => {
    let delay = interval
    try {
      await load(first)
    } catch (error) {
      delay = Math.max(interval, (getRetryAfterSeconds(error) ?? 0) * 1000)
    }
    if (!stopped) timer = setTimeout(() => run(false), delay)
  }

  void run(true)

  return () => {
    stopped = true
    clearTimeout(timer)
  }
}
