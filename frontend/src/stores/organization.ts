import type {
  CreateOrganizationPayload,
  Invitation,
  Organization,
  OrganizationDetails,
  UpdateMemberPayload,
} from '@/lib/api/api.interfaces'
import { OrganizationRoleEnum } from '@/components/organizations/organization.interfaces'
import type { CreateAgentPayload } from '@/lib/api/agents'
import { defineStore } from 'pinia'
import { api } from '@/lib/api'
import { ref } from 'vue'
import { LocalStorageService } from '@/utils/services/LocalStorageService'
import { computed } from 'vue'
import { getRateLimitMessage } from '@/helpers/helpers'
import { useOrbitsStore } from './orbits'

export const useOrganizationStore = defineStore('organization', () => {
  const availableOrganizations = ref<Organization[]>([])
  const availableOrganizationsRequest = ref<Promise<void> | null>(null)
  const organizationDetails = ref<OrganizationDetails | null>(null)
  const detailsWaitMessage = ref<string | null>(null)
  const currentOrganizationId = ref<string | null>(null)
  const loading = ref(false)
  const readOnlyReasons = ref(new Map<string, string>())
  let organizationsRequestId = 0
  let organizationRequestId = 0
  let detailsRequestId = 0

  const usageLimits = computed(() => {
    const details = organizationDetails.value
    if (!details) return []
    return details.usage_limits.map((row) =>
      row.name === 'members'
        ? { ...row, used: details.members.length + details.invites.length }
        : row,
    )
  })

  const currentOrganization = computed(() => {
    return (
      availableOrganizations.value.find(
        (organization) => organization.id === currentOrganizationId.value,
      ) || null
    )
  })

  const readOnlyReason = computed(() =>
    currentOrganizationId.value
      ? (readOnlyReasons.value.get(currentOrganizationId.value) ?? null)
      : null,
  )

  function setReadOnly(organizationId: string, reason: string) {
    readOnlyReasons.value.set(organizationId, reason)
  }

  function clearReadOnly(organizationId: string) {
    readOnlyReasons.value.delete(organizationId)
  }

  function setLoading(value: boolean) {
    loading.value = value
  }

  async function getAvailableOrganizations() {
    if (availableOrganizationsRequest.value) return availableOrganizationsRequest.value
    const requestId = ++organizationsRequestId
    availableOrganizationsRequest.value = (async () => {
      try {
        const response = await api.getOrganizations()
        if (requestId !== organizationsRequestId) return
        availableOrganizations.value = response
        await setInitialOrganization()
      } finally {
        if (requestId === organizationsRequestId) availableOrganizationsRequest.value = null
      }
    })()

    return availableOrganizationsRequest.value
  }

  async function createOrganization(payload: CreateOrganizationPayload) {
    await api.createOrganization(payload)
    await getAvailableOrganizations()
  }

  async function updateOrganization(organizationId: string, payload: CreateOrganizationPayload) {
    const details = await api.updateOrganization(organizationId, payload)
    availableOrganizations.value = availableOrganizations.value.map((organization) => {
      return organization.id === organizationId
        ? { ...organization, name: details.name }
        : organization
    })
    organizationDetails.value = details
  }

  async function deleteOrganization(organizationId: string) {
    await api.deleteOrganization(organizationId)
    availableOrganizations.value = availableOrganizations.value.filter(
      (organization) => organization.id !== organizationId,
    )
    if (currentOrganizationId.value !== organizationId) return

    resetCurrentOrganization()
    await setInitialOrganization()
  }

  function setCurrentOrganizationId(id: string) {
    organizationRequestId++
    currentOrganizationId.value = id
    LocalStorageService.set('currentOrganizationId', `${id}`)
  }

  async function switchOrganization(id: string) {
    setCurrentOrganizationId(id)
    const requestId = organizationRequestId
    organizationDetails.value = null
    detailsWaitMessage.value = null
    loading.value = true

    const orbitsStore = useOrbitsStore()
    orbitsStore.reset()
    try {
      await orbitsStore.loadOrbitsList(id)
      if (requestId !== organizationRequestId) return

      const savedOrbitId = LocalStorageService.get('currentOrbitId')
      const orbitExists = orbitsStore.orbitsList.some((o) => o.id === savedOrbitId)

      if (orbitExists) {
        orbitsStore.setCurrentOrbitId(savedOrbitId, id)
      } else {
        const firstOrbit = orbitsStore.orbitsList[0]
        orbitsStore.setCurrentOrbitId(firstOrbit?.id ?? null, id)
      }

      if (currentOrganization.value?.role === OrganizationRoleEnum.member) {
        loading.value = false
        return
      }
      try {
        await getOrganizationDetails(id)
      } catch (e) {
        const waitMessage = getRateLimitMessage(e)
        if (waitMessage) detailsWaitMessage.value = waitMessage
        else console.warn('No permission to load organization details', e)
      }
    } catch (e) {
      if (requestId !== organizationRequestId) return
      loading.value = false
      throw e
    }
  }

  async function getOrganizationDetails(id: string, { background = false } = {}) {
    const requestId = ++detailsRequestId
    const organizationId = organizationRequestId
    if (!background) loading.value = true
    try {
      const details = await api.getOrganization(id)
      if (
        organizationId !== organizationRequestId ||
        requestId !== detailsRequestId ||
        id !== currentOrganizationId.value
      )
        return
      organizationDetails.value = details
    } catch (e) {
      if (organizationId === organizationRequestId && requestId === detailsRequestId) throw e
    } finally {
      if (organizationId === organizationRequestId && requestId === detailsRequestId) {
        loading.value = false
      }
    }
  }

  async function refreshOrganizationDetails(id: string) {
    const requestId = detailsRequestId
    const organizationId = organizationRequestId
    const details = await api.getOrganization(id)
    if (
      organizationId !== organizationRequestId ||
      requestId !== detailsRequestId ||
      id !== currentOrganizationId.value
    )
      return
    organizationDetails.value = details
  }

  async function setInitialOrganization() {
    if (currentOrganization.value) return

    const organizationInStorage = LocalStorageService.get('currentOrganizationId')
    const organizationInStorageAvailable =
      organizationInStorage &&
      availableOrganizations.value?.find((org) => org.id === organizationInStorage)
    const organizationForSelect = organizationInStorageAvailable
      ? organizationInStorageAvailable.id
      : availableOrganizations.value?.[0]?.id
    if (!organizationForSelect) return
    await switchOrganization(organizationForSelect)
  }

  function resetCurrentOrganization() {
    organizationRequestId++
    currentOrganizationId.value = null
    organizationDetails.value = null
    detailsWaitMessage.value = null
    loading.value = false
    LocalStorageService.remove('currentOrganizationId')
    useOrbitsStore().reset()
    LocalStorageService.remove('currentOrbitId')
  }

  async function updateMember(
    organizationId: string,
    memberId: string,
    payload: UpdateMemberPayload,
  ) {
    const info = await api.updateOrganizationMember(organizationId, memberId, payload)
    const currentOrganizationDetails = organizationDetails.value
    if (!currentOrganizationDetails) return
    currentOrganizationDetails.members = currentOrganizationDetails.members.map((member) => {
      if (member.id !== memberId) return member
      currentOrganizationDetails.members_by_role[member.role] =
        currentOrganizationDetails.members_by_role[member.role] - 1
      currentOrganizationDetails.members_by_role[info.role] =
        currentOrganizationDetails.members_by_role[info.role] + 1
      return info
    })
  }

  async function deleteMember(organizationId: string, memberId: string) {
    await api.deleteMemberFormOrganization(organizationId, memberId)
    if (!organizationDetails.value) return
    const members = organizationDetails.value.members.filter((member) => member.id !== memberId)
    organizationDetails.value = { ...organizationDetails.value, members: members }
  }

  async function createAgent(organizationId: string, payload: CreateAgentPayload) {
    const response = await api.agents.create(organizationId, payload)
    if (organizationDetails.value?.id === organizationId) {
      const row = organizationDetails.value.usage_limits.find((row) => row.name === 'agents')
      if (row && row.used !== null) row.used++
    }
    return response
  }

  function removeInviteFromCurrentOrganization(inviteId: string) {
    if (!organizationDetails.value) return
    organizationDetails.value = {
      ...organizationDetails.value,
      invites: organizationDetails.value.invites.filter((invite) => invite.id !== inviteId),
    }
  }

  function addInviteToCurrentOrganization(invite: Invitation) {
    organizationDetails.value?.invites.push(invite)
  }

  async function leaveOrganization(organizationId: string) {
    await api.leaveOrganization(organizationId)
    availableOrganizations.value = availableOrganizations.value.filter(
      (organization) => organization.id !== organizationId,
    )
    if (currentOrganizationId.value !== organizationId) return

    resetCurrentOrganization()
    await setInitialOrganization()
  }

  function reset() {
    organizationsRequestId++
    availableOrganizationsRequest.value = null
    availableOrganizations.value = []
    readOnlyReasons.value.clear()
    resetCurrentOrganization()
  }

  return {
    availableOrganizations,
    availableOrganizationsRequest,
    currentOrganization,
    loading,
    organizationDetails,
    detailsWaitMessage,
    usageLimits,
    switchOrganization,
    getAvailableOrganizations,
    createOrganization,
    createAgent,
    updateOrganization,
    deleteOrganization,
    resetCurrentOrganization,
    deleteMember,
    updateMember,
    removeInviteFromCurrentOrganization,
    addInviteToCurrentOrganization,
    leaveOrganization,
    setCurrentOrganizationId,
    setLoading,
    getOrganizationDetails,
    refreshOrganizationDetails,
    readOnlyReason,
    setReadOnly,
    clearReadOnly,
    reset,
  }
})
