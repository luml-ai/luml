import { mount } from '@vue/test-utils'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { nextTick, reactive } from 'vue'
import { createMemoryHistory, createRouter, type RouteRecordRaw } from 'vue-router'
import appRouter from '@/router'
import { sidebarRegistryKey, type SidebarEntry } from '@/extensions'
import LayoutSidebar from '../LayoutSidebar.vue'

const ORG = '0199c50e-57ac-7823-b010-d5473e5eead1'
const ORBIT = '0199c8cf-4d35-783b-9f81-cb3cec788074'

const route = reactive({
  name: 'home' as string,
  query: {} as Record<string, string>,
  meta: {} as Record<string, unknown>,
  matched: [] as { name?: string | symbol }[],
})
const organizationStore = reactive({ currentOrganization: null as { id: string } | null })
const orbitsStore = reactive({ currentOrbitId: null as string | null })
const authStore = reactive({ isAuth: false })

vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('vue-router')>()),
  useRoute: () => route,
}))
vi.mock('@/router/middlewares', () => ({ installMiddlewares: vi.fn() }))
vi.mock('@/pages/HomePage.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organizationStore }))
vi.mock('@/stores/orbits', () => ({ useOrbitsStore: () => orbitsStore }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => authStore }))
vi.mock('@/stores/theme', () => ({
  useThemeStore: () => ({ getCurrentTheme: 'light', changeTheme: vi.fn() }),
}))
vi.mock('@/hooks/useLayout', () => ({ useLayout: () => ({ headerSizes: { height: 0 } }) }))
vi.mock('@/lib/github/GitHubService', () => ({
  GitHubService: { getStarsCount: vi.fn().mockResolvedValue(0) },
}))
vi.mock('@/lib/analytics/AnalyticsService', () => ({
  AnalyticsService: { track: vi.fn() },
  AnalyticsTrackKeysEnum: {},
}))

function mountSidebar(entries: SidebarEntry[] = []) {
  return mount(LayoutSidebar, {
    global: {
      provide: { [sidebarRegistryKey as symbol]: entries },
      directives: {
        tooltip: (el: HTMLElement, { value }: { value: string | null }) => {
          if (value) el.dataset.tooltip = value
        },
      },
      stubs: {
        RouterLink: {
          props: ['to'],
          template: '<a class="menu-link" :data-to="JSON.stringify(to)"><slot /></a>',
        },
        UiThemeToggle: true,
        DButton: true,
      },
    },
  })
}

function flowLink(wrapper: ReturnType<typeof mountSidebar>) {
  const link = wrapper.findAll('a.menu-link').find((a) => a.text() === 'Flow')
  if (!link) throw new Error('Flow entry not found')
  return link
}

describe('LayoutSidebar Flow entry', () => {
  beforeEach(() => {
    route.name = 'home'
    route.query = {}
    route.meta = {}
    route.matched = []
    organizationStore.currentOrganization = null
    orbitsStore.currentOrbitId = null
  })

  it('opens the Flow page of the current orbit', () => {
    organizationStore.currentOrganization = { id: ORG }
    orbitsStore.currentOrbitId = ORBIT

    const link = flowLink(mountSidebar())

    expect(JSON.parse(link.attributes('data-to')!)).toEqual({
      name: 'orbit-flow',
      params: { organizationId: ORG, id: ORBIT },
    })
  })

  it('sends a user without an orbit to the Flow tab of the setup page', () => {
    const link = flowLink(mountSidebar())

    expect(JSON.parse(link.attributes('data-to')!)).toEqual({
      name: 'setup',
      query: { tab: 'flow' },
    })
  })

  it('is active on the Flow page', () => {
    organizationStore.currentOrganization = { id: ORG }
    orbitsStore.currentOrbitId = ORBIT
    route.name = 'orbit-flow'

    expect(flowLink(mountSidebar()).classes()).toContain('active')
  })

  it('is not active on another orbit page', () => {
    organizationStore.currentOrganization = { id: ORG }
    orbitsStore.currentOrbitId = ORBIT
    route.name = 'orbit-satellites'

    expect(flowLink(mountSidebar()).classes()).not.toContain('active')
  })

  it('is active on the Flow tab of the setup page', () => {
    route.name = 'setup'
    route.query = { tab: 'flow' }

    expect(flowLink(mountSidebar()).classes()).toContain('active')
  })
})

