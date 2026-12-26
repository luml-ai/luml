import type { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import { api } from '@/lib/api'
import type {
  AddMemberToOrbitPayload,
  CreateOrbitPayload,
  Orbit,
  OrbitDetails,
  UpdateOrbitPayload,
} from '@/lib/api/api.interfaces'
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { useOrganizationStore } from './organization'
import { LocalStorageService } from '@/utils/services/LocalStorageService'
import { getRateLimitMessage } from '@/helpers/helpers'

export const useOrbitsStore = defineStore('orbit', () => {
  const organizationStore = useOrganizationStore()

  const orbitsList = ref<Orbit[]>([])
  const currentOrbitId = ref<string | null>(null)
  const currentOrbitDetails = ref<OrbitDetails | null>(null)
  const isLoadingOrbitDetails = ref(false)
  const detailsWaitMessage = ref<string | null>(null)
  let orbitsListRequestId = 0
  let orbitDetailsRequestId = 0

  const currentOrbit = computed(
    () => orbitsList.value.find((o) => o.id === currentOrbitId.value) ?? null,
  )
  const hasCurrentOrbit = computed(() => currentOrbitId.value !== null)
  const getCurrentOrbitPermissions = computed(() => currentOrbitDetails.value?.permissions)

  function setCurrentOrbitId(id: string | null, orgId?: string) {
    if (id === currentOrbitId.value) return

    if (id) {
      LocalStorageService.set('currentOrbitId', id)
    } else {
      LocalStorageService.remove('currentOrbitId')
    }

    orbitDetailsRequestId++
    currentOrbitId.value = id
    currentOrbitDetails.value = null
    isLoadingOrbitDetails.value = false
    detailsWaitMessage.value = null

    if (!id) {
      isLoadingOrbitDetails.value = false
      return
    }

    const resolvedOrgId = orgId ?? organizationStore.currentOrganization?.id
    if (resolvedOrgId) {
      loadOrbitDetails(resolvedOrgId, id)
    }
  }

  async function loadOrbitDetails(orgId: string, orbitId: string) {
    const requestId = ++orbitDetailsRequestId
    isLoadingOrbitDetails.value = true
    detailsWaitMessage.value = null

    try {
      const details = await getOrbitDetails(orgId, orbitId)
      if (requestId !== orbitDetailsRequestId || currentOrbitId.value !== orbitId) return
      currentOrbitDetails.value = details
    } catch (e) {
      console.error('Failed to load orbit details', e)
      if (requestId !== orbitDetailsRequestId || currentOrbitId.value !== orbitId) return
      currentOrbitDetails.value = null
      detailsWaitMessage.value = getRateLimitMessage(e) ?? null
    } finally {
      if (requestId === orbitDetailsRequestId && currentOrbitId.value === orbitId) {
        isLoadingOrbitDetails.value = false
      }
    }
  }

  async function loadOrbitsList(organizationId: string) {
    const requestId = ++orbitsListRequestId
    const orbits = await api.getOrganizationOrbits(organizationId)
    if (requestId !== orbitsListRequestId) return
    orbitsList.value = orbits
  }

  async function createOrbit(organizationId: string, payload: CreateOrbitPayload) {
    const activeOrganizationId = organizationStore.currentOrganization?.id
    const orbit = await api.createOrbit(organizationId, payload)
    if (organizationStore.currentOrganization?.id !== activeOrganizationId) return orbit
    orbitsList.value.push(orbit)
    const details = organizationStore.organizationDetails
    if (!details) return orbit
    details.orbits.push(orbit)
    details.total_orbits = (details.total_orbits ?? 0) + 1
    return orbit
  }

  async function updateOrbit(organizationId: string, payload: UpdateOrbitPayload) {
    const orbit = await api.updateOrbit(organizationId, payload)
    orbitsList.value = updatedOrbitsList(orbitsList.value, orbit)

    if (!organizationStore.organizationDetails) return
    organizationStore.organizationDetails.orbits = updatedOrbitsList(
      organizationStore.organizationDetails.orbits,
      orbit,
    )
    if (currentOrbitId.value === orbit.id) {
      try {
        const details = await getOrbitDetails(organizationId, orbit.id)
        if (currentOrbitId.value === orbit.id) {
          currentOrbitDetails.value = details
        }
      } catch (e) {
        console.error('Failed to reload orbit details', e)
      }
    }
  }

  function updatedOrbitsList(list: Orbit[], orbit: Orbit) {
    return list.map((savedOrbit) => {
      if (savedOrbit.id !== orbit.id) return savedOrbit
      return { ...savedOrbit, ...orbit, permissions: orbit.permissions ?? savedOrbit.permissions }
    })
  }

  async function deleteOrbit(organizationId: string, orbitId: string) {
    await api.deleteOrbit(organizationId, orbitId)
    orbitsList.value = orbitsList.value.filter((orbit) => orbit.id !== orbitId)
    const details = organizationStore.organizationDetails
    if (details) {
      details.orbits = details.orbits.filter((orbit) => orbit.id !== orbitId)
      details.total_orbits = Math.max((details.total_orbits ?? 1) - 1, 0)
    }

    if (currentOrbitId.value === orbitId) {
      currentOrbitId.value = null
      currentOrbitDetails.value = null
    }
  }

  async function addMemberToOrbit(organizationId: string, payload: AddMemberToOrbitPayload) {
    return api.addMemberToOrbit(organizationId, payload)
  }

  async function getOrbitDetails(organizationId: string, orbitId: string) {
    return api.getOrbitDetails(organizationId, orbitId)
  }

  async function refreshMemberCount(organizationId: string, orbitId: string) {
    const details = await getOrbitDetails(organizationId, orbitId)
    if (organizationStore.currentOrganization?.id !== organizationId) return
    for (const list of [orbitsList.value, organizationStore.organizationDetails?.orbits]) {
      const orbit = list?.find((item) => item.id === orbitId)
      if (orbit) orbit.total_members = details.total_members
    }
    if (currentOrbitDetails.value?.id === orbitId) {
      currentOrbitDetails.value.total_members = details.total_members
      currentOrbitDetails.value.agents = details.agents
      currentOrbitDetails.value.members = details.members
    }
  }

  async function deleteMember(organizationId: string, orbitId: string, memberId: string) {
    return api.deleteOrbitMember(organizationId, orbitId, memberId)
  }

  async function updateMember(
    organizationId: string,
    orbitId: string,
    data: { id: string; role: OrbitRoleEnum },
  ) {
    return api.updateOrbitMember(organizationId, orbitId, data)
  }

  function setCurrentOrbitDetails(details: OrbitDetails | null) {
    currentOrbitDetails.value = details
  }

  function reset() {
    orbitsListRequestId++
    orbitDetailsRequestId++
    orbitsList.value = []
    currentOrbitId.value = null
    currentOrbitDetails.value = null
    isLoadingOrbitDetails.value = false
    detailsWaitMessage.value = null
  }

  return {
    orbitsList,
    currentOrbit,
    currentOrbitId,
    currentOrbitDetails,
    isLoadingOrbitDetails,
    detailsWaitMessage,
    hasCurrentOrbit,
    getCurrentOrbitPermissions,
    setCurrentOrbitId,
    loadOrbitDetails,
    createOrbit,
    addMemberToOrbit,
    getOrbitDetails,
    refreshMemberCount,
    deleteMember,
    updateMember,
    loadOrbitsList,
    updateOrbit,
    deleteOrbit,
    setCurrentOrbitDetails,
    reset,
  }
})
