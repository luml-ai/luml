<template>
  <LuiDialog
    v-model:visible="visible"
    header="CREATE A NEW ORBIT"
    style="width: 500px; --p-dialog-header-padding: 28px"
  >
    <form novalidate @submit="onSubmit">
      <div class="inputs">
        <LuiField v-slot="{ field }" name="name" class="field">
          <label for="name" class="label required">Orbit name </label>
          <LuiInput
            v-bind="field"
            id="name"
            placeholder="e.g. Data Science Core, Growth Experiments"
            fluid
          />
        </LuiField>

        <div class="field">
          <label for="members" class="label">Members</label>
          <LuiSelect
            v-model="memberIds"
            :options="memberOptions"
            multiple
            searchable
            id="members"
            placeholder="Select users and agents to add to this Orbit"
            fluid
          >
            <template #option="{ option }">
              <AgentName
                v-if="agentOptions.has(String(option.value))"
                :agent="agentOptions.get(String(option.value))!"
                harness
              />
              <span v-else>{{ option.label }}</span>
            </template>
          </LuiSelect>
        </div>

        <div v-if="members.length || selectedAgents.length" class="field">
          <label class="label">Assign roles</label>
          <div class="members">
            <div v-for="member in members" :key="member.user_id" class="member">
              <div class="member-name">{{ getMemberFullName(member.user_id) }}</div>
              <LuiSelect
                v-model="member.role"
                :aria-label="'Orbit role for ' + getMemberFullName(member.user_id)"
                :options="memberRoleOptions"
                size="small"
              />
            </div>
            <div v-for="agent in selectedAgents" :key="agent.id" class="member">
              <AgentName :agent="agent" />
              <span class="agent-role">Agent</span>
            </div>
          </div>
        </div>

        <LuiField v-slot="{ field }" name="bucket_secret_id" class="field">
          <label for="bucket" class="label required">Bucket</label>
          <LuiSelect
            v-bind="field"
            :options="bucketOptions"
            searchable
            id="bucket"
            aria-label="Bucket"
            placeholder="Select a storage bucket for this Orbit"
            fluid
          >
            <template #footer>
              <div v-if="!bucketOptions.length" class="select-footer">
                <RouterLink
                  v-slot="{ href, navigate }"
                  :to="{ name: 'organization-buckets', params: { id: organizationId } }"
                  custom
                >
                  <LuiButton :href="href" variant="text" size="small" @click="navigate">
                    <Plus :size="14" />
                    <span>Create new bucket</span>
                  </LuiButton>
                </RouterLink>
              </div>
            </template>
          </LuiSelect>
        </LuiField>

        <LuiField v-slot="{ field }" name="relay_id" class="field">
          <label for="relay" class="label">Relay</label>
          <LuiSelect
            v-bind="field"
            :options="relayOptions"
            id="relay"
            placeholder="Select a relay"
            clearable
            fluid
          >
            <template #footer>
              <div v-if="!relayOptions.length" class="select-footer">
                <RouterLink
                  v-slot="{ href, navigate }"
                  :to="{ name: 'organization-relays', params: { id: organizationId } }"
                  custom
                >
                  <LuiButton :href="href" variant="text" size="small" @click="navigate">
                    <Plus :size="14" />
                    <span>Add a relay</span>
                  </LuiButton>
                </RouterLink>
              </div>
            </template>
          </LuiSelect>
        </LuiField>
      </div>

      <div class="checkbox">
        <LuiCheckbox v-model="notify" id="notify" />
        <label for="notify" class="checkbox-label"> Notify added members by email </label>
      </div>

      <LuiButton type="submit" fluid rounded :loading="isSubmitting">Create</LuiButton>
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import AgentName from '@/components/agents/AgentName.vue'
import { useOrbitAgentOptions } from '../useOrbitAgentOptions'
import { getErrorMessage } from '@/helpers/helpers'
import type { CreateOrbitPayload, Orbit } from '@/lib/api/api.interfaces'
import {
  LuiDialog,
  LuiButton,
  LuiField,
  LuiInput,
  LuiCheckbox,
  LuiSelect,
  useToast,
} from '@luml/lui'
import { useForm } from 'vee-validate'
import { computed, ref, watch } from 'vue'
import { useOrganizationStore } from '@/stores/organization'
import { OrbitRoleEnum } from '../orbits.interfaces'
import { useBucketsStore } from '@/stores/buckets'
import { useRelaysStore } from '@/stores/relays'
import { getRelayOptions } from '../relay-options'
import { Plus } from '@lucide/vue'
import { useOrbitsStore } from '@/stores/orbits'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { useUserStore } from '@/stores/user'
import { orbitCreatorSchema } from '@/utils/forms/schemas'

