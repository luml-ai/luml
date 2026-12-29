import { autoUpdate, computePosition, flip, offset, shift } from '@floating-ui/dom'
import type { ObjectDirective } from 'vue'

type TooltipValue =
  | string
  | { value: string; showDelay?: number; disabled?: boolean }
  | null
  | undefined
const targets = new WeakMap<HTMLElement, { update(value: TooltipValue): void; dispose(): void }>()
let nextId = 0
let targetCount = 0
let navigating = false

export function clearTooltipNavigation(): void {
  navigating = false
}

// Scripted focus can inherit :focus-visible from the element that opened a dialog.
function trackNavigation(event: KeyboardEvent): void {
  navigating = ['Tab', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(
    event.key,
  )
  if (navigating) window.setTimeout(clearTooltipNavigation, 0)
}

export const vTooltip: ObjectDirective<HTMLElement, TooltipValue> = {
  mounted(target, { value, modifiers }) {
    if (++targetCount === 1) document.addEventListener('keydown', trackNavigation, true)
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
    let activatedAt = 0
    let hovered = false

    function hide(event?: Event): void {
      // The browser can dispatch a queued scroll after the pointer has already moved.
      if (event?.type === 'scroll' && event.timeStamp < activatedAt) return
      active = false
      window.clearTimeout(timer)
      document.removeEventListener('keydown', escape)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('pointerdown', hide, true)
      window.removeEventListener('click', hide, true)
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

    function show(event?: Event): void {
      if (event) activatedAt = event.timeStamp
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
      window.addEventListener('scroll', hide, true)
      window.addEventListener('pointerdown', hide, true)
      window.addEventListener('click', hide, true)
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

    // Removing a dialog can fire pointerenter on the trigger under a stationary pointer.
    target.addEventListener(
      'pointermove',
      (event) => {
        if (hovered || event.pointerType === 'touch' || event.buttons) return
        hovered = true
        show(event)
      },
      { signal },
    )
    target.addEventListener(
      'pointerleave',
      () => {
        hovered = false
        hide()
      },
      { signal },
    )
    target.addEventListener(
      'focus',
      (event) => {
        if (navigating) show(event)
      },
      { signal },
    )
    target.addEventListener('blur', hide, { signal })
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
    if (--targetCount === 0) document.removeEventListener('keydown', trackNavigation, true)
    targets.get(target)?.dispose()
    targets.delete(target)
  },
}
