<template>
  <LuiDialog
    :visible="visible"
    header="CREATE NEW LANE"
    dismissable-mask
    class="w-[600px]! rounded-lg!"
    @update:visible="emit('update:visible', $event)"
    @hide="resetForm()"
  >
    <LuiMessage v-if="forkRequired" severity="info" size="small" class="mt-1 mb-4">
      <template v-if="isFromLaneOnScreen">
        You are on step {{ flowStore.currentHeadStep }} of this lane, not its latest step. Create a
        new lane from here to make changes.
      </template>
      <template v-else>
        Lane {{ fromLane?.branch }} is on step {{ fromLane?.head_step }}, not its latest step.
        Create a new lane from there to save your changes.
      </template>
    </LuiMessage>
    <form :id="formId" @submit="submit">
      <label :for="inputId" class="inline-block mb-2 required">Name</label>
      <LuiInput
        v-model="name"
        :invalid="!!errors.name"
        :aria-describedby="errors.name ? inputId + '-error' : undefined"
        :id="inputId"
        fluid
        placeholder="Name your lane"
      />
      <LuiMessage
        v-if="errors.name"
        :id="inputId + '-error'"
        severity="error"
        size="small"
        variant="simple"
      >
        {{ errors.name }}
      </LuiMessage>
    </form>
    <template #footer>
      <LuiButton
        type="submit"
        label="Create lane"
        :loading="isSubmitting"
        :disabled="!name"
        :form="formId"
        fluid
        rounded
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiButton, LuiMessage, LuiDialog, LuiInput, useToast } from '@luml/lui'
import { computed, useId } from 'vue'
import { useForm } from 'vee-validate'
import z from 'zod'
import { errorToast, successToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'
import { NAME_REQUIRED_MESSAGE } from '@/constants/forms'
import { isValidGitBranchName, LANE_NAME_INVALID_MESSAGE } from './lanes.const'

const props = defineProps<{
  visible: boolean
  forkRequired?: boolean
  from?: string
}>()

const emit = defineEmits<{
  'update:visible': [visible: boolean]
  created: [lane: string]
}>()

const toast = useToast()

const flowStore = useFlowStore()

const formId = useId()
const inputId = useId()

const { defineField, errors, handleSubmit, isSubmitting, resetForm, submitCount } = useForm({
  initialValues: { name: '' },
  validationSchema: z.object({
    name: z
      .string()
      .min(1, { message: NAME_REQUIRED_MESSAGE })
      .max(255)
      .refine((name) => isValidGitBranchName(name), {
        message: LANE_NAME_INVALID_MESSAGE,
      })
      .superRefine((name, ctx) => {
        if (flowStore.branches.some((branch) => branch.branch === name)) {
          ctx.addIssue({
            code: 'custom',
            message: `"${name}" already exists`,
          })
        }
      }),
  }),
})
const [name] = defineField('name', () => ({ validateOnModelUpdate: submitCount.value > 0 }))

const isFromLaneOnScreen = computed(
  () => props.from === undefined || props.from === flowStore.currentBranch?.branch,
)
const fromLane = computed(() => flowStore.branches.find((branch) => branch.branch === props.from))

const submit = handleSubmit(async (values) => {
  try {
    const created = await flowStore.createLane(values.name, {
      from: props.from,
      switchTo: props.forkRequired && isFromLaneOnScreen.value,
    })
    emit('update:visible', false)
    emit('created', created)
    toast.add(successToast('Lane created successfully'))
  } catch (error) {
    toast.add(errorToast(error))
  }
})
</script>
