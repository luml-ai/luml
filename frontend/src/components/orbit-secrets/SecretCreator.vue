<template>
  <LuiDialog
    v-model:visible="visible"
    style="width: 500px; --p-dialog-header-padding: 28px; --p-dialog-title-font-size: 20px"
  >
    <template #header><span style="text-transform: uppercase">Create a new secret</span></template>
    <form class="form" novalidate @submit="onSubmit">
      <LuiField v-slot="{ field }" name="name" class="form-item">
        <label for="name" class="label required">Name</label>
        <LuiInput v-bind="field" id="name" placeholder="Name your secret key" fluid />
      </LuiField>

      <LuiField v-slot="{ field }" name="value" class="form-item">
        <label for="value" class="label required">Secret key</label>
        <LuiInput
          v-bind="field"
          id="value"
          type="password"
          placeholder="Enter secret key"
          toggle-mask
          fluid
        />
      </LuiField>

      <LuiField v-slot="{ field }" name="tags" class="form-item">
        <label for="tags" class="label">Tags</label>
        <LuiTagsInput
          v-bind="field"
          id="tags"
          placeholder="Type to add tags"
          :items="secretsStore.existingTags"
          searchable
        />
      </LuiField>
      <LuiButton type="submit" fluid rounded :loading="isSubmitting">Create</LuiButton>
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import { LuiDialog, LuiButton, LuiField, LuiInput, LuiTagsInput, useToast } from '@luml/lui'
import { useForm } from 'vee-validate'
import { watch } from 'vue'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { useSecretsStore } from '@/stores/orbit-secrets'
import type { CreateSecretPayload } from '@/lib/api/orbit-secrets/interfaces'
import { createSecretSchema } from '@/utils/forms/schemas'
import { useOrbitsStore } from '@/stores/orbits'

type Props = {
  organizationId?: string
  orbitId?: string
}

const props = defineProps<Props>()
const visible = defineModel<boolean>('visible')

const secretsStore = useSecretsStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
const { handleSubmit, values, isSubmitting, resetForm } = useForm({
  validationSchema: createSecretSchema,
  initialValues: { name: '', value: '', tags: [] } satisfies CreateSecretPayload,
})

function getRequestInfo(): { organizationId: string; orbitId: string } | undefined {
  if (props.organizationId && props.orbitId) {
    return { organizationId: props.organizationId, orbitId: props.orbitId }
  }
  const orbit = orbitsStore.currentOrbitDetails
  if (orbit?.organization_id && orbit?.id) {
    return { organizationId: orbit.organization_id, orbitId: orbit.id }
  }
}

const onSubmit = handleSubmit(async () => {
  try {
    const req = getRequestInfo()
    if (!req) throw new Error('Orbit info is missing')

    // Validate trimmed text but preserve whitespace in the submitted key.
    await secretsStore.addSecret(req.organizationId, req.orbitId, { ...values })
    visible.value = false
    toast.add(simpleSuccessToast('Secret created successfully'))
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create secret')))
  }
})

watch(visible, () => resetForm())
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 15px;
}

.form-item {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.label {
  font-weight: 400;
  align-self: flex-start;
}

.form-item:last-of-type {
  margin-bottom: 29px;
}
</style>
