<template>
  <div class="members-view">
    <template v-if="organization?.role !== OrganizationRoleEnum.member">
      <h3 class="label">Members ({{ members.length }})</h3>
      <div class="toolbar">
        <div class="buttons">
          <slot name="invite-member">
            <OrganizationCreateInvite :is-owner="isUserOwner" />
          </slot>
          <Button
            v-if="canCreate"
            class="add-agent"
            severity="secondary"
            :disabled="addDisabled"
            v-tooltip.top="organizationStore.readOnlyReason || hint"
            @click="adding = true"
          >
            Add agent <Plus :size="14" />
          </Button>
          <OrganizationInviteManager></OrganizationInviteManager>
        </div>
        <div class="list">
          <div class="item">
            <div class="item-label">Owner</div>
            <Badge :value="ownersCount" />
          </div>
          <div class="item">
            <div class="item-label">Admin</div>
            <Badge :value="adminsCount" />
          </div>
          <div class="item">
            <div class="item-label">Member</div>
            <Badge :value="membersCount" />
          </div>
        </div>
      </div>
      <div class="users-wrapper">
        <div class="users">
          <div class="users-header">
            <div class="row">
              <div class="cell">User</div>
              <div class="cell">Role</div>
              <div class="cell">Date added</div>
              <div class="cell"></div>
            </div>
          </div>
          <div class="users-list">
            <div v-for="member in members" :key="member.id" class="row">
              <div class="cell cell-user">
                <Avatar
                  :label="
                    member.user.photo ? undefined : (member.user.full_name || member.user.email)[0]
                  "
                  shape="circle"
                  :image="member.user.photo"
                />
                <div>
                  <h4>{{ member.user.full_name || member.user.email }}</h4>
                  <div v-if="member.user.full_name" class="email">{{ member.user.email }}</div>
                </div>
              </div>
              <div class="cell">{{ member.role }}</div>
              <div class="cell">{{ new Date(member.created_at).toLocaleDateString() }}</div>
              <div class="cell">
                <OrganizationUserSettings
                  v-if="
                    member.role === OrganizationRoleEnum.member ||
                    (member.role === OrganizationRoleEnum.admin && isUserOwner)
                  "
                  :member="member"
                  :is-owner="isUserOwner"
                ></OrganizationUserSettings>
              </div>
            </div>
          </div>
        </div>
      </div>
    </template>
    <OrganizationAgentsTable
      v-if="canList"
      :agents="agents"
      :error="listError"
      :hint="hint"
      :can-pair="canPair"
      :read-only="!!organizationStore.readOnlyReason"
      @pair="(agent) => (pairing = { agent, key: null })"
    />
    <AddAgentDialog
      v-if="adding && canCreate"
      :buckets="buckets"
      :orbits="orbitOptions"
      :users="userOptions"
      :disabled="addDisabled"
      :saving="saving"
      @create="create"
      @close="adding = false"
    />
    <PairAgentDialog
      v-if="pairing && canPair"
      :agent="pairing.agent"
      :initial-key="pairing.key"
      :disabled="!!organizationStore.readOnlyReason"
      @close="pairing = null"
    />
  </div>
</template>

<script setup lang="ts">
import { Badge, Avatar, Button, useToast } from 'primevue'
import { Plus } from '@lucide/vue'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { CreateAgentPayload } from '@/lib/api/agents'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { BucketSecret } from '@/lib/api/bucket-secrets/interfaces'
import { getErrorMessage, getRateLimitMessage } from '@/helpers/helpers'
import { startPolling } from '@/helpers/polling'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import OrganizationAgentsTable from './OrganizationAgentsTable.vue'
import AddAgentDialog from './AddAgentDialog.vue'
import PairAgentDialog from './PairAgentDialog.vue'
import { useOrganizationStore } from '@/stores/organization'
import { computed, ref, watch } from 'vue'
import { OrganizationRoleEnum } from './organization.interfaces'
import OrganizationUserSettings from './OrganizationUserSettings.vue'
import OrganizationCreateInvite from './OrganizationCreateInvite.vue'
import OrganizationInviteManager from './OrganizationInviteManager.vue'
import { useUserStore } from '@/stores/user'

const organizationStore = useOrganizationStore()
const userStore = useUserStore()

const toast = useToast()
const organization = computed(() => organizationStore.currentOrganization)
const agentPermissions = computed(() => organization.value?.permissions?.agent ?? [])
const canList = computed(() => agentPermissions.value.includes(PermissionEnum.list))
const canCreate = computed(() => agentPermissions.value.includes(PermissionEnum.create))
const canPair = computed(() => agentPermissions.value.includes(PermissionEnum.update))
const agents = ref<OrganizationAgent[] | null>(null)
const buckets = ref<BucketSecret[]>([])
const bucketsLoaded = ref(false)
const bucketError = ref('')
const listError = ref('')
const adding = ref(false)
const saving = ref(false)
const pairing = ref<{ agent: OrganizationAgent; key: string | null } | null>(null)
const limit = computed(() =>
  organizationStore.organizationDetails?.usage_limits?.find((row) => row.name === 'agents'),
)
const hint = computed(() => {
  if (!canCreate.value) return ''
  if (bucketError.value) return bucketError.value
  if (bucketsLoaded.value && !buckets.value.length)
    return 'Prisma needs a bucket. Add one in the Buckets tab.'
  if (limit.value && (limit.value.used ?? 0) >= limit.value.limit)
    return 'This organization has reached its agent limit. Contact support to raise it.'
  return ''
})
const addDisabled = computed(
  () =>
    !!organizationStore.readOnlyReason ||
    !agents.value ||
    !bucketsLoaded.value ||
    !limit.value ||
    !!hint.value,
)

