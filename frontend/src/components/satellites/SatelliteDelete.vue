<template>
  <LuiDialog v-model:visible="visible" header="Unpair this satellite?" :style="{ width: '350px' }">
    <div>
      <p class="text">This action will unpair the satellite {{ name }} from your orbit.</p>
      <div class="checkbox-wrapper">
        <LuiCheckbox v-model="accept" id="deleteAccept" />
        <label for="deleteAccept">Yes, unpair this satellite</label>
      </div>
    </div>
    <template #footer>
      <LuiButton @click="visible = false" :disabled="loading">Cancel</LuiButton>
      <LuiButton
        severity="warn"
        variant="outlined"
        :disabled="!accept"
        :loading="loading"
        @click="deleteSatellite"
      >
        Unpair
      </LuiButton>
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { LuiDialog, LuiButton, LuiCheckbox, useToast } from '@luml/lui'
import { useSatellitesStore } from '@/stores/satellites'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'

type Props = {
  organizationId: string
  orbitId: string
  satelliteId: string
  name: string
}

type Emits = {
  delete: []
}

const props = defineProps<Props>()
const emits = defineEmits<Emits>()

const visible = defineModel<boolean>('visible')
const toast = useToast()
const satellitesStore = useSatellitesStore()
const loading = ref(false)
const accept = ref(false)

async function deleteSatellite() {
  try {
    loading.value = true
    await satellitesStore.deleteSatellite(props.organizationId, props.orbitId, props.satelliteId)
    toast.add(simpleSuccessToast(`Satellite "${props.name}" deleted successfully.`))
    emits('delete')
    visible.value = false
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Could not unpair satellite')))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.text {
  margin-bottom: 14px;
}

.checkbox-wrapper {
  display: flex;
  align-items: center;
  gap: 7px;
}
</style>
