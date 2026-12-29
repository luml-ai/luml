<template>
  <div class="manual-wrapper disabled">
    <div class="inputs">
      <PredictionInputs :names="inputNames" />
    </div>
    <LuiButton
      label="Predict"
      type="submit"
      fluid
      rounded
      :disabled="isPredictButtonDisabled"
      @click="submit"
    />
    <LuiTextarea
      class="prediction"
      id="prediction"
      v-model="prediction"
      fluid
      rows="4"
      :style="{ resize: 'none' }"
      disabled
      placeholder="Prediction"
    ></LuiTextarea>
  </div>
</template>

<script setup lang="ts">
import { usePredictionFields } from '@/components/predict/usePredictionFields'
import { LuiButton, LuiTextarea, useToast } from '@luml/lui'
import PredictionInputs from '@/components/predict/PredictionInputs.vue'
import { computed, ref, watch } from 'vue'
import { predictErrorToast } from '@/constants/toasts'

const toast = useToast()

type Props = {
  inputNames: string[]
  predictCallback: (data: Record<string, (string | number)[]>) => Promise<unknown>
}

const props = defineProps<Props>()

const manualValues = usePredictionFields(props.inputNames)
const isLoading = ref(false)
const prediction = ref('')

const isPredictButtonDisabled = computed(() => {
  for (const key in manualValues.value) {
    if (!manualValues.value[key]) return true
  }
  return isLoading.value
})

async function submit() {
  isLoading.value = true
  try {
    const data: Record<string, (string | number)[]> = {}
    for (const key in manualValues.value) {
      data[key] = [manualValues.value[key]]
    }
    const predictionResult = (await props.predictCallback(data)) as (string | number)[] | undefined
    if (predictionResult) prediction.value = predictionResult.join(', ')
  } catch (e) {
    toast.add(predictErrorToast(e as string))
  } finally {
    isLoading.value = false
  }
}

watch(
  manualValues,
  () => {
    prediction.value = ''
  },
  { deep: true },
)
</script>

<style scoped>
.manual-wrapper {
  display: flex;
  flex-direction: column;
  gap: 28px;
}
.inputs {
  display: flex;
  flex-direction: column;
  gap: 13px;
  max-height: 310px;
  overflow-y: auto;
  padding-top: 28px;
}
.prediction:disabled {
  background-color: var(--p-textarea-background) !important;
  color: var(--p-textarea-color);
}

.prediction:not(:placeholder-shown) {
  border: 1px solid var(--p-textarea-focus-border-color);
  background-color: var(--p-textarea-filled-background) !important;
  font-weight: 500 !important;
}
</style>
