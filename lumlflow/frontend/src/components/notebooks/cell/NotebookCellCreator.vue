<template>
  <div>
    <LuiButton variant="text" @click="openDialog">
      <Plus :size="14" />
      New cell
    </LuiButton>
    <LuiDialog
      v-model:visible="visible"
      header="CREATE NEW CELL"
      dismissable-mask
      class="w-[600px]! rounded-lg!"
      @hide="resetForm()"
    >
      <form id="create-cell-form" @submit="submit">
        <label for="cell-name" class="inline-block mb-2 required">Name</label>
        <LuiInput
          v-model="name"
          v-bind="visible ? nameAttrs : {}"
          :invalid="!!errors.name"
          :aria-describedby="errors.name ? 'cell-name-error' : 'cell-name-hint'"
          id="cell-name"
          fluid
          placeholder="my_cell"
          class="mb-2"
        />
        <LuiMessage
          v-if="errors.name"
          id="cell-name-error"
          severity="error"
          size="small"
          variant="simple"
        >
          {{ errors.name }}
        </LuiMessage>
        <LuiMessage v-else id="cell-name-hint" severity="secondary" size="small" variant="simple">
          {{ CELL_NAME_HINT }}
        </LuiMessage>
      </form>
      <template #footer>
        <LuiButton
          type="submit"
          label="Create cell"
          :loading="isSubmitting"
          :disabled="!name"
          form="create-cell-form"
          fluid
          rounded
        />
      </template>
    </LuiDialog>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, LuiMessage, LuiDialog, LuiInput, useToast, validateAfterBlur } from '@luml/lui'
import { Plus } from '@lucide/vue'
import { ref } from 'vue'
import { useForm } from 'vee-validate'
import z from 'zod'
import { errorToast, successToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'
import { CELL_NAME_HINT, getCellNameError } from './cell.const'

const toast = useToast()

const flowStore = useFlowStore()

const { defineField, errors, handleSubmit, isSubmitting, resetForm } = useForm({
  initialValues: { name: '' },
  validationSchema: z.object({
    name: z
      .string()
      .max(255)
      .superRefine((name, ctx) => {
        const error = getCellNameError(
          name.trim(),
          flowStore.cells.map((cell) => cell.slug),
        )
        if (error) ctx.addIssue({ code: 'custom', message: error })
      }),
  }),
})
const [name, nameAttrs] = defineField('name', validateAfterBlur)

const visible = ref(false)

function openDialog(): void {
  if (!flowStore.ensureOnLaneHead()) return
  visible.value = true
}

const submit = handleSubmit(async (values) => {
  try {
    const slug = await flowStore.createCell(values.name.trim())
    flowStore.selectCell(slug)
    visible.value = false
    toast.add(successToast('Cell created successfully'))
  } catch (error) {
    toast.add(errorToast(error))
  }
})
</script>

<style scoped></style>
