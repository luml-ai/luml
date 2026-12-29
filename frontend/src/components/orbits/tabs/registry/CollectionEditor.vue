<template>
  <UiDialogRight
    v-model:visible="visible"
    :icon="Bolt"
    title="Collection settings"
    :footer-actions="footerActions"
  >
    <form id="collection-edit-form" class="form" novalidate @submit="saveChanges">
      <LuiField v-slot="{ field }" name="name" class="form-item">
        <label for="name" class="label">Name</label>
        <LuiInput v-bind="field" id="name" />
      </LuiField>
      <LuiField v-slot="{ field }" name="description" class="form-item">
        <label for="description" class="label">Description</label>
        <LuiTextarea
          v-bind="field"
          id="description"
          placeholder="Describe your collection"
          style="height: 72px; resize: none"
        />
      </LuiField>
      <LuiField v-slot="{ field }" name="tags" class="form-item">
        <label for="tags" class="label">Tags</label>
        <LuiTagsInput
          v-bind="field"
          id="tags"
          placeholder="Type to add tags"
          suggest-on-input
          searchable
          :items="existingTags"
        />
      </LuiField>
    </form>
  </UiDialogRight>
</template>

<script setup lang="ts">
import { getErrorMessage } from '@/helpers/helpers'
import type { OrbitCollection } from '@/lib/api/orbit-collections/interfaces'
import { computed, ref, watch } from 'vue'
import { LuiInput, LuiField, LuiTextarea, LuiTagsInput, useToast, useConfirm } from '@luml/lui'
import { Bolt } from '@lucide/vue'
import { useForm } from 'vee-validate'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { deleteCollectionConfirmOptions } from '@/constants/confirm'
import { useCollectionsStore } from '@/stores/collections'
import { collectionEditorResolver } from '@/utils/forms/resolvers'
import { useOrbitsStore } from '@/stores/orbits'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { FooterActions, FooterButton } from '@/components/ui/dialogs/UiDialogRight.vue'
import UiDialogRight from '@/components/ui/dialogs/UiDialogRight.vue'

type Props = {
  data: OrbitCollection
}

const props = defineProps<Props>()

const visible = defineModel<boolean>('visible')

const toast = useToast()
const confirm = useConfirm()
const collectionsStore = useCollectionsStore()
const orbitsStore = useOrbitsStore()

const initialValues = () => ({
  name: props.data.name,
  description: props.data.description,
  tags: Array.isArray(props.data.tags) ? [...props.data.tags] : [],
})
const { handleSubmit, values, resetForm } = useForm<ReturnType<typeof initialValues>>({
  validationSchema: collectionEditorResolver,
  initialValues: initialValues(),
})
const loading = ref(false)
const existingTags = computed(() => {
  const tagsSet = collectionsStore.collectionsList.reduce((acc: Set<string>, item) => {
    if (!Array.isArray(item.tags)) return acc
    item.tags.forEach((tag) => acc.add(tag))
    return acc
  }, new Set<string>())
  return Array.from(tagsSet)
})

const leftButton = computed<FooterButton | undefined>(() => {
  if (orbitsStore.getCurrentOrbitPermissions?.collection.includes(PermissionEnum.delete)) {
    return {
      props: {
        label: 'Delete collection',
        severity: 'warn',
        variant: 'outlined',
        loading: loading.value,
        onClick: onDeleteClick,
      },
    }
  }
  return undefined
})

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: leftButton.value,
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'collection-edit-form',
        loading: loading.value,
        disabled: loading.value,
      },
    },
  }
})

const saveChanges = handleSubmit(async () => {
  try {
    loading.value = true
    await collectionsStore.updateCollection(props.data.id, { ...values })
    toast.add(simpleSuccessToast('Collection successfully updated'))
    visible.value = false
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to update collection')))
  } finally {
    loading.value = false
  }
})
function onDeleteClick() {
  confirm.require(deleteCollectionConfirmOptions(deleteCollection))
}
async function deleteCollection() {
  try {
    loading.value = true
    await collectionsStore.deleteCollection(props.data.id)
    toast.add(simpleSuccessToast(`Collection “${props.data.name}” was removed from the Registry.`))
    visible.value = false
  } catch {
    toast.add(simpleErrorToast('Failed to delete collection'))
  } finally {
    loading.value = false
  }
}

watch(visible, (open) => {
  if (open) resetForm({ values: initialValues() })
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.form-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.label {
  font-weight: 500;
  align-self: flex-start;
}
</style>
