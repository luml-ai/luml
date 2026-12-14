<template>
  <LuiDrawer
    visible
    max-width="462px"
    :title="kind === 'group' ? 'Group settings' : 'Experiment settings'"
    :icon="Bolt"
    @update:visible="emit('close')"
  >
    <form :id="formId" class="flex flex-col gap-5" novalidate @submit="onSubmit">
      <LuiField v-slot="{ field }" name="name" label="Name">
        <LuiInput v-bind="field" fluid :placeholder="'Name your ' + kind" />
      </LuiField>
      <LuiField v-slot="{ field }" name="description" label="Description">
        <LuiInput v-bind="field" fluid :placeholder="'Describe your ' + kind" />
      </LuiField>
      <LuiField v-slot="{ field }" name="tags" label="Tags">
        <LuiTagsInput v-bind="field" :items="[]" placeholder="Select tags" />
      </LuiField>
    </form>
    <template #footer>
      <div class="flex gap-2 justify-between w-full">
        <LuiButton
          :label="'delete ' + kind"
          severity="warn"
          variant="outlined"
          @click="emit('delete')"
        />
        <LuiButton label="save changes" type="submit" :form="formId" :loading="isSubmitting" />
      </div>
    </template>
  </LuiDrawer>
</template>

<script setup lang="ts">
import { Bolt } from '@lucide/vue'
import { LuiButton, LuiDrawer, LuiField, LuiInput, LuiTagsInput, useToast } from '@luml/lui'
import { useForm } from 'vee-validate'
import { useId } from 'vue'
import { errorToast } from '@/toasts'
import { experimentSchema } from './resolvers/experiment'

interface Settings {
  name: string
  description: string
  tags: string[]
}

const props = defineProps<{
  kind: 'experiment' | 'group'
  record: { id: string; name: string; description: string | null; tags: string[] | null }
  save: (id: string, values: Settings) => Promise<void>
}>()
const emit = defineEmits<{ close: []; delete: [] }>()
const formId = useId()
const toast = useToast()
const { handleSubmit, isSubmitting } = useForm({
  validationSchema: experimentSchema,
  initialValues: {
    name: props.record.name,
    description: props.record.description ?? '',
    tags: props.record.tags ?? [],
  },
})

const onSubmit = handleSubmit(async ({ name, description, tags }) => {
  try {
    await props.save(props.record.id, { name, description: description ?? '', tags: tags ?? [] })
  } catch (error) {
    toast.add(errorToast(error))
  }
})
</script>
