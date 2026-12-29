import { LuiServices } from '@luml/lui'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, nextTick, type Component } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { installExtensions, type AppExtension } from '@/extensions'
import { api } from '@/lib/api'
import type { Organization, OrganizationDetails, OwnershipTransfer } from '@/lib/api/api.interfaces'
import { useOrganizationStore } from '@/stores/organization'
import ModelUpload from '@/components/model-upload/ModelUpload.vue'
import OrganizationBucketCreator from './registry/OrganizationBucketCreator.vue'
import OrganizationDelete from './OrganizationDelete.vue'
import OrganizationInfo from './OrganizationInfo.vue'
import OrganizationInviteManager from './OrganizationInviteManager.vue'
import OrganizationMembers from './OrganizationMembers.vue'
import OrganizationTransferOwnership from './OrganizationTransferOwnership.vue'
import OrganizationUserSettings from './OrganizationUserSettings.vue'

vi.mock('@/stores/user', () => ({ useUserStore: () => ({ getUserId: 'user-owner' }) }))
vi.mock('@/stores/orbits', () => ({
  useOrbitsStore: () => ({ orbitsList: [], loadOrbitsList: vi.fn(), reset: vi.fn() }),
}))
vi.mock('@/hooks/useArtifactUpload', async () => {
  const { ref } = await import('vue')
  return { useArtifactUpload: () => ({ upload: vi.fn(), progress: ref(null) }) }
})
vi.mock('@/hooks/useArtifactsTags', () => ({
  useArtifactsTags: () => ({ loadTags: vi.fn(), getTagsByQuery: () => [] }),
}))
vi.mock('@luml/lui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@luml/lui')>()),
  useToast: () => ({ add: vi.fn() }),
  useConfirm: () => ({ require: vi.fn() }),
}))

const REASON = 'The organization is read-only'

const organization = { id: 'organization-1', name: 'Acme', role: 'owner' } as Organization
const otherOrganization = { id: 'organization-2', name: 'Other', role: 'owner' } as Organization

function member(id: string, role: string) {
  return {
    id: `member-${id}`,
    organization_id: organization.id,
    role,
    user: { id: `user-${id}`, full_name: id, email: `${id}@example.com`, photo: null },
    created_at: new Date('2026-01-01'),
    updated_at: null,
  }
}

const details = {
  id: organization.id,
  name: organization.name,
  members: [member('owner', 'owner'), member('plain', 'member')],
  invites: [
    {
      id: 'invite-1',
      email: 'invited@example.com',
      role: 'member',
      organization_id: organization.id,
      invited_by_user: { full_name: 'owner' },
      created_at: new Date('2026-01-02'),
    },
  ],
  members_limit: 10,
  total_members: 2,
} as unknown as OrganizationDetails

const transferRequest: OwnershipTransfer = {
  id: 'transfer-1',
  organization_id: organization.id,
  organization_name: organization.name,
  recipient_email: 'plain@example.com',
  sender_email: 'owner@example.com',
  status: 'pending',
  created_at: '2026-01-03T00:00:00Z',
  expires_at: '2099-01-01T00:00:00Z',
}

const DialogStub = defineComponent({
  props: { visible: Boolean },
  template: '<div v-if="visible"><slot name="header" /><slot /><slot name="footer" /></div>',
})

const tooltip = (el: HTMLElement, binding: { value?: string | null }) => {
  if (binding.value) el.setAttribute('data-tooltip', binding.value)
  else el.removeAttribute('data-tooltip')
}

function markedReadOnly(organizationId: string): AppExtension {
  return {
    install: (_app, _router, pinia) =>
      useOrganizationStore(pinia).setReadOnly(organizationId, REASON),
  }
}

const mounted: VueWrapper[] = []

async function mountInOrganization(
  component: Component,
  extensions: AppExtension[],
  props: Record<string, unknown> = {},
) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useOrganizationStore()
  store.availableOrganizations = [organization, otherOrganization]
  store.setCurrentOrganizationId(organization.id)
  store.organizationDetails = details
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', name: 'home', component: { render: () => null } }],
  })
  const wrapper = mount(component, {
    props,
    global: {
      plugins: [
        LuiServices,
        pinia,
        { install: (app) => installExtensions(app, router, pinia, extensions) },
        router,
      ],
      directives: { tooltip },
      stubs: { LuiDialog: DialogStub, LuiSelect: true, OrganizationBucketDialog: true },
    },
  })
  mounted.push(wrapper)
  await flushPromises()
  return { wrapper, store }
}

