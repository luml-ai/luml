import { vTooltip } from '@luml/lui'

function skipUnlessOverflowing(event: Event) {
  const el = event.currentTarget as HTMLElement
  if (el.scrollWidth <= el.clientWidth) event.stopImmediatePropagation()
}

export const overflowTooltip: typeof vTooltip = {
  ...vTooltip,
  beforeMount(el) {
    el.addEventListener('mouseenter', skipUnlessOverflowing, true)
  },
  unmounted(el) {
    el.removeEventListener('mouseenter', skipUnlessOverflowing, true)
  },
}
