import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import PrimeVue from 'primevue/config'
import { Settings } from '@lucide/vue'
import { installExtensions, type AppExtension } from '@/extensions'
import type { Organization } from '@/lib/api/api.interfaces'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationTab from './OrganizationTab.vue'
import OrganizationTabs from './OrganizationTabs.vue'

const Empty = defineComponent({ render: () => null })

const ExtraTab = defineComponent({
  props: { organizationId: { type: String, required: true } },
  setup: (props) => () =>
    props.organizationId === 'org-1'
      ? h(OrganizationTab, { label: 'Extra', routeName: 'organization-extra', icon: Settings })
      : null,
})

const extraRoute: AppExtension['routes'] = [
  {
    parent: 'organization',
    route: { path: 'extra', name: 'organization-extra', component: Empty },
  },
]

function createTestRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        path: '/organization/:id',
        name: 'organization',
        component: Empty,
        children: [
          { path: '', name: 'organization-members', component: Empty },
          { path: 'orbits-list', name: 'organization-orbits', component: Empty },
          { path: 'buckets', name: 'organization-buckets', component: Empty },
          { path: 'relays', name: 'organization-relays', component: Empty },
        ],
      },
    ],
  })
}

const mounted: VueWrapper[] = []

async function mountTabs(extensions: AppExtension[], organizationId = 'org-1') {
  const router = createTestRouter()
  const pinia = createPinia()
  setActivePinia(pinia)
  const organizationStore = useOrganizationStore()
  organizationStore.availableOrganizations = [
    { id: organizationId, name: 'Organization', role: 'owner' } as Organization,
  ]
  organizationStore.setCurrentOrganizationId(organizationId)
  await router.push(`/organization/${organizationId}`)
  const wrapper = mount(OrganizationTabs, {
    global: {
      plugins: [
        PrimeVue,
        pinia,
        { install: (app) => installExtensions(app, router, pinia, extensions) },
        router,
      ],
    },
  })
  mounted.push(wrapper)
  await flushPromises()
  return { wrapper, router }
}

function tabLabels(wrapper: Awaited<ReturnType<typeof mountTabs>>['wrapper']) {
  return wrapper.findAll('[data-pc-name="tab"]').map((tab) => tab.text())
}

describe('OrganizationTabs', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe = vi.fn()
        unobserve = vi.fn()
        disconnect = vi.fn()
      },
    )
  })

  afterEach(() => {
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
    vi.unstubAllGlobals()
  })

  it('renders the built-in tabs without extensions', async () => {
    const { wrapper } = await mountTabs([])
    expect(tabLabels(wrapper)).toEqual(['Members', 'Orbits', 'Buckets', 'Relays'])
  })

  it('renders an extension tab after the built-in tabs', async () => {
    const { wrapper } = await mountTabs([
      { routes: extraRoute, outlets: { 'organization-page-tabs': ExtraTab } },
    ])
    expect(tabLabels(wrapper)).toEqual(['Members', 'Orbits', 'Buckets', 'Relays', 'Extra'])
  })

  it('leaves the tab out when the extension decides not to show it', async () => {
    const { wrapper } = await mountTabs(
      [{ routes: extraRoute, outlets: { 'organization-page-tabs': ExtraTab } }],
      'org-2',
    )
    expect(tabLabels(wrapper)).toEqual(['Members', 'Orbits', 'Buckets', 'Relays'])
  })

  it('opens the extension child route of the current organization and marks its tab active', async () => {
    const { wrapper, router } = await mountTabs([
      { routes: extraRoute, outlets: { 'organization-page-tabs': ExtraTab } },
    ])
    const extraTab = () => wrapper.findAll('[data-pc-name="tab"]').at(4)
    expect(extraTab()?.attributes('data-p-active')).toBe('false')

    await extraTab()?.trigger('click')
    await flushPromises()

    expect(router.currentRoute.value.fullPath).toBe('/organization/org-1/extra')
    expect(router.currentRoute.value.matched.map((record) => record.name)).toEqual([
      'organization',
      'organization-extra',
    ])
    expect(extraTab()?.attributes('data-p-active')).toBe('true')
    expect(wrapper.findAll('[data-p-active="true"]')).toHaveLength(1)
  })
})
