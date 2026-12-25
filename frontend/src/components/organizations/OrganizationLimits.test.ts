import { describe, expect, it } from 'vitest'
import { defineComponent, h } from 'vue'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { installExtensions, type AppExtension } from '@/extensions'
import type { OrganizationDetails, OrganizationLimitUsage } from '@/lib/api/api.interfaces'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationLimits from './OrganizationLimits.vue'

const Action = defineComponent({
  props: { organizationId: { type: String, required: true } },
  setup: (props) => () => h('button', { class: 'action' }, `Action for ${props.organizationId}`),
})

const details = { id: 'org-1' } as OrganizationDetails

const [members, orbits, satellites, artifacts] = [
  { name: 'members', label: 'users limit per organization', used: 1, limit: 3 },
  { name: 'orbits', label: 'orbits limit per organization', used: 0, limit: 1 },
  { name: 'satellites', label: 'satellites limit per organization', used: 0, limit: 2 },
  { name: 'artifacts', label: 'artifacts limit per organization', used: 0, limit: 50 },
] satisfies OrganizationLimitUsage[]

function mountLimits(extensions: AppExtension[], rows = [members, orbits, satellites, artifacts]) {
  const router = createRouter({ history: createMemoryHistory(), routes: [] })
  const pinia = createPinia()
  setActivePinia(pinia)
  useOrganizationStore().organizationDetails = details
  return mount(OrganizationLimits, {
    props: { rows },
    global: {
      plugins: [pinia, { install: (app) => installExtensions(app, router, pinia, extensions) }],
      stubs: { UiCircleProgress: true },
    },
  })
}

describe('OrganizationLimits', () => {
  it('renders the limits without header actions when no extension adds any', () => {
    const wrapper = mountLimits([])
    expect(wrapper.get('.limits-title').text()).toBe('Monitor usage limits')
    expect(wrapper.get('.limits-header').element.children).toHaveLength(1)
  })

  it('shows a limit of 9,999,999 or more as unlimited', () => {
    const wrapper = mountLimits(
      [],
      [
        { ...members, limit: 9_999_999 },
        { ...orbits, used: 4, limit: 9_999_999 },
        satellites,
        artifacts,
      ],
    )
    expect(wrapper.findAll('.item-values').map((item) => item.text())).toEqual([
      '1/Unlimited',
      '4/Unlimited',
      '0/2',
      '0/50',
    ])
  })

  it('renders an extension action in the header for the shown organization', () => {
    const wrapper = mountLimits([{ outlets: { 'organization-limits-actions': Action } }])
    expect(wrapper.get('.limits-header .action').text()).toBe('Action for org-1')
  })
})
