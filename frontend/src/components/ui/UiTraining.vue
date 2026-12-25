<template>
  <d-dialog
    :visible="modelValue"
    modal
    :closable="false"
    :closeOnEscape="false"
    @update:visible="(event: boolean) => $emit('update:modelValue', event)"
  >
    <template #container>
      <div class="wrapper">
        <div class="loader">
          <ui-loader />
        </div>
        <div class="content">
          <h2 class="title">Training in progress...</h2>
          <div class="text">
            Training duration may vary depending on the volume of data, typically ranging from 1 to
            10 minutes.
          </div>
          <progress-bar mode="indeterminate" style="height: 6px" />
          <div v-if="isCancelAvailable" class="actions">
            <d-button label="cancel" @click="$emit('cancel')" />
          </div>
        </div>
      </div>
    </template>
  </d-dialog>
</template>

<script setup lang="ts">
import { ProgressBar } from 'primevue'
import UiLoader from '@/components/ui/UiLoader.vue'

type Props = {
  modelValue: boolean
  isCancelAvailable?: boolean
}
defineEmits<{
  (e: 'cancel'): void
  (e: 'update:modelValue', value: boolean): void
}>()

defineProps<Props>()
</script>

<style scoped>
.wrapper {
  padding: 36px;
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  align-items: center;
  gap: 32px;
  width: min(790px, 92vw);
}
.loader {
  width: 160px;
  justify-self: center;
}
.title {
  margin-bottom: 12px;
  font-size: 24px;
  font-weight: 600;
  line-height: 1.2;
  letter-spacing: -0.025em;
}
.text {
  margin-bottom: 28px;
  color: var(--p-text-muted-color);
  font-size: 16px;
  line-height: 1.25;
}
.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 40px;
}
@media (max-width: 640px) {
  .wrapper {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
    padding: 22px;
  }
  .loader {
    width: 128px;
  }
  .title {
    font-size: 21px;
  }
  .text {
    font-size: 15px;
    margin-bottom: 20px;
  }
}
</style>