const emit = defineEmits<{
  created: [orbit: Orbit]
}>()

type Props = {
  organizationId: string
}

const props = defineProps<Props>()

const memberRoleOptions = Object.values(OrbitRoleEnum).map((role) => ({ label: role, value: role }))

const organizationStore = useOrganizationStore()
const bucketsStore = useBucketsStore()
const relaysStore = useRelaysStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
const userStore = useUserStore()

const people = computed(() => {
  const organization = organizationStore.organizationDetails
  if (organization?.id !== props.organizationId) return []
  return organization.members
    .map((member) => member.user)
    .filter((user) => user.id !== userStore.getUserId)
    .map((user) => ({ label: user.full_name || user.email, value: user.id }))
})

const visible = defineModel<boolean>('visible')
const agents = useOrbitAgentOptions(
  () => props.organizationId,
  () => visible.value,
)
const agentOptions = computed(() => new Map(agents.value.map((agent) => [agent.id, agent])))
const memberOptions = computed(() => [
  ...people.value,
  ...agents.value.map((agent) => ({ label: agent.name, value: agent.id })),
])

const bucketOptions = computed(() =>
  bucketsStore.buckets.map((bucket) => ({ label: bucket.bucket_name, value: bucket.id })),
)
const relayOptions = computed(() => getRelayOptions(relaysStore.relays))

const { defineField, handleSubmit, resetForm, isSubmitting } = useForm<CreateOrbitPayload>({
  validationSchema: computed(() => orbitCreatorSchema(orbitsStore.orbitsList)),
  initialValues: { name: '', members: [], relay_id: null, notify: true },
})

const [members] = defineField('members')
const [notify] = defineField('notify')
const selectedAgentIds = ref<string[]>([])
const selectedAgents = computed(() =>
  agents.value.filter((agent) => selectedAgentIds.value.includes(agent.id)),
)
const memberIds = computed({
  get: () => [...members.value.map((member) => member.user_id), ...selectedAgentIds.value],
  set: (ids: string[]) => {
    selectedAgentIds.value = ids.filter((id) => agentOptions.value.has(id))
    members.value = ids
      .filter((id) => !agentOptions.value.has(id))
      .map(
        (id) =>
          members.value.find((member) => member.user_id === id) ?? {
            user_id: id,
            role: OrbitRoleEnum.member,
          },
      )
  },
})

function getMemberFullName(userId: string): string {
  return memberOptions.value.find((member) => member.value === userId)?.label ?? ''
}

const onSubmit = handleSubmit(async (payload) => {
  const organizationId = props.organizationId
  try {
    const orbit = await orbitsStore.createOrbit(organizationId, {
      ...payload,
      agent_ids: selectedAgents.value.map((agent) => agent.id),
    })
    if (props.organizationId !== organizationId) return
    toast.add(simpleSuccessToast('Orbit created'))
    if (orbit) emit('created', orbit)
    visible.value = false
  } catch (e: unknown) {
    if (props.organizationId === organizationId)
      toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create orbit')))
  }
})

watch([visible, () => props.organizationId], ([open]) => {
  if (open) {
    selectedAgentIds.value = []
    bucketsStore.getBuckets(props.organizationId)
    relaysStore.getRelays(props.organizationId)
    resetForm()
  }
})
</script>

<style scoped>
.inputs {
  margin-bottom: 28px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.checkbox {
  margin-bottom: 28px;
}
.checkbox-label {
  font-size: 14px;
}
.members {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-content-background);
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 16px;
}
.member {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 24px;
  align-items: center;
}
.member-name {
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.agent-role {
  color: var(--p-text-muted-color);
  font-size: 14px;
}
.select-footer {
  padding: 4px 12px;
  border-top: 1px solid var(--p-divider-border-color);
}
</style>