const Icon = { template: '<svg />' }
const orbitEntry: SidebarEntry = {
  id: 'board',
  label: 'Board',
  icon: Icon,
  section: 'apps',
  route: 'orbit-board',
  orbit: true,
}

describe('LayoutSidebar extension entries', () => {
  const labels = (wrapper: ReturnType<typeof mountSidebar>) =>
    wrapper.findAll('.menu-link').map((link) => link.text())

  beforeEach(() => {
    route.name = 'home'
    route.query = {}
    route.meta = {}
    route.matched = []
    organizationStore.currentOrganization = { id: ORG }
    orbitsStore.currentOrbitId = ORBIT
    authStore.isAuth = true
  })

  it('adds an orbit entry after the section items with the current orbit params', () => {
    const wrapper = mountSidebar([orbitEntry])
    const link = wrapper.findAll('a.menu-link').find((a) => a.text() === 'Board')!

    expect(labels(wrapper).slice(4, 6)).toEqual(['Flow', 'Board'])
    expect(JSON.parse(link.attributes('data-to')!)).toEqual({
      name: 'orbit-board',
      params: { organizationId: ORG, id: ORBIT },
    })
  })

  it('disables an orbit entry when no orbit is open', () => {
    orbitsStore.currentOrbitId = null
    const wrapper = mountSidebar([orbitEntry])

    const item = wrapper.findAll('.menu-link.disabled').map((link) => link.text())
    expect(item).toEqual(['Board'])
  })

  it.each([
    [true, 'Open an orbit first'],
    [false, 'Sign in to use Board'],
  ] as const)('explains a disabled orbit entry when signed in is %s', (isAuth, tooltip) => {
    authStore.isAuth = isAuth
    orbitsStore.currentOrbitId = null
    const wrapper = mountSidebar([orbitEntry])

    expect(wrapper.get('.menu-link.disabled').attributes('data-tooltip')).toBe(tooltip)
  })

  it('links a plain entry by route name', () => {
    const wrapper = mountSidebar([{ ...orbitEntry, orbit: false, section: 'core' }])
    const link = wrapper.findAll('a.menu-link').find((a) => a.text() === 'Board')!

    expect(JSON.parse(link.attributes('data-to')!)).toEqual({ name: 'orbit-board' })
    expect(labels(wrapper).indexOf('Board')).toBe(4)
  })

  it.each([
    [undefined, true, true],
    [undefined, false, true],
    ['signed-in', true, true],
    ['signed-in', false, false],
    ['signed-out', true, false],
    ['signed-out', false, true],
  ] as const)('with auth %s and signed in %s shows the entry: %s', (auth, isAuth, shown) => {
    authStore.isAuth = isAuth
    const wrapper = mountSidebar([{ ...orbitEntry, auth }])

    expect(labels(wrapper).includes('Board')).toBe(shown)
  })

  it('selects the entry on its route and only it', () => {
    route.name = 'orbit-board'
    route.matched = [{ name: 'orbit' }, { name: 'orbit-board' }]
    const wrapper = mountSidebar([orbitEntry])

    expect(wrapper.findAll('a.active').map((link) => link.text())).toEqual(['Board'])
  })
})

describe('LayoutSidebar GitHub entry', () => {
  it('links to the luml repository', () => {
    const link = mountSidebar().get('a.menu-link--github')

    expect(link.attributes('href')).toBe('https://github.com/luml-ai/luml')
  })

  it('draws the GitHub icon', () => {
    const paths = mountSidebar().get('a.menu-link--github svg.icon').findAll('path')

    expect(paths.map((path) => path.attributes('d')?.startsWith('M'))).toEqual([true, true])
  })
})

// use the production route tree without loading page components or authentication
function testRoutes(routes: readonly RouteRecordRaw[]): RouteRecordRaw[] {
  return routes.map((route) => ({
    ...route,
    ...(route.component ? { component: { template: '<router-view />' } } : {}),
    ...(route.children ? { children: testRoutes(route.children) } : {}),
  })) as RouteRecordRaw[]
}

const orbitPath = `/organization/${ORG}/orbit/${ORBIT}`
const collectionPath = `${orbitPath}/collection/${ORG}`
const artifactPath = `${collectionPath}/artifacts/${ORBIT}`

