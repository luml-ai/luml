<template>
  <form id="bucketForm" @submit="onSubmit" class="form">
    <div class="inputs">
      <div class="field">
        <label for="bucket_name" class="label required">Container name</label>
        <LuiInput
          v-model="bucketName"
          :invalid="!!errors.bucket_name"
          id="bucket_name"
          name="bucket_name"
          type="text"
          placeholder="Enter container name"
          fluid
        />
        <div v-if="errors.bucket_name" class="message">Please enter a valid container name</div>
      </div>
      <div class="field">
        <label for="endpoint" class="label required">Connection string</label>
        <LuiInput
          v-model="endpoint"
          :invalid="!!errors.endpoint"
          id="endpoint"
          name="endpoint"
          type="text"
          placeholder="Enter connection string"
          fluid
        />
        <div v-if="errors.endpoint" class="message">Please enter a valid connection string</div>
      </div>
    </div>

    <slot name="default"></slot>

    <LuiButton v-if="showSubmitButton" type="submit" fluid rounded :loading="loading"
      >Create</LuiButton
    >
  </form>
</template>

<script setup lang="ts">
import { BucketTypeEnum, type AzureBucketFormData } from '@/lib/api/bucket-secrets/interfaces'
import { watch, computed } from 'vue'
import { useForm } from 'vee-validate'
import { z } from 'zod'
import { LuiButton, LuiInput } from '@luml/lui'

type Props = {
  initialData?: AzureBucketFormData
  loading: boolean
  showSubmitButton?: boolean
  update?: boolean
}

type Emits = {
  submit: [AzureBucketFormData]
}

const props = withDefaults(defineProps<Props>(), {
  showSubmitButton: true,
})
const emits = defineEmits<Emits>()

const initialValues = computed(() => ({
  endpoint: props.initialData?.endpoint || '',
  bucket_name: props.initialData?.bucket_name || '',
}))

const validationSchema = computed(() => {
  const required = props.update ? z.string().optional() : z.string().min(1)
  return z.object({
    endpoint: required,
    bucket_name: required,
  })
})

const { defineField, errors, handleSubmit, resetForm } = useForm({
  initialValues: initialValues.value,
  validationSchema,
})
const [endpoint] = defineField('endpoint')
const [bucketName] = defineField('bucket_name')

watch(initialValues, (values) => resetForm({ values }))

const onSubmit = handleSubmit((values): void => {
  const formData: AzureBucketFormData = {
    type: BucketTypeEnum.azure,
    endpoint: values.endpoint || initialValues.value.endpoint,
    bucket_name: values.bucket_name || initialValues.value.bucket_name,
  }
  emits('submit', formData)
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
}
.inputs {
  display: flex;
  flex-direction: column;
  margin-bottom: 20px;
  gap: 12px;
  flex: 1 1 auto;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.label {
  align-self: flex-start;
  font-size: 14px;
  line-height: 1.5;
  display: flex;
  align-items: center;
  gap: 8px;
}
.field--protocol {
  flex-direction: row;
  gap: 12px;
  margin-bottom: 28px;
}
.message {
  font-size: 12px;
  line-height: 1.75;
}
@media (max-width: 768px) {
  .tooltip-icon {
    display: none;
  }
}
</style>
