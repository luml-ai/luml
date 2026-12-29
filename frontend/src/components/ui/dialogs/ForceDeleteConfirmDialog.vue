<template>
  <LuiDialog
    v-model:visible="visible"
    modal
    :draggable="false"
    :header="title"
    :style="{ width: '348px' }"
  >
    <div>
      <p class="text" v-html="text"></p>
      <LuiInput v-model="input" placeholder="delete" fluid size="small" />
    </div>
    <template #footer>
      <LuiButton @click="visible = false" :disabled="loading">cancel</LuiButton>
      <LuiButton v-if="secondaryActionLabel" :disabled="loading" @click="$emit('secondaryAction')">
        {{ secondaryActionLabel }}
      </LuiButton>
      <LuiButton
        severity="warn"
        variant="outlined"
        :disabled="confirmDisabled || loading"
        :loading="loading"
        @click="$emit('confirm')"
      >
        force delete
      </LuiButton>
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiButton, LuiDialog, LuiInput } from '@luml/lui'
import { computed, ref, watch } from 'vue'

type Props = {
  title: string
  text: string
  loading: boolean
  secondaryActionLabel?: string
}

type Emits = {
  confirm: []
  secondaryAction: []
}

defineProps<Props>()

defineEmits<Emits>()

const visible = defineModel<boolean>('visible')

const input = ref('')

const confirmDisabled = computed(() => {
  return input.value !== 'delete'
})

watch(visible, (val) => {
  if (val) return
  input.value = ''
})
</script>

<style scoped>
.text {
  font-size: 14px;
  line-height: 1.63;
  margin-bottom: 22px;
}
</style>
