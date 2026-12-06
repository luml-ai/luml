import { cleanup, fireEvent, render, screen, within } from '@testing-library/vue'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { initPrimeVue } from '@/lib/primevue'
import OrganizationScene from '@/stories/organization/OrganizationScene.vue'
import type { OrganizationScene as SceneOptions } from '@/stories/organization/fixtures'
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

function renderScene(scene: SceneOptions): void {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', name: 'home', component: { render: () => null } }],
  })
  render(OrganizationScene, {
    props: { scene },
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
  renderScene(story.args!.scene!)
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
  renderScene(PlanLight.args!.scene!)
  await fireEvent.click(await screen.findByRole('button', { name: /Account/ }))
  const profile = await screen.findByRole('dialog', { name: 'Account' })
  expect(profile.textContent).toContain('maya@acme.dev')
  expect(screen.queryByRole('button', { name: /Delete account/i })).toBeNull()
  expect(request).not.toHaveBeenCalled()
  expect(fetch).not.toHaveBeenCalled()
})

it('removes a preview agent from the Members roster after deletion from its profile', async () => {
  const request = vi.spyOn(XMLHttpRequest.prototype, 'send').mockImplementation(() => {})
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  renderScene({ plan: 'light' })
  await fireEvent.click(await screen.findByRole('link', { name: 'Orbie' }))
  await fireEvent.click(await screen.findByRole('button', { name: 'Delete agent' }))
  const remove = await screen.findByRole('dialog', { name: 'Delete Orbie?' })
  await fireEvent.click(within(remove).getByRole('button', { name: 'Delete' }))
  await screen.findByText('No agents yet.')
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Add agent' }).disabled).toBe(false)
  expect(request).not.toHaveBeenCalled()
  expect(fetch).not.toHaveBeenCalled()
})
