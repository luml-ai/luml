import { cleanup, fireEvent, render, screen } from '@testing-library/vue'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { initPrimeVue } from '@/lib/primevue'
import MembersScene from '@/stories/organization/MembersScene.vue'
import { PlanLight, PlanPlus, PlanPro } from '@/stories/organization/Members.stories'

vi.mock('storybook/test', () => ({ spyOn: vi.spyOn }))

beforeEach(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function renderPlan(story: typeof PlanLight): void {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', name: 'home', component: { render: () => null } }],
  })
  render(MembersScene, {
    props: { scene: story.args?.scene ?? {} },
    global: {
      plugins: [createPinia(), router, initPrimeVue],
    },
  })
}

it.each([
  { story: PlanLight, membersFull: true },
  { story: PlanPlus, membersFull: true },
  { story: PlanPro, membersFull: false },
])('shows the available Members actions in $story.name', async ({ story, membersFull }) => {
  renderPlan(story)
  await screen.findByText('Orbie')
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Invite member' }).disabled).toBe(
    membersFull,
  )
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Add agent' }).disabled).toBe(true)
  expect(screen.queryByText('Danger zone')).toBeNull()
  expect(screen.queryByText('Transfer ownership')).toBeNull()
})

it('opens the preview owner account locally without exposing account deletion', async () => {
  const request = vi.spyOn(XMLHttpRequest.prototype, 'send').mockImplementation(() => {})
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  renderPlan(PlanLight)
  await fireEvent.click(await screen.findByRole('button', { name: /Account/ }))
  const profile = await screen.findByRole('dialog', { name: 'Account' })
  expect(profile.textContent).toContain('maya@acme.dev')
  expect(screen.queryByRole('button', { name: /Delete account/i })).toBeNull()
  expect(request).not.toHaveBeenCalled()
  expect(fetch).not.toHaveBeenCalled()
})