function button(wrapper: VueWrapper, label: string) {
  const found = wrapper.findAll('button').find((item) => item.text() === label)
  if (!found) throw new Error(`No button ${label}`)
  return found
}

const guardedActions = [
  {
    action: 'creating a bucket',
    component: OrganizationBucketCreator,
    find: (wrapper: VueWrapper) => button(wrapper, 'New bucket'),
  },
  {
    action: 'inviting a member',
    component: OrganizationMembers,
    find: (wrapper: VueWrapper) => button(wrapper, 'Invite member'),
  },
  {
    action: 'uploading a model',
    component: ModelUpload,
    props: { visible: true, modelBlob: new Blob(['model']), fileName: 'model.luml' },
    find: (wrapper: VueWrapper) => button(wrapper, 'Upload'),
  },
]

describe('organization marked read-only by an extension', () => {
  afterEach(() => {
    mounted.splice(0).forEach((wrapper) => wrapper.unmount())
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it.each(guardedActions)(
    'disables $action with the reason',
    async ({ component, props, find }) => {
      const { wrapper } = await mountInOrganization(
        component,
        [markedReadOnly(organization.id)],
        props,
      )

      expect(find(wrapper).attributes()).toHaveProperty('disabled')
      expect(find(wrapper).attributes('data-tooltip')).toBe(REASON)
    },
  )

  it.each(guardedActions)(
    'enables $action again when the extension clears the mark',
    async ({ component, props, find }) => {
      const { wrapper, store } = await mountInOrganization(
        component,
        [markedReadOnly(organization.id)],
        props,
      )

      store.clearReadOnly(organization.id)
      await nextTick()

      expect(find(wrapper).attributes()).not.toHaveProperty('disabled')
      expect(find(wrapper).attributes('data-tooltip')).not.toBe(REASON)
    },
  )

  it.each([
    { case: 'no extension is registered', extensions: [] },
    {
      case: 'an extension marks another organization',
      extensions: [markedReadOnly(otherOrganization.id)],
    },
  ])('leaves every action enabled when $case', async ({ extensions }) => {
    for (const { component, props, find } of guardedActions) {
      const { wrapper } = await mountInOrganization(component, extensions, props)

      expect(find(wrapper).attributes()).not.toHaveProperty('disabled')
      expect(find(wrapper).attributes('data-tooltip')).toBeUndefined()
    }
  })

  it('keeps editing the organization enabled', async () => {
    const { wrapper } = await mountInOrganization(OrganizationInfo, [
      markedReadOnly(organization.id),
    ])

    const edit = wrapper.get('button.edit-button')
    expect(edit.attributes()).not.toHaveProperty('disabled')
    expect(edit.attributes('data-tooltip')).toBeUndefined()
  })

  it('keeps deleting the organization enabled', async () => {
    const { wrapper } = await mountInOrganization(OrganizationDelete, [
      markedReadOnly(organization.id),
    ])

    const remove = button(wrapper, 'Delete organization')
    expect(remove.attributes()).not.toHaveProperty('disabled')
    expect(remove.attributes('data-tooltip')).toBeUndefined()
  })

  it.each([
    { action: 'requesting an ownership transfer', pending: null, label: 'Transfer ownership' },
    {
      action: 'cancelling an ownership transfer request',
      pending: transferRequest,
      label: 'Cancel transfer request',
    },
  ])('keeps $action enabled', async ({ pending, label }) => {
    vi.spyOn(api, 'getPendingOwnershipTransfer').mockResolvedValue(pending)
    const { wrapper } = await mountInOrganization(OrganizationTransferOwnership, [
      markedReadOnly(organization.id),
    ])

    const action = button(wrapper, label)
    expect(action.attributes()).not.toHaveProperty('disabled')
    expect(action.attributes('data-tooltip')).toBeUndefined()
  })

  it('keeps changing roles, removing members and cancelling invitations enabled', async () => {
    const { wrapper } = await mountInOrganization(OrganizationMembers, [
      markedReadOnly(organization.id),
    ])

    await wrapper.getComponent(OrganizationUserSettings).get('button').trigger('click')
    await button(wrapper, 'Manage invites').trigger('click')

    const allowed = [
      button(wrapper, 'Save changes'),
      button(wrapper, 'Delete user'),
      wrapper.getComponent(OrganizationInviteManager).get('.buttons button'),
    ]
    for (const action of allowed) {
      expect(action.attributes()).not.toHaveProperty('disabled')
      expect(action.attributes('data-tooltip')).toBeUndefined()
    }
  })
})
