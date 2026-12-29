<template>
  <div class="content">
    <LuiAvatar size="xlarge" :label="avatarLabel" />
    <form @submit="onFormSubmit" class="body">
      <label for="name" class="label">Name</label>
      <LuiInput
        v-model="name"
        v-bind="nameAttrs"
        :invalid="!!errors.name"
        name="name"
        id="name"
        class="input"
      />
      <LuiButton type="submit" rounded fluid :loading="loading">Create</LuiButton>
    </form>
  </div>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import { LuiInput, LuiButton, LuiAvatar, useToast, validateAfterBlur } from '@luml/lui'
import { computed } from 'vue'
import { useForm } from 'vee-validate'
import { z } from 'zod'
import { useOrganizationStore } from '@/stores/organization'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'

type Emits = {
  close: []
}

const emits = defineEmits<Emits>()

const organizationStore = useOrganizationStore()
const toast = useToast()

const {
  defineField,
  errors,
  handleSubmit,
  isSubmitting: loading,
} = useForm({
  initialValues: { name: '' },
  validationSchema: z.object({ name: z.string().min(3).max(100) }),
})
const [name, nameAttrs] = defineField('name', validateAfterBlur)

const avatarLabel = computed(() => {
  return name.value.charAt(0).toUpperCase()
})

const onFormSubmit = handleSubmit(async (values): Promise<void> => {
  try {
    await organizationStore.createOrganization(values)
    toast.add(simpleSuccessToast('All changes have been saved.'))
    emits('close')
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Could not create organization')))
  }
})
</script>

<style scoped>
.body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.label {
  font-weight: 500;
}
.input {
  margin-bottom: 28px;
}
</style>