watch(
  [() => organization.value?.id, canList, canCreate],
  ([id, list, add], _, onCleanup) => {
    let current = true
    onCleanup(() => {
      current = false
    })
    agents.value = null
    buckets.value = []
    listError.value = ''
    bucketError.value = ''
    bucketsLoaded.value = false
    adding.value = false
    saving.value = false
    pairing.value = null
    if (!id || !list) return
    const refreshAgents = async () => {
      const previous = agents.value
      try {
        const result = await api.agents.list(id)
        if (!current || previous !== agents.value) return
        agents.value = result
        listError.value = ''
        if (
          pairing.value &&
          !result.some(
            (agent) => agent.id === pairing.value?.agent.id && agent.status === 'not_paired',
          )
        )
          pairing.value = null
      } catch (error) {
        if (!current) return
        listError.value = getErrorMessage(error, 'Could not load agents')
        const waitMessage = getRateLimitMessage(error)
        if (waitMessage && agents.value) toast.add(simpleErrorToast(waitMessage))
        throw error
      }
    }
    onCleanup(startPolling(refreshAgents, 10_000))
    if (!add) return
    api.bucketSecrets
      .getBucketSecretsList(id)
      .then((result) => {
        if (current) {
          buckets.value = result
          bucketsLoaded.value = true
        }
      })
      .catch((error: unknown) => {
        if (current) bucketError.value = getErrorMessage(error, 'Could not load buckets')
      })
  },
  { immediate: true },
)

async function create(payload: CreateAgentPayload) {
  const org = organization.value
  if (!org || !canCreate.value || saving.value || addDisabled.value) return
  saving.value = true
  try {
    const response = await organizationStore.createAgent(org.id, payload)
    if (org.id !== organization.value?.id || !adding.value) return
    if (!agents.value?.some((agent) => agent.id === response.agent.id))
      agents.value = [...(agents.value ?? []), response.agent]
    adding.value = false
    pairing.value = { agent: response.agent, key: response.pairing_key }
  } catch (error) {
    if (org.id === organization.value?.id)
      toast.add(simpleErrorToast(getErrorMessage(error, 'Could not add agent')))
  } finally {
    if (org.id === organization.value?.id) saving.value = false
  }
}

const members = computed(() => organizationStore.organizationDetails?.members || [])
const orbitOptions = computed(() =>
  (organizationStore.organizationDetails?.orbits ?? []).map(({ id, name }) => ({ id, name })),
)
const userOptions = computed(() =>
  members.value.map(({ user }) => ({ id: user.id, name: user.full_name || user.email })),
)
const ownersCount = computed(
  () => members.value.filter((member) => member.role === OrganizationRoleEnum.owner).length,
)
const adminsCount = computed(
  () => members.value.filter((member) => member.role === OrganizationRoleEnum.admin).length,
)
const membersCount = computed(
  () => members.value.filter((member) => member.role === OrganizationRoleEnum.member).length,
)
const isUserOwner = computed(
  () =>
    (members.value.find((member) => member.user.id === userStore.getUserId)?.role ??
      organization.value?.role) === OrganizationRoleEnum.owner,
)
</script>

<style scoped>
.members-view {
  container-type: inline-size;
}
.label {
  font-size: 20px;
  font-weight: 500;
  margin-bottom: 12px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  gap: 50px;
  align-items: center;
  margin-bottom: 12px;
}
.buttons {
  display: flex;
  gap: 12px;
}

.list {
  display: flex;
  gap: 24px;
  align-items: center;
}
.item {
  display: inline-flex;
  gap: 7.5px;
  align-items: center;
}
.item-label {
  font-weight: 500;
}
.users-wrapper {
  overflow-x: auto;
  padding: 16px;
  border-radius: 8px;
  background: var(--p-card-background);
  border: 1px solid var(--p-content-border-color);
  box-shadow: var(--card-shadow);
}
.users {
  min-width: 600px;
}
.users-header {
  padding: 10px 0;
  font-weight: 500;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--p-divider-border-color);
}
.row {
  display: grid;
  grid-template-columns: 1fr 100px 100px 35px;
  align-items: center;
  gap: 40px;
}
.cell-user {
  display: flex;
  gap: 8px;
  align-items: center;
}
.email {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.users-list {
  max-height: 380px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

@container (max-width: 760px) {
  .buttons {
    flex-direction: column;
  }
  .add-agent {
    align-self: flex-start;
  }
  .list {
    flex-direction: column;
    align-items: flex-end;
    gap: 8px;
  }
}
</style>
