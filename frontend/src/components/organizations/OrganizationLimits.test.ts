import { describe, expect, it } from 'vitest'
import { defineComponent, h } from 'vue'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { installExtensions, type AppExtension } from '@/extensions'
import type { OrganizationDetails } from '@/lib/api/api.interfaces'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationLimits from './OrganizationLimits.vue'

const Action = defineComponent({
  props: { organizationId: { type: String, required: true } },
  setup: (props) => () => h('button', { class: 'action' }, `Action for ${props.organizationId}`),
})

const details = {
  id: 'org-1',
  members: [{ id: 'owner' }],
  invites: [],
  members_limit: 3,
  orbits_limit: 1,
  total_orbits: 0,
  satellites_limit: 2,
  total_satellites: 0,
  artifacts_limit: 50,
  total_artifacts: 0,
} as unknown as OrganizationDetails

function mountLimits(extensions: AppExtension[], organization = details) {
  const router = createRouter({ history: createMemoryHistory(), routes: [] })
  const pinia = createPinia()
  setActivePinia(pinia)
  useOrganizationStore().organizationDetails = organization
  return mount(OrganizationLimits, {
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
    const wrapper = mountLimits([], {
      ...details,
      members_limit: 9_999_999,
      orbits_limit: 9_999_999,
      total_orbits: 4,
    } as OrganizationDetails)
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
