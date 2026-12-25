<template>
  <Dialog
    v-model:visible="visible"
    header="CREATE A NEW ORBIT"
    modal
    :draggable="false"
    :pt="dialogPt"
  >
    <Form
      :initial-values="initialValues"
      :resolver="resolver"
      :validate-on-value-update="false"
      @submit="onSubmit"
    >
      <div class="inputs">
        <div class="field">
          <label for="name" class="label required">Orbit name </label>
          <InputText
            v-model="initialValues.name"
            id="name"
            name="name"
            placeholder="e.g. Data Science Core, Growth Experiments"
            fluid
          />
        </div>

        <div class="field">
          <label for="members" class="label">Members</label>
          <MultiSelect
            v-model="membersModel"
            :options="membersList"
            :option-label="memberLabel"
            display="chip"
            filter
            input-id="members"
            placeholder="Select users and agents to add to this Orbit"
            fluid
            :pt="multiSelectPt"
          >
            <template #option="{ option }">
              <AgentName v-if="'character' in option" :agent="option" harness />
              <span v-else>{{ option.full_name || option.email }}</span>
            </template>
          </MultiSelect>
        </div>

        <div v-if="membersModel.length" class="field">
          <label class="label">Assign roles</label>
          <div class="members">
            <div v-for="member in initialValues.members" :key="member.user_id" class="member">
              <div class="member-name">{{ getMemberFullName(member.user_id) }}</div>
              <Select
                v-model="member.role"
                :aria-label="`Orbit role for ${getMemberFullName(member.user_id)}`"
                :options="memberRoleOptions"
                size="small"
              ></Select>
            </div>
            <div v-for="agent in selectedAgents" :key="agent.id" class="member">
              <AgentName :agent="agent" />
              <span class="agent-role">Agent</span>
            </div>
          </div>
        </div>

        <div class="field">
          <label for="bucket" class="label required">Bucket</label>
          <Select
            v-model="initialValues.bucket_secret_id"
            name="bucket_secret_id"
            :options="bucketsStore.buckets"
            option-label="bucket_name"
            option-value="id"
            filter
            id="bucket"
            aria-label="Bucket"
            placeholder="Select a storage bucket for this Orbit"
            fluid
            :pt="multiSelectPt"
          >
            <template #footer>
              <div v-if="!bucketsStore.buckets.length" class="select-footer">
                <d-button variant="text" as-child v-slot="slotProps" size="small">
                  <RouterLink
                    :to="{
                      name: 'organization-buckets',
                      params: { id: organizationId },
                    }"
                    :class="slotProps.class"
                  >
                    <Plus :size="14" />
                    <span>Create new bucket</span>
                  </RouterLink>
                </d-button>
              </div>
            </template>
          </Select>
        </div>

        <div class="field">
          <label for="relay" class="label">Relay</label>
          <Select
            v-model="initialValues.relay_id"
            name="relay_id"
            :options="relayOptions"
            option-label="name"
            option-value="id"
            id="relay"
            placeholder="Select a relay"
            show-clear
            fluid
            :pt="multiSelectPt"
          >
            <template #footer>
              <div v-if="!relayOptions.length" class="select-footer">
                <d-button variant="text" as-child v-slot="slotProps" size="small">
                  <RouterLink
                    :to="{
                      name: 'organization-relays',
                      params: { id: organizationId },
                    }"
                    :class="slotProps.class"
                  >
                    <Plus :size="14" />
                    <span>Add a relay</span>
                  </RouterLink>
                </d-button>
              </div>
            </template>
          </Select>
        </div>
      </div>

      <div class="checkbox">
        <Checkbox v-model="initialValues.notify" inputId="notify" binary />
        <label for="notify" class="checkbox-label"> Notify added members by email </label>
      </div>

      <Button type="submit" fluid rounded :loading="loading">Create</Button>
    </Form>
  </Dialog>
</template>

