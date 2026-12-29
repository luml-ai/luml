import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import MDateRangeForm from '@/components/filters/MDateRangeForm.vue'

const now = new Date(2026, 6, 27, 10, 30, 45)

enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.setSystemTime(now)
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    },
  )
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function day(number: number): HTMLElement {
  const button = document.querySelector<HTMLElement>(`[aria-label*="July ${number}, 2026"]`)
  if (!button) throw new Error(`Missing July ${number}`)
  return button
}

it('opens the end calendar with the new lower bound and applies whole local days', async () => {
  const form = mount(MDateRangeForm, {
    attachTo: document.body,
    props: { start: null, end: null },
  })
  const apply = form.get('.apply-button')
  expect(apply.attributes('disabled')).toBeDefined()
  await form.get('[aria-label="From date"] button').trigger('click')
  await vi.waitFor(() => expect(day(28).getAttribute('aria-disabled')).toBe('true'))
  day(22).click()
  await vi.waitFor(() => {
    expect(day(21).getAttribute('aria-disabled')).toBe('true')
    expect(document.activeElement).toBe(day(27))
  })
  expect(form.get('[aria-label="To date"] button').attributes('aria-expanded')).toBe('true')
  expect(day(22).classList.contains('in-range')).toBe(true)
  day(24).click()
  await flushPromises()
  await apply.trigger('click')
  expect(form.emitted('apply')).toEqual([
    [{ start: new Date(2026, 6, 22), end: new Date(2026, 6, 24, 23, 59, 59, 999) }],
  ])

  await form.get('[aria-label="From date"] button').trigger('click')
  await vi.waitFor(() => expect(day(22).classList.contains('range-start')).toBe(true))
  expect(day(23).classList.contains('in-range')).toBe(true)
  expect(day(24).classList.contains('range-end')).toBe(true)
  day(25).click()
  await flushPromises()
  expect(apply.attributes('disabled')).toBeDefined()
})

it('cannot apply the previous end date while the typed day precedes the start', async () => {
  const form = mount(MDateRangeForm, {
    attachTo: document.body,
    props: { start: '2026-07-22T12:15:00', end: '2026-07-22T13:15:00' },
  })
  const apply = form.get('.apply-button')
  const end = form.get('[aria-label="To date"] [aria-label*="day"]')
  await end.trigger('keydown', { key: 'ArrowDown' })
  expect(apply.attributes('disabled')).toBeDefined()
  await apply.trigger('click')
  expect(form.emitted('apply')).toBeUndefined()
  await end.trigger('keydown', { key: 'ArrowUp' })
  await apply.trigger('click')
  expect(form.emitted('apply')).toEqual([
    [{ start: new Date(2026, 6, 22, 12, 15), end: new Date(2026, 6, 22, 13, 15, 59, 999) }],
  ])
})

it('rejects reversed times and applies edited minutes inclusively', async () => {
  const form = mount(MDateRangeForm, {
    attachTo: document.body,
    props: { start: '2026-07-24T12:15:00', end: '2026-07-24T12:14:00' },
  })
  const apply = form.get('.apply-button')
  expect(form.get('[role="status"]').text()).toBe('End must be later than start')
  expect(apply.attributes('disabled')).toBeDefined()
  const minute = form.get('[aria-label="To time"] [aria-label*="minute"]')
  await minute.trigger('keydown', { key: 'ArrowUp' })
  await apply.trigger('click')
  expect(form.emitted('apply')).toEqual([
    [{ start: new Date(2026, 6, 24, 12, 15), end: new Date(2026, 6, 24, 12, 15, 59, 999) }],
  ])
})

it('warns when clamping a period to the retained data', async () => {
  const form = mount(MDateRangeForm, {
    props: { start: '2026-06-27T01:00:00', end: '2026-07-27T21:00:00' },
  })
  expect(form.get('[role="status"]').text()).toContain('oldest retained data')
  await form.get('.apply-button').trigger('click')
  const oldest = new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000)
  expect(form.emitted('apply')).toEqual([[{ start: oldest, end: now }]])
})

it('rejects a period entirely beyond the retention window', async () => {
  const form = mount(MDateRangeForm, {
    props: { start: '2026-07-27T11:00:00', end: '2026-07-27T12:00:00' },
  })
  expect(form.get('[role="status"]').text()).toBe('Pick a period within the last 30 days')
  const apply = form.get('.apply-button')
  expect(apply.attributes('disabled')).toBeDefined()
  await apply.trigger('click')
  expect(form.emitted('apply')).toBeUndefined()
})
