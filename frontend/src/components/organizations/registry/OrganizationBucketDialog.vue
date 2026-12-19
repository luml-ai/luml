<template>
  <LuiDialog v-model:visible="visible" style="width: 500px; --p-dialog-header-padding: 28px">
    <template #header>
      <span class="creator-title">Add a new storage bucket</span>
    </template>
    <LuiSegmentedControl
      v-model="selectedBucketType"
      :options="selectButtonOptions"
      class="select-button"
      joined
    />
    <component :is="formComponent" @submit="create" :loading="loading" class="form-component">
      <UiInfoBlock
        v-if="props.showInfoBlock"
        title="This bucket will be added to your Organization."
        text="Find and manage it in Organization settings."
        class="info-block"
      />
    </component>
  </LuiDialog>
</template>

<script setup lang="ts">
import { BucketTypeEnum, type BucketFormData } from '@/lib/api/bucket-secrets/interfaces'
import { computed, ref } from 'vue'
import { LuiDialog, useToast, LuiSegmentedControl } from '@luml/lui'
import { BucketValidationError, useBucketsStore } from '@/stores/buckets'
import { useOrganizationStore } from '@/stores/organization'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import AzureBucketForm from './AzureBucketForm.vue'
import S3BucketForm from './S3BucketForm.vue'
import UiInfoBlock from '@/components/ui/UiInfoBlock.vue'

interface OrganizationBucketDialogProps {
  showInfoBlock?: boolean
}

const selectButtonOptions = [
  {
    label: 'S3 bucket',
    value: BucketTypeEnum.s3,
  },
  {
    label: 'Azure',
    value: BucketTypeEnum.azure,
  },
]

const organizationStore = useOrganizationStore()
const bucketsStore = useBucketsStore()
const toast = useToast()

const props = defineProps<OrganizationBucketDialogProps>()

const visible = defineModel<boolean>('visible', { default: false })
const loading = ref(false)
const selectedBucketType = ref<BucketTypeEnum>(BucketTypeEnum.s3)

const formComponent = computed(() => {
  return selectedBucketType.value === BucketTypeEnum.s3 ? S3BucketForm : AzureBucketForm
})

async function create(data: BucketFormData) {
  const organizationId = organizationStore.currentOrganization?.id
  if (!organizationId) {
    toast.add(simpleErrorToast('Current organization not found'))
    return
  }
  try {
    loading.value = true
    await bucketsStore.checkBucket(data)
    await bucketsStore.createBucket(organizationId, data)
    visible.value = false
    toast.add(simpleSuccessToast('New bucket has been added.'))
  } catch (e: unknown) {
    if (e instanceof BucketValidationError) {
      toast.add(simpleErrorToast(e.getMessage()))
    } else {
      toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to create bucket')))
    }
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.creator-title {
  font-size: 20px;
  font-weight: 600;
  text-transform: uppercase;
}

.select-button {
  margin-bottom: 12px;
}

.info-block {
  margin-bottom: 30px;
}
</style>
