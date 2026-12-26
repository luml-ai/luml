<template>
  <Dialog
    :visible="visible"
    :draggable="false"
    :closable="!loading"
    modal
    :pt="dialogPt"
    header="Manage Orbit Members"
    @update:visible="!loading && (visible = $event)"
  >
    <div class="dialog-content">
      <p class="text">
        Click Add members to add selected {{ offersPeople ? 'users and agents' : 'agents' }}
        immediately. Role changes require Save changes.
      </p>
      <div class="form">
        <AutoComplete
          v-model="searchModel"
          :placeholder="
            offersPeople
              ? 'Search users and agents in organization'
              : 'Search agents in organization'
          "
          inputId="multiple-ac-1"
          multiple
          fluid
          :suggestions="searchedMembers"
          :disabled="loading"
          class="autocomplete"
          :option-label="optionLabel"
          @complete="onComplete"
        >
          <template #option="{ option }">
            <AgentName v-if="!('user' in option)" :agent="option" harness />
            <span v-else>{{ option.user.email }}</span>
          </template>
        </AutoComplete>
        <Button
          class="add-button"
          :disabled="loading || !searchModel.length || !!organizationsStore.readOnlyReason"
          v-tooltip.top="organizationsStore.readOnlyReason"
          :loading="loading"
          @click="addMembers"
          >Add members</Button
        >
      </div>
      <div class="body">
        <div v-if="!orbitMembers.length && !orbitAgents.length" class="placeholder">
          There are currently no active members for this Orbit.
        </div>
        <div v-else class="table-wrapper">
          <div class="table">
            <div class="table-header">
              <div class="table-row">
                <div>Orbit members</div>
                <div>Role</div>
                <div></div>
              </div>
            </div>
            <div class="table-body">
              <div v-for="member in orbitMembers" :key="member.id" class="table-row">
                <div class="cell cell-user">
                  <Avatar
                    :label="member.user.photo ? undefined : personName(member)[0]"
                    shape="circle"
                    :image="member.user.photo"
                    class="avatar"
                  />
                  <div>
                    <h4>{{ personName(member) }}</h4>
                  </div>
                </div>
                <div class="cell">
                  <Select
                    v-model="member.role"
                    :disabled="loading"
                    :options="OPTIONS"
                    option-label="label"
                    option-value="value"
                    name="role"
                    :aria-label="`Orbit role for ${personName(member)}`"
                    fluid
                  ></Select>
                </div>
                <div class="buttons">
                  <Button
                    severity="secondary"
                    variant="outlined"
                    :disabled="loading"
                    :aria-label="`Remove ${personName(member)} from orbit`"
                    @click="onTrashClick(member.id)"
                  >
                    <template #icon>
                      <X :size="12" />
                    </template>
                  </Button>
                </div>
              </div>
            </div>
            <template v-if="orbitAgents.length">
              <div class="table-header agent-header">Agents</div>
              <div class="table-body">
                <div v-for="agent in orbitAgents" :key="agent.id" class="table-row agent-row">
                  <div class="cell cell-user">
                    <AgentAvatar
                      :agent="agent.character"
                      :color="agent.color"
                      :state="agent.status === 'online' ? 'idle' : 'offline'"
                      :size="32"
                    />
                    <h4>{{ agent.name }}</h4>
                  </div>
                  <Button
                    v-if="agent.level !== 'orbit'"
                    severity="secondary"
                    variant="outlined"
                    :aria-label="`Remove ${agent.name} from orbit`"
                    :disabled="
                      loading ||
                      agent.status === 'not_paired' ||
                      agent.status === 'retired' ||
                      !!organizationsStore.readOnlyReason
                    "
                    @click="confirmAgentRemoval(agent)"
                  >
                    <template #icon><X :size="12" /></template>
                  </Button>
                </div>
              </div>
            </template>
          </div>
        </div>
      </div>
    </div>
    <template #footer>
      <div class="footer-buttons">
        <Button :disabled="loading || !changedMembers.length" @click="saveChanges">
          Save changes
        </Button>
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import type { AutoCompleteCompleteEvent, DialogPassThroughOptions } from 'primevue'
import type { Member, OrbitMember } from '@/lib/api/api.interfaces'
import { computed, ref, watch } from 'vue'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { X } from '@lucide/vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import AgentAvatar from '@/components/agents/AgentAvatar.vue'
import AgentName from '@/components/agents/AgentName.vue'
import { useOrbitAgentOptions } from '@/components/orbits/useOrbitAgentOptions'
import { Dialog, AutoComplete, Button, useToast, Avatar, Select, useConfirm } from 'primevue'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { OrbitRoleEnum } from '../orbits/orbits.interfaces'
import { OrganizationRoleEnum } from './organization.interfaces'
import { deleteUserConfirmOptions } from '@/lib/primevue/data/confirm'
import { useUserStore } from '@/stores/user'
import { getErrorMessage, getRateLimitMessage } from '@/helpers/helpers'

