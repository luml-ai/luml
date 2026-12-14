<template>
  <LuiDialog
    v-model:visible="visible"
    header="CREATE A NEW ORBIT"
    style="width: 500px; --p-dialog-header-padding: 28px"
  >
    <form novalidate @submit="onSubmit">
      <div class="inputs">
        <LuiField v-slot="{ field }" name="name" class="field" :validate-on-value-update="false">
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
            placeholder="Select members to add to this Orbit"
            fluid
          />
        </div>

        <div v-if="members.length" class="field">
          <label class="label">Assign roles</label>
          <div class="members">
            <div v-for="member in members" :key="member.user_id" class="member">
              <div class="member-name">{{ getMemberFullName(member.user_id) }}</div>
              <LuiSelect
                v-model="member.role"
                :aria-label="'Role for ' + getMemberFullName(member.user_id)"
                :options="memberRoleOptions"
                size="small"
              />
            </div>
          </div>
        </div>

        <LuiField
          v-slot="{ field }"
          name="bucket_secret_id"
          class="field"
          :validate-on-value-update="false"
        >
          <label for="bucket" class="label required">Bucket</label>
          <LuiSelect
            v-bind="field"
            :options="bucketOptions"
            searchable
            id="bucket"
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

        <LuiField
          v-slot="{ field }"
          name="relay_id"
          class="field"
          :validate-on-value-update="false"
        >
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
import { computed, watch } from 'vue'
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

const memberOptions = computed(() => {
  if (!organizationStore.organizationDetails) return []
  return organizationStore.organizationDetails.members
    .map((member) => member.user)
    .filter((user) => user.id !== userStore.getUserId)
    .map((user) => ({ label: user.full_name, value: user.id }))
})

const visible = defineModel<boolean>('visible')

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
const memberIds = computed({
  get: () => members.value.map((member) => member.user_id),
  set: (ids: string[]) => {
    members.value = ids.map(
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
  try {
    const orbit = await orbitsStore.createOrbit(props.organizationId, payload)
    toast.add(simpleSuccessToast('Orbit created'))
    if (orbit) emit('created', orbit)
    visible.value = false
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create orbit')))
  }
})

watch(visible, (val) => {
  if (val) {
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
.select-footer {
  padding: 4px 12px;
  border-top: 1px solid var(--p-divider-border-color);
}
</style>
