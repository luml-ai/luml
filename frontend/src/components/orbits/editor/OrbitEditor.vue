<template>
  <UiDialogRight
    v-model:visible="visible"
    :icon="Orbit"
    title="orbit settings"
    :footer-actions="footerActions"
  >
    <form id="orbit-edit-form" class="form" novalidate @submit="saveChanges">
      <LuiField v-slot="{ field }" class="form-item" name="name">
        <label for="name" class="label">Name</label>
        <LuiInput v-bind="field" id="name" fluid />
      </LuiField>
      <LuiField v-slot="{ field }" class="form-item" name="bucket_secret_id">
        <label for="bucket" class="label">Bucket</label>
        <LuiSelect v-bind="field" disabled :options="bucketOptions" id="bucket" fluid />
        <p class="message">
          Please contact <a href="mailto:contact@dataforce.solutions" class="link">Support</a> to
          change the bucket
        </p>
      </LuiField>
      <LuiField v-slot="{ field }" class="form-item" name="relay_id">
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
                :to="{ name: 'organization-relays', params: { id: orbit.organization_id } }"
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
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import {
  PermissionEnum,
  type Orbit as OrbitType,
  type UpdateOrbitPayload,
} from '@/lib/api/api.interfaces'
import { computed, ref, watch } from 'vue'
import { LuiButton, LuiField, LuiInput, LuiSelect, useToast, useConfirm } from '@luml/lui'
import { Orbit, Plus } from '@lucide/vue'
import { useForm } from 'vee-validate'
import { z } from 'zod'
import { useBucketsStore } from '@/stores/buckets'
import { useRelaysStore } from '@/stores/relays'
import { getRelayOptions } from '../relay-options'
import { useOrbitsStore } from '@/stores/orbits'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { deleteOrbitConfirmOptions } from '@/constants/confirm'
import type { FooterActions, FooterButton } from '@/components/ui/dialogs/UiDialogRight.vue'
import UiDialogRight from '@/components/ui/dialogs/UiDialogRight.vue'

const schema = z.object({
  name: z.string().min(1).max(100),
  bucket_secret_id: z.string(),
  relay_id: z.string().nullable(),
})

type Props = {
  orbit: OrbitType
}

const props = defineProps<Props>()

const visible = defineModel<boolean>('visible')

const bucketsStore = useBucketsStore()
const relaysStore = useRelaysStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
const confirm = useConfirm()

const initialValues = computed(() => ({
  name: props.orbit.name,
  bucket_secret_id: props.orbit.bucket_secret_id,
  relay_id: props.orbit.relay_id ?? null,
}))

const { handleSubmit, resetForm, isSubmitting } = useForm({
  validationSchema: schema,
  initialValues: initialValues.value,
})

const bucketOptions = computed(() =>
  bucketsStore.buckets.map((bucket) => ({ label: bucket.bucket_name, value: bucket.id })),
)
const relayOptions = computed(() => getRelayOptions(relaysStore.relays, props.orbit.relay_id))

const leftButton = computed<FooterButton | undefined>(() => {
  if (props.orbit.permissions?.orbit?.includes(PermissionEnum.delete)) {
    return {
      props: {
        label: 'Delete Orbit',
        severity: 'warn',
        variant: 'outlined',
        loading: loading.value,
        onClick: onDeleteClick,
      },
    }
  }
  return undefined
})

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: leftButton.value,
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'orbit-edit-form',
        loading: loading.value,
        disabled: loading.value,
      },
    },
  }
})

const deleting = ref(false)
const loading = computed(() => deleting.value || isSubmitting.value)

const saveChanges = handleSubmit(async (formValues) => {
  try {
    const payload: UpdateOrbitPayload = {
      id: props.orbit.id,
      name: formValues.name,
      bucket_secret_id: formValues.bucket_secret_id,
      relay_id: formValues.relay_id ?? null,
    }
    await orbitsStore.updateOrbit(props.orbit.organization_id, payload)
    toast.add(simpleSuccessToast('Orbit info successfully updated'))
    visible.value = false
  } catch {
    toast.add(simpleErrorToast('Failed to update orbit'))
  }
})

function onDeleteClick(): void {
  confirm.require(deleteOrbitConfirmOptions(deleteOrbit))
}

async function deleteOrbit(): Promise<void> {
  try {
    deleting.value = true
    await orbitsStore.deleteOrbit(props.orbit.organization_id, props.orbit.id)
    toast.add(simpleSuccessToast('Orbit successfully deleted'))
    visible.value = false
  } catch {
    toast.add(simpleErrorToast('Failed to delete orbit'))
  } finally {
    deleting.value = false
  }
}

watch(
  [visible, initialValues],
  ([open, values]) => {
    if (!open) return
    resetForm({ values })
    bucketsStore.getBuckets(props.orbit.organization_id)
    relaysStore.getRelays(props.orbit.organization_id)
  },
  { immediate: true },
)
</script>

<style scoped>
.dialog-title {
  font-weight: 500;
  font-size: 16px;
  text-transform: uppercase;
  display: flex;
  gap: 8px;
  align-items: center;
}
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.form-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.label {
  font-weight: 500;
  align-self: flex-start;
}
.message {
  font-size: 12px;
}
.select-footer {
  padding: 4px 12px;
  border-top: 1px solid var(--p-divider-border-color);
}
</style>