const sidebarPages = [
  ['/express-tasks', 'Express tasks'],
  ['/express-tasks/classification', 'Express tasks'],
  ['/express-tasks/regression', 'Express tasks'],
  ['/express-tasks/forecasting', 'Express tasks'],
  ['/express-tasks/runtime', 'Express tasks'],
  ['/express-tasks/prompt-fusion', 'Express tasks'],
  ['/express-tasks/prompt-fusion/edit', 'Express tasks'],
  ['/express-tasks/notebooks', 'Express tasks'],
  [orbitPath, 'Registry'],
  [`${orbitPath}/tracks`, 'Registry'],
  [`${orbitPath}/tracks/${ORG}`, 'Registry'],
  [collectionPath, 'Registry'],
  [`${collectionPath}/compare`, 'Registry'],
  [artifactPath, 'Registry'],
  ...['data', 'card', 'experiment-snapshot', 'attachments', 'lineage'].map((tab) => [
    `${artifactPath}/${tab}`,
    'Registry',
  ]),
  [`${orbitPath}/deployments`, 'Deployments'],
  [`${orbitPath}/secrets`, 'Deployments'],
  [`${orbitPath}/deployments/${ORG}/schema`, 'Deployments'],
  [`${orbitPath}/deployments/${ORG}/monitoring`, 'Deployments'],
  [`${orbitPath}/satellites`, 'Satellites'],
  [`${orbitPath}/flow`, 'Flow'],
]

describe('LayoutSidebar subpage selection', () => {
  beforeEach(() => {
    organizationStore.currentOrganization = { id: ORG }
    orbitsStore.currentOrbitId = ORBIT
    route.name = 'home'
    route.query = {}
    route.meta = {}
    route.matched = []
  })

  it.each(sidebarPages)('selects the parent on a direct visit to %s', (path, label) => {
    Object.assign(route, appRouter.resolve(path))
    const wrapper = mountSidebar()

    expect(wrapper.findAll('a.active').map((link) => link.text())).toEqual([label])
    wrapper.unmount()
  })

  it('removes the local Prisma routes and sidebar entry', () => {
    expect(appRouter.getRoutes().some(({ path }) => path.startsWith('/prisma'))).toBe(false)
    expect(
      mountSidebar()
        .findAll('a')
        .map((link) => link.text()),
    ).not.toContain('Prisma')
  })

  it('updates the selection when navigating and going back and forward', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: testRoutes(appRouter.options.routes),
    })
    const removeHook = router.afterEach((to) => Object.assign(route, to))
    await router.push('/express-tasks/classification')
    const wrapper = mountSidebar()
    const selected = () => wrapper.findAll('a.active').map((link) => link.text())
    const travel = async (direction: 'back' | 'forward') => {
      await new Promise<void>((resolve) => {
        const remove = router.afterEach(() => {
          remove()
          resolve()
        })
        router[direction]()
      })
      await nextTick()
    }

    expect(selected()).toEqual(['Express tasks'])
    await router.push(`${artifactPath}/data`)
    expect(selected()).toEqual(['Registry'])
    await router.push(`${orbitPath}/flow`)
    expect(selected()).toEqual(['Flow'])
    await travel('back')
    expect(selected()).toEqual(['Registry'])
    await travel('back')
    expect(selected()).toEqual(['Express tasks'])
    await travel('forward')
    expect(selected()).toEqual(['Registry'])
    removeHook()
    wrapper.unmount()
  })

  it.each(['/', '/sign-in', '/unknown-page', `/organization/${ORG}`])(
    'does not select an unrelated section at %s',
    (path) => {
      Object.assign(route, appRouter.resolve(path))
      const wrapper = mountSidebar()

      expect(wrapper.findAll('a.active')).toHaveLength(0)
      wrapper.unmount()
    },
  )

  it.each([
    ['registry', 'Registry'],
    ['deployments', 'Deployments'],
    ['satellites', 'Satellites'],
    ['flow', 'Flow'],
  ])('preserves the %s setup tab selection', (tab, label) => {
    Object.assign(route, appRouter.resolve({ name: 'setup', query: { tab } }))
    const wrapper = mountSidebar()

    expect(wrapper.findAll('a.active').map((link) => link.text())).toEqual([label])
    wrapper.unmount()
  })
})
