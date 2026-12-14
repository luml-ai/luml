<template>
  <LuiDialog
    v-model:visible="visible"
    header="CREATE NEW NOTEBOOK"
    dismissable-mask
    class="w-[600px]! rounded-lg!"
    @hide="resetForm()"
  >
    <form id="create-flow-form" @submit="submit">
      <label for="name" class="inline-block mb-2 required">Name</label>
      <LuiInput
        v-model="name"
        id="name"
        class="pr-0!"
        fluid
        placeholder="Name your notebook"
        :invalid="!!errors.name"
        :aria-describedby="errors.name ? 'name-error' : undefined"
      >
        <template #suffix>
          <span class="extension">{{ FLOW_FILE_EXTENSION }}</span>
        </template>
      </LuiInput>
      <LuiMessage v-if="errors.name" id="name-error" severity="error" size="small" variant="simple">
        {{ errors.name }}
      </LuiMessage>
    </form>
    <template #footer>
      <LuiButton
        type="submit"
        label="Create notebook"
        :loading="isSubmitting"
        :disabled="!name"
        form="create-flow-form"
        fluid
        rounded
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiButton, LuiDialog, LuiInput, LuiMessage, useToast } from '@luml/lui'
import { ref } from 'vue'
import { useForm } from 'vee-validate'
import z from 'zod'
import { errorToast, successToast } from '@/toasts'
import { FLOW_FILE_EXTENSION } from '@/components/workspace/workspace.const'
import { useWorkspaceStore } from '@/store/workspace'
import { NAME_REQUIRED_MESSAGE } from '@/constants/forms'

interface Props {
  existingNames?: string[]
}

const props = withDefaults(defineProps<Props>(), {
  existingNames: () => [],
})

const toast = useToast()
const workspaceStore = useWorkspaceStore()
const visible = ref(false)

const { defineField, errors, handleSubmit, isSubmitting, resetForm, submitCount } = useForm({
  initialValues: { name: '' },
  validationSchema: z.object({
    name: z
      .string()
      .min(1, { message: NAME_REQUIRED_MESSAGE })
      .max(255 - FLOW_FILE_EXTENSION.length)
      .superRefine((name, ctx) => {
        if (props.existingNames.includes(`${name}${FLOW_FILE_EXTENSION}`)) {
          ctx.addIssue({
            code: 'custom',
            message: `"${name}${FLOW_FILE_EXTENSION}" already exists`,
          })
        }
      }),
  }),
})
const [name] = defineField('name', () => ({ validateOnModelUpdate: submitCount.value > 0 }))

function open(): void {
  visible.value = true
}

defineExpose({ open })

const submit = handleSubmit(async (values) => {
  try {
    await workspaceStore.createFlow(`${values.name}${FLOW_FILE_EXTENSION}`)
    visible.value = false
    toast.add(successToast('Notebook created successfully'))
  } catch (error) {
    toast.add(errorToast(error))
  }
})
</script>

<style scoped>
.extension {
  display: flex;
  align-items: center;
  align-self: stretch;
  margin-block: calc(-1 * var(--p-inputtext-padding-y));
  padding-inline: var(--p-inputgroup-addon-padding);
  color: var(--p-inputgroup-addon-color);
  border-left: 1px solid var(--p-inputgroup-addon-border-color);
}
</style>
