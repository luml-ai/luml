export const UNLIMITED_LIMIT = 9_999_999

export function formatLimit(limit: number): string {
  return limit >= UNLIMITED_LIMIT ? 'Unlimited' : `${limit}`
}