const dialogPt: DialogPassThroughOptions = {
  root: {
    style: 'max-width: 800px; width: 100%;',
  },
  header: {
    style: 'padding: 36px 36px 12px; text-transform: uppercase; font-size: 20px; font-weight: 600;',
  },
  content: {
    style: 'padding: 0 36px 36px;',
  },
}

const OPTIONS = [
  {
    label: 'Admin',
    value: OrbitRoleEnum.admin,
  },
  {
    label: 'Member',
    value: OrbitRoleEnum.member,
  },
]

type Props = {
  orbitId: string
}

const props = defineProps<Props>()

const organizationsStore = useOrganizationStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
const confirm = useConfirm()
const userStore = useUserStore()

const visible = defineModel<boolean>('visible', { default: false })
const agentOptions = useOrbitAgentOptions(
  () => organizationsStore.currentOrganization?.id,
  () => visible.value,
  () => props.orbitId,
)
const orbitAgents = ref<OrganizationAgent[]>([])
const orbitName = ref('')
const loading = ref(false)
const initialOrbitMembers = ref<OrbitMember[]>([])
const orbitMembers = ref<OrbitMember[]>([])
// The organization's people list is admin-only; an orbit admin who is a plain member can add agents only.
const offersPeople = computed(
  () => organizationsStore.currentOrganization?.role !== OrganizationRoleEnum.member,
)
type MemberOption = Member | OrganizationAgent
const searchModel = ref<MemberOption[]>([])
const searchedMembers = ref<MemberOption[]>([])

function personName(member: Member | OrbitMember): string {
  return member.user.full_name || member.user.email
}

function optionLabel(option: MemberOption): string {
  return 'user' in option ? option.user.email : option.name
}

const changedMembers = computed(() =>
  orbitMembers.value.filter(
    (member) =>
      initialOrbitMembers.value.find((newMember) => newMember.id === member.id)?.role !==
      member.role,
  ),
)

function onComplete(event: AutoCompleteCompleteEvent) {
  const query = event.query.toLowerCase()
  const people = (organizationsStore.organizationDetails?.members ?? []).filter((member) => {
    if (
      member.user.id === userStore.getUserId ||
      orbitMembers.value.some(({ user }) => user.id === member.user.id)
    )
      return false
    return (
      member.user.email.toLowerCase().includes(query) ||
      personName(member).toLowerCase().includes(query)
    )
  })
  const agents = agentOptions.value.filter(
    (agent) =>
      !orbitAgents.value.some((current) => current.id === agent.id) &&
      agent.name.toLowerCase().includes(query),
  )
  searchedMembers.value = [...people, ...agents]
}

async function addMembers() {
  const organizationId = organizationsStore.currentOrganization?.id
  if (
    !organizationId ||
    loading.value ||
    !searchModel.value.length ||
    organizationsStore.readOnlyReason
  )
    return

  try {
    loading.value = true
    const results = await Promise.allSettled(
      searchModel.value.map(async (option) => {
        if ('user' in option) {
          const member = await orbitsStore.addMemberToOrbit(organizationId, {
            role: OrbitRoleEnum.member,
            orbit_id: props.orbitId,
            user_id: option.user.id,
          })
          orbitMembers.value.push({ ...member })
          initialOrbitMembers.value.push({ ...member })
        } else {
          await api.agents.addToOrbit(organizationId, option.id, props.orbitId)
          orbitAgents.value.push(option)
        }
      }),
    )
    searchModel.value = searchModel.value.filter(
      (_, index) => results[index]?.status === 'rejected',
    )
    searchedMembers.value = []
    if (results.some((result) => result.status === 'fulfilled')) {
      toast.add(simpleSuccessToast('Members added to orbit'))
      await refreshCount(organizationId)
    }
    if (searchModel.value.length) {
      const failure = results.find(
        (result): result is PromiseRejectedResult => result.status === 'rejected',
      )
      toast.add(
        simpleErrorToast(
          getRateLimitMessage(failure?.reason) ??
            'Failed to add selected members to orbit. Please try again.',
        ),
      )
    }
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to add members to orbit')))
  } finally {
    loading.value = false
  }
}

async function getOrbitDetails() {
  loading.value = true
  try {
    const organizationId = organizationsStore.currentOrganization?.id
    if (!organizationId) throw new Error('Current organization not found')
    const details = await orbitsStore.getOrbitDetails(organizationId, props.orbitId)
    orbitName.value = details.name
    orbitAgents.value = details.agents ?? []
    orbitMembers.value = details.members.map((member) => ({ ...member }))
    initialOrbitMembers.value = details.members.map((member) => ({ ...member }))
  } catch (e) {
    toast.add(simpleErrorToast(getRateLimitMessage(e) ?? 'Failed to load orbit details'))
  } finally {
    loading.value = false
  }
}