<script setup lang="ts">
import AgentName from '@/components/agents/AgentName.vue'
import { useOrbitAgentOptions } from '../useOrbitAgentOptions'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { getErrorMessage } from '@/helpers/helpers'
import type { CreateOrbitPayload, Member } from '@/lib/api/api.interfaces'
import type { DialogPassThroughOptions, MultiSelectPassThroughOptions } from 'primevue'
import { Dialog, Button, InputText, Checkbox, MultiSelect, Select, useToast } from 'primevue'
import { Form, type FormSubmitEvent } from '@primevue/forms'
import { computed, ref, watch } from 'vue'
import { useOrganizationStore } from '@/stores/organization'
import { OrbitRoleEnum } from '../orbits.interfaces'
import { useBucketsStore } from '@/stores/buckets'
import { useRelaysStore } from '@/stores/relays'
import { getRelayOptions } from '../relay-options'
import { Plus } from '@lucide/vue'
import { useOrbitsStore } from '@/stores/orbits'
import { simpleErrorToast, simpleSuccessToast } from '@/lib/primevue/data/toasts'
import { useUserStore } from '@/stores/user'
import { orbitCreatorResolver } from '@/utils/forms/resolvers'
import type { Orbit } from '@/lib/api/api.interfaces'

const emit = defineEmits<{
  created: [orbit: Orbit]
}>()

type Props = {
  organizationId: string
}

const props = defineProps<Props>()

const dialogPt: DialogPassThroughOptions = {
  root: {
    style: 'max-width: 500px; width: 100%;',
  },
  header: {
    style: 'padding: 28px;',
  },
  content: {
    style: 'padding: 0 28px 28px;',
  },
}

const multiSelectPt: MultiSelectPassThroughOptions = {
  pcFilter: {
    root: {
      class: 'p-inputtext-sm p-inputfield-sm',
    },
  },
  overlay: {
    style: 'max-width: 442px; overflow: hidden;',
  },
  optionLabel: {
    style: 'overflow: hidden; text-overflow: ellipsis;',
  },
  label: {
    style: 'display: flex; flex-wrap: nowrap; overflow-x: auto',
  },
}

const memberRoleOptions = [OrbitRoleEnum.admin, OrbitRoleEnum.member]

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
})

const visible = defineModel<boolean>('visible')
const agents = useOrbitAgentOptions(
  () => props.organizationId,
  () => visible.value,
)
type MemberOption = Member['user'] | OrganizationAgent
const membersList = computed<MemberOption[]>(() => [...people.value, ...agents.value])
function memberLabel(option: MemberOption): string {
  return 'character' in option ? option.name : option.full_name || option.email
}

const relayOptions = computed(() => getRelayOptions(relaysStore.relays))

const resolver = computed(() => orbitCreatorResolver(orbitsStore.orbitsList))

const initialValues = ref<Partial<CreateOrbitPayload>>({
  name: '',
  members: [],
  bucket_secret_id: undefined,
  relay_id: null,
  notify: true,
})
const loading = ref(false)
const membersModel = ref<MemberOption[]>([])
const selectedAgents = computed(() => membersModel.value.filter((option) => 'character' in option))

function getMemberFullName(userId: string): string {
  const person = people.value.find((member) => member.id === userId)
  return person ? memberLabel(person) : ''
}

watch(
  membersModel,
  (members) => {
    initialValues.value.members = members
      .filter((option) => !('character' in option))
      .map((member) => {
        const includedMember = initialValues.value.members?.find((m) => m.user_id === member.id)
        return includedMember || { user_id: member.id, role: OrbitRoleEnum.member }
      })
  },
  { deep: true },
)

async function onSubmit({ valid }: FormSubmitEvent) {
  if (!valid || loading.value) return
  const organizationId = props.organizationId
  try {
    loading.value = true
    const payload = {
      ...initialValues.value,
      agent_ids: selectedAgents.value.map((agent) => agent.id),
    } as CreateOrbitPayload
    const orbit = await orbitsStore.createOrbit(organizationId, payload)
    if (props.organizationId !== organizationId) return
    toast.add(simpleSuccessToast('Orbit created'))
    if (orbit) emit('created', orbit)
    visible.value = false
  } catch (e: unknown) {
    if (props.organizationId === organizationId)
      toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create orbit')))
  } finally {
    loading.value = false
  }
}

watch([visible, () => props.organizationId], ([open]) => {
  if (open) {
    membersModel.value = []
    bucketsStore.getBuckets(props.organizationId)
    relaysStore.getRelays(props.organizationId)
    initialValues.value = {
      name: '',
      members: [],
      bucket_secret_id: undefined,
      relay_id: null,
      notify: true,
    }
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
