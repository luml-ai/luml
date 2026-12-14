<template>
  <div @click.stop>
    <LuiPopover v-model:open="popoverOpen" :arrow="false" @hide="resetForm()" class="w-80">
      <template #trigger>
        <LuiButton
          v-tooltip.top="'Mark as point'"
          variant="outlined"
          severity="secondary"
          class="point-button"
          aria-label="Mark as point"
        >
          <template #icon>
            <Flag :size="14" />
          </template>
        </LuiButton>
      </template>
      <form class="form" @submit="submit">
        <div>
          <label for="point-name" class="inline-block mb-2 required">Name</label>
          <LuiInput
            v-model="name"
            :invalid="!!errors.name"
            :aria-describedby="errors.name ? 'point-name-error' : undefined"
            id="point-name"
            fluid
            placeholder="Name this point"
          />
          <LuiMessage
            v-if="errors.name"
            id="point-name-error"
            severity="error"
            size="small"
            variant="simple"
          >
            {{ errors.name }}
          </LuiMessage>
        </div>
        <LuiButton
          type="submit"
          label="Create Point"
          :loading="isSubmitting"
          :disabled="!name.trim()"
          fluid
          rounded
        />
      </form>
    </LuiPopover>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, LuiMessage, LuiInput, LuiPopover, useToast } from '@luml/lui'
import { Flag } from '@lucide/vue'
import { ref } from 'vue'
import { useForm } from 'vee-validate'
import z from 'zod'
import { errorToast, successToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'
import { NAME_REQUIRED_MESSAGE } from '@/constants/forms'

const props = defineProps<{ step: number }>()

const toast = useToast()

const flowStore = useFlowStore()

const popoverOpen = ref(false)
const { defineField, errors, handleSubmit, isSubmitting, resetForm, submitCount } = useForm({
  initialValues: { name: '' },
  validationSchema: z.object({
    name: z.string().trim().min(1, { message: NAME_REQUIRED_MESSAGE }).max(255),
  }),
})
const [name] = defineField('name', () => ({ validateOnModelUpdate: submitCount.value > 0 }))

const submit = handleSubmit(async (values) => {
  try {
    await flowStore.createPoint(values.name, props.step)
    popoverOpen.value = false
    toast.add(successToast('Point created successfully'))
  } catch (error) {
    toast.add(errorToast(error))
  }
})
</script>

<style scoped>
@reference "@/assets/css/index.css";

.form {
  @apply flex flex-col gap-4;
}
.point-button {
  @apply w-8 h-8 p-0 text-primary! border-(--p-highlight-color)! bg-(--p-content-background)!;
}
</style>
