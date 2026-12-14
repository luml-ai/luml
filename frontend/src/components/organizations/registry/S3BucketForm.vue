<template>
  <form id="bucketForm" @submit="onSubmit">
    <div class="inputs">
      <div class="field">
        <label for="endpoint" class="label required">Endpoint</label>
        <LuiInput
          v-model="endpoint"
          v-bind="endpointAttrs"
          :invalid="!!errors.endpoint"
          id="endpoint"
          name="endpoint"
          type="text"
          placeholder="e.g. s3.amazonaws.com"
          fluid
        />
        <LuiFieldError
          :message="errors.endpoint && 'Please enter a valid endpoint URL'"
          class="message"
          spaced
        />
      </div>
      <div class="field">
        <label for="bucket_name" class="label required">Bucket name</label>
        <LuiInput
          v-model="bucketName"
          v-bind="bucketNameAttrs"
          :invalid="!!errors.bucket_name"
          id="bucket_name"
          name="bucket_name"
          type="text"
          placeholder="e.g. luml-storage"
          fluid
        />
        <LuiFieldError
          :message="errors.bucket_name && 'Please enter a name for the bucket'"
          class="message"
          spaced
        />
      </div>
      <div class="field">
        <label for="access_key" class="label">Access key</label>
        <LuiInput
          v-model="accessKey"
          id="access_key"
          name="access_key"
          type="text"
          placeholder="Enter access key"
          fluid
        />
      </div>
      <div class="field">
        <label for="secret_key" class="label">Secret key</label>
        <LuiInput
          v-model="secretKey"
          id="secret_key"
          name="secret_key"
          type="password"
          placeholder="Enter secret key"
          fluid
        />
      </div>
      <div class="field">
        <label for="region" class="label required">
          Region
          <div
            v-tooltip.left="'If your provider doesn’t require a region, you may enter any value.'"
          >
            <circle-help :size="15" class="tooltip-icon" />
          </div>
        </label>
        <LuiInput
          v-model="region"
          v-bind="regionAttrs"
          :invalid="!!errors.region"
          id="region"
          name="region"
          type="text"
          placeholder="e.g. us-west-2"
          fluid
        />
      </div>
    </div>

    <div class="field field--protocol">
      <label for="secure" class="label">Secure (http/https)</label>
      <LuiSwitch v-model="secure" name="secure" id="secure" />
    </div>

    <slot name="default"></slot>

    <LuiButton v-if="showSubmitButton" type="submit" fluid rounded :loading="loading"
      >Create</LuiButton
    >
  </form>
</template>

<script setup lang="ts">
import { BucketTypeEnum, type S3BucketFormData } from '@/lib/api/bucket-secrets/interfaces'
import { watch, computed } from 'vue'
import { useForm } from 'vee-validate'
import { z } from 'zod'
import { LuiButton, LuiInput, LuiSwitch, LuiFieldError, validateAfterBlur } from '@luml/lui'
import { CircleHelp } from '@lucide/vue'

type Props = {
  initialData?: S3BucketFormData
  loading: boolean
  showSubmitButton?: boolean
  update?: boolean
}

type Emits = {
  submit: [S3BucketFormData]
}

const props = withDefaults(defineProps<Props>(), {
  showSubmitButton: true,
})
const emits = defineEmits<Emits>()

const initialValues = computed(() => ({
  endpoint: props.initialData?.endpoint || '',
  bucket_name: props.initialData?.bucket_name || '',
  access_key: props.initialData?.access_key || '',
  secret_key: props.initialData?.secret_key || '',
  session_token: props.initialData?.session_token || '',
  secure: props.initialData?.secure ?? true,
  region: props.initialData?.region || '',
}))

const validationSchema = computed(() => {
  const required = props.update ? z.string().optional() : z.string().min(1)
  return z.object({
    endpoint: required,
    bucket_name: required,
    access_key: z.string(),
    secret_key: z.string(),
    session_token: z.string(),
    secure: z.boolean(),
    region: required,
  })
})

const { defineField, errors, handleSubmit, resetForm } = useForm({
  initialValues: initialValues.value,
  validationSchema,
})
const [endpoint, endpointAttrs] = defineField('endpoint', validateAfterBlur)
const [bucketName, bucketNameAttrs] = defineField('bucket_name', validateAfterBlur)
const [accessKey] = defineField('access_key')
const [secretKey] = defineField('secret_key')
const [region, regionAttrs] = defineField('region', validateAfterBlur)
const [secure] = defineField('secure')

watch(initialValues, (values) => resetForm({ values }))

const onSubmit = handleSubmit((values): void => {
  const formData: S3BucketFormData = {
    type: BucketTypeEnum.s3,
    endpoint: values.endpoint || initialValues.value.endpoint,
    bucket_name: values.bucket_name || initialValues.value.bucket_name,
    region: values.region || initialValues.value.region,
    secure: values.secure,
  }
  for (const key of ['access_key', 'secret_key', 'session_token'] as const) {
    if (!props.update || values[key].trim()) formData[key] = values[key]
  }
  emits('submit', formData)
})
</script>

<style scoped>
.inputs {
  display: flex;
  flex-direction: column;
  margin-bottom: 20px;
  gap: 12px;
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
