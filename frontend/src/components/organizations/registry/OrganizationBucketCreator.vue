<template>
  <div>
    <Button
      :disabled="!!organizationStore.readOnlyReason"
      v-tooltip.top="organizationStore.readOnlyReason"
      @click="visible = true"
    >
      <Plus :size="14" />
      <span>New bucket</span>
    </Button>
    <OrganizationBucketDialog v-model:visible="visible" />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { Button } from 'primevue'
import { Plus } from '@lucide/vue'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationBucketDialog from './OrganizationBucketDialog.vue'

const organizationStore = useOrganizationStore()
const visible = ref(false)
</script>
