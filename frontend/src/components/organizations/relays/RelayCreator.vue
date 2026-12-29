<template>
  <div>
    <LuiButton
      :disabled="!!organizationStore.readOnlyReason"
      v-tooltip.top="organizationStore.readOnlyReason"
      @click="visible = true"
    >
      <Plus :size="14" />
      <span>New relay</span>
    </LuiButton>
    <LuiDialog v-model:visible="visible" style="width: 500px; --p-dialog-header-padding: 28px">
      <template #header>
        <span class="creator-title">Add a relay</span>
      </template>
      <RelayForm v-model="formData" form-id="relayCreateForm" @submit="create" />
      <LuiButton
        type="submit"
        form="relayCreateForm"
        fluid
        rounded
        :loading="loading"
        class="submit"
      >
        Create
      </LuiButton>
    </LuiDialog>
    <RelayTokenDialog v-if="token" :token="token" @close="token = null" />
  </div>
</template>

<script setup lang="ts">
import type { RelayCreatePayload } from '@/lib/api/relays/interfaces'
import { ref } from 'vue'
import { LuiButton, LuiDialog, useToast } from '@luml/lui'
import { Plus } from '@lucide/vue'
import { useRelaysStore } from '@/stores/relays'
import { useOrganizationStore } from '@/stores/organization'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import RelayForm from './RelayForm.vue'
import RelayTokenDialog from './RelayTokenDialog.vue'

type Props = {
  organizationId: string
}

const props = defineProps<Props>()
const relaysStore = useRelaysStore()
const organizationStore = useOrganizationStore()
const toast = useToast()

const visible = ref(false)
const loading = ref(false)
const token = ref<string | null>(null)
const formData = ref<RelayCreatePayload>({ label: '', base_domain: '', agent_url: '' })

async function create() {
  try {
    loading.value = true
    token.value = await relaysStore.createRelay(props.organizationId, { ...formData.value })
    visible.value = false
    formData.value = { label: '', base_domain: '', agent_url: '' }
    toast.add(simpleSuccessToast('New relay has been added.'))
  } catch (error: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to create relay')))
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
.submit {
  margin-top: 20px;
}
</style>
