<template>
  <form class="form" novalidate @submit="onFormSubmit">
    <LuiField
      v-slot="{ field }"
      name="fullname"
      :validate-on-value-update="false"
      :label="updateMode ? 'New name' : 'Name'"
    >
      <LuiInput v-bind="field" placeholder="Instance name" fluid />
    </LuiField>
    <LuiButton
      type="submit"
      :loading="loading"
      :label="updateMode ? 'Confirm' : 'Create'"
      rounded
    />
  </form>
</template>
<script setup lang="ts">
import { LuiButton, LuiField, LuiInput } from '@luml/lui'
import { useForm } from 'vee-validate'
import { z } from 'zod'
type Props = {
  updateMode?: true
  initialData?: { fullname?: string }
  loading?: boolean
}
type Emits = {
  submit: [{ fullname: string }]
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const { handleSubmit } = useForm({
  initialValues: { fullname: props.initialData?.fullname ?? '' },
  validationSchema: z.object({ fullname: z.string().min(3) }),
})
const onFormSubmit = handleSubmit(({ fullname }) => emit('submit', { fullname }))
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 28px;
}
</style>