async function refreshCount(organizationId: string) {
  try {
    await orbitsStore.refreshMemberCount(organizationId, props.orbitId)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to refresh the orbit member count')))
  }
}

function confirmAgentRemoval(agent: OrganizationAgent) {
  confirm.require({
    header: `Remove ${agent.name} from ${orbitName.value}?`,
    message: `${agent.name} can no longer be assigned tasks in ${orbitName.value}.`,
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Remove', severity: 'warn', outlined: true },
    accept: () => removeAgent(agent),
  })
}

async function removeAgent(agent: OrganizationAgent) {
  const organizationId = organizationsStore.currentOrganization?.id
  if (!organizationId || loading.value || organizationsStore.readOnlyReason) return
  loading.value = true
  try {
    await api.agents.removeFromOrbit(organizationId, agent.id, props.orbitId)
    orbitAgents.value = orbitAgents.value.filter((member) => member.id !== agent.id)
    toast.add(simpleSuccessToast(`${agent.name} removed from orbit`))
    await refreshCount(organizationId)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to remove agent from orbit')))
  } finally {
    loading.value = false
  }
}

function onTrashClick(memberId: string) {
  confirm.require(
    deleteUserConfirmOptions(
      () => deleteMember(memberId),
      'You can add a user to your orbit at any time.',
    ),
  )
}

async function deleteMember(memberId: string) {
  try {
    loading.value = true
    const organizationId = organizationsStore.currentOrganization?.id
    if (!organizationId) throw new Error('Current organization not found')
    await orbitsStore.deleteMember(organizationId, props.orbitId, memberId)
    orbitMembers.value = orbitMembers.value.filter((member) => member.id !== memberId)
    initialOrbitMembers.value = initialOrbitMembers.value.filter((member) => member.id !== memberId)
    toast.add(simpleSuccessToast('The user has been successfully removed.'))
    await refreshCount(organizationId)
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to delete member')))
  } finally {
    loading.value = false
  }
}

async function saveChanges() {
  try {
    loading.value = true
    const organizationId = organizationsStore.currentOrganization?.id
    if (!organizationId) throw new Error('Current organization not found')
    const requests = changedMembers.value.map((member) =>
      orbitsStore.updateMember(organizationId, props.orbitId, { id: member.id, role: member.role }),
    )
    await Promise.all(requests)
    toast.add(simpleSuccessToast('Changes saved'))
    visible.value = false
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to save changes')))
  } finally {
    loading.value = false
  }
}

watch(
  visible,
  (val) => {
    if (val) {
      getOrbitDetails()
    } else {
      orbitAgents.value = []
      orbitMembers.value = []
      initialOrbitMembers.value = []
      searchModel.value = []
      searchedMembers.value = []
    }
  },
  { immediate: true },
)
</script>

<style scoped>
.text {
  color: var(--p-text-muted-color);
  margin-bottom: 28px;
}
.form {
  display: flex;
  align-items: flex-start;
  gap: 16px;
}
.add-button {
  flex-shrink: 0;
  min-height: 46px;
  white-space: nowrap;
}
.footer-buttons {
  width: 100%;
  display: flex;
  justify-content: flex-end;
}
.autocomplete {
  flex: 1 1 auto;
}
.body {
  padding: 28px 0 14px;
}
.placeholder {
  font-size: 20px;
}
.table-wrapper {
  overflow-x: auto;
  background: var(--p-content-background);
  border: 1px solid var(--p-content-border-color);
  padding: 16px;
  width: 100%;
  border-radius: 8px;
}
.table {
  min-width: 450px;
}
.table-header {
  font-weight: 500;
  text-align: left;
  border-bottom: 1px solid var(--p-divider-border-color);
  padding: 10px 0;
  margin-bottom: 12px;
}
.table-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.table-row {
  display: grid;
  grid-template-columns: 1fr 160px 35px;
  align-items: center;
  gap: 24px;
}
.agent-header {
  margin-top: 20px;
}
.agent-row {
  grid-template-columns: minmax(0, 1fr) 35px;
}
.cell-user h4 {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cell {
  overflow: hidden;
  text-overflow: ellipsis;
}
.cell-user {
  display: flex;
  gap: 8px;
  align-items: center;
}
@media (max-width: 768px) {
  .form {
    flex-direction: column;
    gap: 8px;
  }
  .body {
    padding: 16px 0 8px;
  }
  .placeholder {
    font-size: 16px;
  }
}
</style>
