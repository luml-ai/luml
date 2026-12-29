<template>
  <div>
    <LuiButton
      :disabled="!!organizationStore.readOnlyReason"
      v-tooltip.top="organizationStore.readOnlyReason"
      @click="visible = true"
    >
      <Plus :size="14" />
      <span>New bucket</span>
    </LuiButton>
    <OrganizationBucketDialog v-model:visible="visible" />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { LuiButton } from '@luml/lui'
import { Plus } from '@lucide/vue'
import { useOrganizationStore } from '@/stores/organization'
import OrganizationBucketDialog from './OrganizationBucketDialog.vue'

const organizationStore = useOrganizationStore()
const visible = ref(false)
</script>
