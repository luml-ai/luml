import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, reactive } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { installExtensions, type AppExtension } from '@/extensions'
import DefaultTemplate from './DefaultTemplate.vue'

const organizationStore = reactive({
  currentOrganization: null as { id: string; role: string } | null,
})

vi.mock('@/stores/organization', () => ({ useOrganizationStore: () => organizationStore }))
vi.mock('@/stores/plug', () => ({ usePlugStore: () => ({ visible: false, close: vi.fn() }) }))
vi.mock('@/hooks/useLayout', async () => {
  const { ref } = await import('vue')
  return {
    useLayout: () => ({
      headerSizes: ref({ width: 0, height: 0 }),
      sidebarSizes: ref({ width: 0, height: 0 }),
    }),
  }
})
vi.mock('@/components/layout/LayoutHeader.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/layout/LayoutSidebar.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/layout/LayoutFooter.vue', () => ({ default: { render: () => null } }))

const Banner = defineComponent({
  props: { organizationId: { type: String, required: true } },
  setup: (props) => () => h('div', { class: 'banner' }, `banner ${props.organizationId}`),
})

const bannerExtension: AppExtension = { outlets: { 'organization-banner': Banner } }

function mountTemplate(extensions: AppExtension[]) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: { render: () => null } }],
  })
  return mount(DefaultTemplate, {
    slots: { default: () => h('section', { class: 'content' }, 'page') },
    global: {
      plugins: [
        router,
        { install: (app) => installExtensions(app, router, createPinia(), extensions) },
      ],
    },
  })
}

describe('DefaultTemplate organization banner', () => {
  beforeEach(() => {
    organizationStore.currentOrganization = null
  })

  it('renders the banner above the page with the current organization id', () => {
    organizationStore.currentOrganization = { id: 'organization-a', role: 'owner' }
    const wrapper = mountTemplate([bannerExtension])
    const children = Array.from(wrapper.get('main').element.children)
    expect(children.map((child) => child.className)).toEqual(['banner', 'content'])
    expect(wrapper.get('.banner').text()).toBe('banner organization-a')
  })

  it('renders the banner for a plain member', () => {
    organizationStore.currentOrganization = { id: 'organization-a', role: 'member' }
    const wrapper = mountTemplate([bannerExtension])
    expect(wrapper.get('.banner').text()).toBe('banner organization-a')
  })

  it('follows a switch of the current organization', async () => {
    organizationStore.currentOrganization = { id: 'organization-a', role: 'admin' }
    const wrapper = mountTemplate([bannerExtension])
    organizationStore.currentOrganization = { id: 'organization-b', role: 'admin' }
    await nextTick()
    expect(wrapper.get('.banner').text()).toBe('banner organization-b')
  })

  it('renders no banner without a current organization', () => {
    const wrapper = mountTemplate([bannerExtension])
    expect(wrapper.find('.banner').exists()).toBe(false)
    expect(wrapper.get('main').element.children).toHaveLength(1)
  })

  it('leaves the page alone when no banner is registered', () => {
    organizationStore.currentOrganization = { id: 'organization-a', role: 'owner' }
    const wrapper = mountTemplate([])
    const children = Array.from(wrapper.get('main').element.children)
    expect(children.map((child) => child.className)).toEqual(['content'])
  })
})
