import { autoUpdate, computePosition, flip, offset, shift } from '@floating-ui/dom'
import type { ObjectDirective } from 'vue'

type TooltipValue =
  | string
  | { value: string; showDelay?: number; disabled?: boolean }
  | null
  | undefined
const targets = new WeakMap<HTMLElement, { update(value: TooltipValue): void; dispose(): void }>()
let nextId = 0

export const vTooltip: ObjectDirective<HTMLElement, TooltipValue> = {
  mounted(target, { value, modifiers }) {
    const placement = modifiers.top
      ? 'top'
      : modifiers.bottom
        ? 'bottom'
        : modifiers.left
          ? 'left'
          : 'right'
    const listeners = new AbortController()
    const { signal } = listeners
    let tooltip: HTMLDivElement | undefined
    let timer: number | undefined
    let stop: (() => void) | undefined
    let active = false

    function hide(): void {
      active = false
      window.clearTimeout(timer)
      document.removeEventListener('keydown', escape)
      if (!tooltip) return
      stop?.()
      const ids = target
        .getAttribute('aria-describedby')
        ?.split(/\s+/)
        .filter((id) => id !== tooltip?.id)
      if (ids?.length) target.setAttribute('aria-describedby', ids.join(' '))
      else target.removeAttribute('aria-describedby')
      tooltip.remove()
      tooltip = undefined
    }

    function escape(event: KeyboardEvent): void {
      if (event.key === 'Escape') hide()
    }

    function show(): void {
      active = true
      const options = typeof value === 'string' ? { value } : value
      window.clearTimeout(timer)
      if (!options?.value || options.disabled) {
        hide()
        return
      }
      if (tooltip) {
        tooltip.textContent = options.value
        return
      }
      document.addEventListener('keydown', escape)
      timer = window.setTimeout(() => {
        const tip = document.createElement('div')
        tooltip = tip
        tip.setAttribute('role', 'tooltip')
        tip.className = 'lui-tooltip'
        tip.id = 'lui-tooltip-' + ++nextId
        tip.textContent = options.value
        document.body.append(tip)
        const previous = target.getAttribute('aria-describedby')
        target.setAttribute('aria-describedby', previous ? previous + ' ' + tip.id : tip.id)
        stop = autoUpdate(target, tip, async () => {
          const { x, y } = await computePosition(target, tip, {
            placement,
            strategy: 'fixed',
            middleware: [offset(6), flip(), shift({ padding: 4 })],
          })
          tip.style.left = x + 'px'
          tip.style.top = y + 'px'
        })
      }, options.showDelay ?? 0)
    }

    target.addEventListener('mouseenter', show, { signal })
    target.addEventListener('focus', show, { signal })
    for (const event of ['mouseleave', 'blur', 'click'])
      target.addEventListener(event, hide, { signal })
    targets.set(target, {
      update(next): void {
        value = next
        if (active) show()
      },
      dispose(): void {
        hide()
        listeners.abort()
      },
    })
  },
  updated(target, { value, oldValue }) {
    if (value !== oldValue) targets.get(target)?.update(value)
  },
  beforeUnmount(target) {
    targets.get(target)?.dispose()
    targets.delete(target)
  },
}
