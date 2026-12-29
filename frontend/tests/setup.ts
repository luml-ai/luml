import { vi, beforeEach } from 'vitest'

if (typeof HTMLElement !== 'undefined' && !HTMLElement.prototype.scrollIntoView) {
  HTMLElement.prototype.scrollIntoView = () => {}
}

beforeEach(() => {
  vi.clearAllMocks()
})
