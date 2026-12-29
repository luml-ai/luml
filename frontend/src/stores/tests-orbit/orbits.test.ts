import { describe, it, expect, vi, beforeEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { api } from '@/lib/api'
import type {
  Orbit,
  OrbitDetails,
  CreateOrbitPayload,
  UpdateOrbitPayload,
  AddMemberToOrbitPayload,
  OrbitMember,
  IGetUserResponse,
  OrganizationDetails,
} from '@/lib/api/api.interfaces'
import { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import { PermissionEnum } from '@/lib/api/api.interfaces'

vi.mock('@/lib/api', () => ({
  api: {
    getOrganizationOrbits: vi.fn(),
    createOrbit: vi.fn(),
    updateOrbit: vi.fn(),
    deleteOrbit: vi.fn(),
    addMemberToOrbit: vi.fn(),
    getOrbitDetails: vi.fn(),
    deleteOrbitMember: vi.fn(),
    updateOrbitMember: vi.fn(),
  },
}))

const mockApi = vi.mocked(api)
const ORG_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'

const baseOrbit: Orbit = {
  id: '11111111-1111-1111-1111-111111111111',
  name: 'Default Orbit',
  organization_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
  total_members: 0,
  created_at: new Date(),
  updated_at: null,
  bucket_secret_id: '0',
  relay_id: null,
  total_collections: 0,
  role: OrbitRoleEnum.member,
  total_artifacts: 0,
  permissions: {
    orbit: PermissionEnum.read,
    orbit_user: [PermissionEnum.read],
    artifact: PermissionEnum.create,
    collection: PermissionEnum.create,
    track: PermissionEnum.create,
  },
}

const createMockOrbit = (id: string, overrides: Partial<Orbit> = {}): Orbit => ({
  ...baseOrbit,
  id,
  name: `Orbit ${id}`,
  ...overrides,
})

const createMockMember = (
  id: string,
  orbit_id: string,
  userId: string,
  role: OrbitRoleEnum,
): OrbitMember => ({
  id,
  orbit_id,
  role,
  user: {
    email: `user${userId}@example.test`,
    full_name: `User ${userId}`,
    disabled: false,
    id: userId,
    has_api_key: false,
  } as IGetUserResponse,
  created_at: new Date(),
  updated_at: null,
})

const createMockOrbitDetails = (id: string, overrides: Partial<OrbitDetails> = {}): OrbitDetails =>
  ({
    ...createMockOrbit(id),
    agents: [],
    members: overrides.members ?? [
      createMockMember(
        '22222222-2222-2222-2222-222222222222',
        id,
        '33333333-3333-3333-3333-333333333333',
        OrbitRoleEnum.member,
      ),
    ],
    ...overrides,
  }) as OrbitDetails

describe('OrbitsStore', () => {
  let store: ReturnType<typeof useOrbitsStore>

  beforeEach(() => {
    setActivePinia(createPinia())
    store = useOrbitsStore()
    vi.clearAllMocks()
  })

  describe('1 - initial state', () => {
    it('has empty list and null details', () => {
      expect(store.orbitsList).toEqual([])
      expect(store.currentOrbitId).toBeNull()
      expect(store.currentOrbit).toBeNull()
      expect(store.currentOrbitDetails).toBeNull()
      expect(store.isLoadingOrbitDetails).toBe(false)
      expect(store.hasCurrentOrbit).toBe(false)
      expect(store.getCurrentOrbitPermissions).toBeUndefined()
    })
  })

  describe('2 - loadOrbitsList', () => {
    it('loads orbits into state', async () => {
      const mockOrbits = [
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      ]
      mockApi.getOrganizationOrbits.mockResolvedValueOnce(mockOrbits)
      await store.loadOrbitsList(ORG_ID)
      expect(mockApi.getOrganizationOrbits).toHaveBeenCalledWith(ORG_ID)
      expect(store.orbitsList).toEqual(mockOrbits)
    })

    it('handles API error (rejects)', async () => {
      mockApi.getOrganizationOrbits.mockRejectedValueOnce(new Error('API error'))
      await expect(store.loadOrbitsList(ORG_ID)).rejects.toThrow('API error')
      expect(store.orbitsList).toEqual([])
    })
  })

  describe('3 - createOrbit', () => {
    it('adds new orbit to list', async () => {
      const newOrbit = createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0003', {
        name: 'New Orbit',
      })
      mockApi.createOrbit.mockResolvedValueOnce(newOrbit)
      store.orbitsList = [createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')]

      const payload: CreateOrbitPayload = {
        name: 'New Orbit',
        bucket_secret_id: '42',
        members: [],
        notify: false,
      }

      await store.createOrbit(ORG_ID, payload)
      expect(mockApi.createOrbit).toHaveBeenCalledWith(ORG_ID, payload)
      expect(store.orbitsList).toContainEqual(newOrbit)
    })

    it('does not add an orbit to the list if the API call fails', async () => {
      const initialOrbits = [createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')]
      store.orbitsList = [...initialOrbits]
      mockApi.createOrbit.mockRejectedValueOnce(new Error('Creation failed'))
      const payload: CreateOrbitPayload = {
        name: 'Failed Orbit',
        bucket_secret_id: '1',
        members: [],
        notify: false,
      }

      await expect(store.createOrbit(ORG_ID, payload)).rejects.toThrow('Creation failed')
      expect(store.orbitsList).toEqual(initialOrbits)
      expect(store.orbitsList).toHaveLength(1)
    })

    it('counts the new orbit in the organization totals', async () => {
      const organizationStore = useOrganizationStore()
      const existing = createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      organizationStore.organizationDetails = {
        orbits: [existing],
        total_orbits: 1,
      } as OrganizationDetails
      const newOrbit = createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002')
      mockApi.createOrbit.mockResolvedValueOnce(newOrbit)

      await store.createOrbit(ORG_ID, {
        name: 'New Orbit',
        bucket_secret_id: '42',
        members: [],
        notify: false,
      })

      expect(organizationStore.organizationDetails?.orbits).toEqual([existing, newOrbit])
      expect(organizationStore.organizationDetails?.total_orbits).toBe(2)
    })
  })

  describe('4 - updateOrbit', () => {
    it('updates orbit when id exists', async () => {
      store.orbitsList = [
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      ]

      const updated = createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001', {
        name: 'Updated Orbit',
        bucket_secret_id: '99',
      })
      mockApi.updateOrbit.mockResolvedValueOnce(updated)

      const payload: UpdateOrbitPayload = {
        id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        name: 'Updated Orbit',
        bucket_secret_id: '99',
      }

      await store.updateOrbit(ORG_ID, payload)
      expect(mockApi.updateOrbit).toHaveBeenCalledWith(ORG_ID, payload)
      expect(store.orbitsList[0]).toEqual(updated)
      expect(store.orbitsList[1]).toEqual(createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'))
    })

    it('keeps list unchanged when id not found', async () => {
      const original = [createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')]
      store.orbitsList = [...original]
      mockApi.updateOrbit.mockResolvedValueOnce(
        createMockOrbit('ffffffff-ffff-ffff-ffff-ffffffffffff'),
      )
      const payload: UpdateOrbitPayload = {
        id: 'ffffffff-ffff-ffff-ffff-ffffffffffff',
        name: 'Nope',
        bucket_secret_id: '0 ',
      }
      await store.updateOrbit(ORG_ID, payload)
      expect(store.orbitsList).toEqual(original)
    })

    it('does not update the orbit in the list if the API call fails', async () => {
      const initialOrbits = [
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001', { name: 'Original Name' }),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      ]
      store.orbitsList = [...initialOrbits]
      mockApi.updateOrbit.mockRejectedValueOnce(new Error('Update failed'))

      const payload: UpdateOrbitPayload = {
        id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        name: 'Attempted Update Name',
        bucket_secret_id: '99',
      }

      await expect(store.updateOrbit(ORG_ID, payload)).rejects.toThrow('Update failed')
      expect(store.orbitsList).toEqual(initialOrbits)
      expect(store.orbitsList[0].name).toBe('Original Name')
    })
  })

  describe('5 - deleteOrbit', () => {
    it('removes orbit from list', async () => {
      store.orbitsList = [
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0003'),
      ]
      mockApi.deleteOrbit.mockResolvedValueOnce({ detail: 'success' })
      await store.deleteOrbit(ORG_ID, 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002')
      expect(mockApi.deleteOrbit).toHaveBeenCalledWith(
        ORG_ID,
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002',
      )
      expect(store.orbitsList).toHaveLength(2)
      expect(
        store.orbitsList.find((o) => o.id === 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      ).toBeUndefined()
    })

    it('takes the deleted orbit out of the organization totals', async () => {
      const organizationStore = useOrganizationStore()
      const kept = createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      organizationStore.organizationDetails = {
        orbits: [kept, createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002')],
        total_orbits: 3,
      } as OrganizationDetails
      mockApi.deleteOrbit.mockResolvedValueOnce({ detail: 'success' })

      await store.deleteOrbit(ORG_ID, 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002')

      expect(organizationStore.organizationDetails?.orbits).toEqual([kept])
      expect(organizationStore.organizationDetails?.total_orbits).toBe(2)
    })

    it('resets current orbit when deleting the active one', async () => {
      store.orbitsList = [
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      ]
      mockApi.getOrbitDetails.mockResolvedValueOnce(
        createMockOrbitDetails('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      )
      store.setCurrentOrbitId('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002', ORG_ID)

      mockApi.deleteOrbit.mockResolvedValueOnce({ detail: 'success' })
      await store.deleteOrbit(ORG_ID, 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002')

      expect(store.currentOrbitId).toBeNull()
      expect(store.currentOrbitDetails).toBeNull()
      expect(store.orbitsList).toHaveLength(1)
    })

    it('does not reset current orbit when deleting a different one', async () => {
      store.orbitsList = [
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      ]
      mockApi.getOrbitDetails.mockResolvedValueOnce(
        createMockOrbitDetails('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'),
      )
      store.setCurrentOrbitId('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001', ORG_ID)

      mockApi.deleteOrbit.mockResolvedValueOnce({ detail: 'success' })
      await store.deleteOrbit(ORG_ID, 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002')

      expect(store.currentOrbitId).toBe('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      expect(store.orbitsList).toHaveLength(1)
    })

    it('does nothing if id not found', async () => {
      const original = [createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')]
      store.orbitsList = [...original]
      mockApi.deleteOrbit.mockResolvedValueOnce({ detail: 'success' })
      await store.deleteOrbit(ORG_ID, 'ffffffff-ffff-ffff-ffff-ffffffffffff')
      expect(store.orbitsList).toEqual(original)
    })

    it('does not remove the orbit from the list if the API call fails', async () => {
      const initialOrbits = [
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
        createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0003'),
      ]
      store.orbitsList = [...initialOrbits]
      mockApi.deleteOrbit.mockRejectedValueOnce(new Error('Deletion failed'))
      await expect(
        store.deleteOrbit(ORG_ID, 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'),
      ).rejects.toThrow('Deletion failed')
      expect(store.orbitsList).toEqual(initialOrbits)
      expect(store.orbitsList).toHaveLength(3)
    })
  })

  describe('6 - members', () => {
    it('addMemberToOrbit calls API and returns OrbitMember', async () => {
      const payload: AddMemberToOrbitPayload = {
        user_id: '33333333-3333-3333-3333-333333333333',
        orbit_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        role: OrbitRoleEnum.member,
      }

      const addedMember = createMockMember(
        '44444444-4444-4444-4444-444444444444',
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        '33333333-3333-3333-3333-333333333333',
        OrbitRoleEnum.member,
      )
      mockApi.addMemberToOrbit.mockResolvedValueOnce(addedMember)
      const result = await store.addMemberToOrbit(ORG_ID, payload)
      expect(mockApi.addMemberToOrbit).toHaveBeenCalledWith(ORG_ID, payload)
      expect(result).toEqual(addedMember)
    })

    it('getOrbitDetails returns details', async () => {
      const details = createMockOrbitDetails('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      mockApi.getOrbitDetails.mockResolvedValueOnce(details)
      const result = await store.getOrbitDetails(ORG_ID, 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      expect(mockApi.getOrbitDetails).toHaveBeenCalledWith(
        ORG_ID,
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
      )
      expect(result).toEqual(details)
    })

    it('deleteMember calls API', async () => {
      mockApi.deleteOrbitMember.mockResolvedValueOnce({ detail: 'success' })
      await store.deleteMember(
        ORG_ID,
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        '33333333-3333-3333-3333-333333333333',
      )
      expect(mockApi.deleteOrbitMember).toHaveBeenCalledWith(
        ORG_ID,
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        '33333333-3333-3333-3333-333333333333',
      )
    })

    it('updateMember calls API and returns OrbitMember', async () => {
      const data = { id: '33333333-3333-3333-3333-333333333333', role: OrbitRoleEnum.admin }
      const updatedMember = createMockMember(
        '33333333-3333-3333-3333-333333333333',
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        '33333333-3333-3333-3333-333333333333',
        OrbitRoleEnum.admin,
      )
      mockApi.updateOrbitMember.mockResolvedValueOnce(updatedMember)
      const result = await store.updateMember(ORG_ID, 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001', data)
      expect(mockApi.updateOrbitMember).toHaveBeenCalledWith(
        ORG_ID,
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001',
        data,
      )
      expect(result).toEqual(updatedMember)
    })
  })

  describe('7 - setCurrentOrbitId', () => {
    it('sets currentOrbitId and triggers loadOrbitDetails when orgId provided', async () => {
      const orbitId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'
      const details = createMockOrbitDetails(orbitId)
      mockApi.getOrbitDetails.mockResolvedValueOnce(details)

      store.orbitsList = [createMockOrbit(orbitId)]
      store.setCurrentOrbitId(orbitId, ORG_ID)

      expect(store.currentOrbitId).toBe(orbitId)
      expect(store.isLoadingOrbitDetails).toBe(true)
      expect(store.hasCurrentOrbit).toBe(true)
      await vi.waitFor(() => {
        expect(store.isLoadingOrbitDetails).toBe(false)
      })

      expect(mockApi.getOrbitDetails).toHaveBeenCalledWith(ORG_ID, orbitId)
      expect(store.currentOrbitDetails).toEqual(details)
    })

    it('sets currentOrbitId without loading when no orgId', () => {
      store.orbitsList = [createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')]
      store.setCurrentOrbitId('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')

      expect(store.currentOrbitId).toBe('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      expect(store.currentOrbitDetails).toBeNull()
      expect(mockApi.getOrbitDetails).not.toHaveBeenCalled()
    })

    it('sets null and clears state', () => {
      store.setCurrentOrbitId('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      store.setCurrentOrbitId(null)

      expect(store.currentOrbitId).toBeNull()
      expect(store.currentOrbitDetails).toBeNull()
      expect(store.hasCurrentOrbit).toBe(false)
      expect(mockApi.getOrbitDetails).not.toHaveBeenCalled()
    })

    it('handles loadOrbitDetails failure gracefully', async () => {
      const orbitId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'
      mockApi.getOrbitDetails.mockRejectedValueOnce(new Error('Load failed'))

      const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
      store.setCurrentOrbitId(orbitId, ORG_ID)

      await vi.waitFor(() => {
        expect(store.isLoadingOrbitDetails).toBe(false)
      })

      expect(store.currentOrbitDetails).toBeNull()
      consoleSpy.mockRestore()
    })

    it('ignores stale response when orbit changed during load', async () => {
      const orbitId1 = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'
      const orbitId2 = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002'
      const details1 = createMockOrbitDetails(orbitId1)
      const details2 = createMockOrbitDetails(orbitId2)

      mockApi.getOrbitDetails
        .mockImplementationOnce(
          () => new Promise((resolve) => setTimeout(() => resolve(details1), 100)),
        )
        .mockResolvedValueOnce(details2)
      store.setCurrentOrbitId(orbitId1, ORG_ID)
      store.setCurrentOrbitId(orbitId2, ORG_ID)

      await vi.waitFor(() => {
        expect(store.isLoadingOrbitDetails).toBe(false)
      })

      expect(store.currentOrbitId).toBe(orbitId2)
      expect(store.currentOrbitDetails).toEqual(details2)
    })

    it('currentOrbit computed returns matching orbit', () => {
      const orbit = createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      store.orbitsList = [orbit, createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0002')]
      store.setCurrentOrbitId('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')

      expect(store.currentOrbit).toEqual(orbit)
    })

    it('currentOrbit returns null when no match', () => {
      store.orbitsList = [createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')]
      store.setCurrentOrbitId('ffffffff-ffff-ffff-ffff-ffffffffffff')

      expect(store.currentOrbit).toBeNull()
    })
  })

  describe('8 - local state helpers', () => {
    it('setCurrentOrbitDetails works', () => {
      const perm = {
        orbit: PermissionEnum.read,
        orbit_user: [PermissionEnum.update],
        artifact: PermissionEnum.create,
        collection: PermissionEnum.delete,
        track: PermissionEnum.create,
      }

      const details = createMockOrbitDetails('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001', {
        permissions: perm,
      })
      store.setCurrentOrbitDetails(details)
      expect(store.currentOrbitDetails).toEqual(details)
      expect(store.getCurrentOrbitPermissions).toEqual(details.permissions)
    })

    it('reset clears all state', () => {
      store.orbitsList = [createMockOrbit('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')]
      store.setCurrentOrbitId('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001')
      store.setCurrentOrbitDetails(createMockOrbitDetails('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0001'))
      store.reset()
      expect(store.orbitsList).toEqual([])
      expect(store.currentOrbitId).toBeNull()
      expect(store.currentOrbitDetails).toBeNull()
      expect(store.isLoadingOrbitDetails).toBe(false)
      expect(store.hasCurrentOrbit).toBe(false)
      expect(store.getCurrentOrbitPermissions).toBeUndefined()
    })
  })
})
