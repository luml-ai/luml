import { vi } from 'vitest'

export function mockVirtualLayout(viewport: number): void {
  for (const prop of ['clientHeight', 'clientWidth'] as const) {
    vi.spyOn(HTMLElement.prototype, prop, 'get').mockReturnValue(viewport)
  }
}
