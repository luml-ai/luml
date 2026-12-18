export type UsageRing = {
  progress: number
  color: string | undefined
}

export function usageRing(used: number, limit: number): UsageRing {
  const ratio = limit ? used / limit : 0
  return {
    progress: Math.min(ratio, 1) * 100,
    color: ratio >= 1 ? 'var(--p-orange-500)' : ratio >= 0.8 ? 'var(--p-yellow-500)' : undefined,
  }
}
