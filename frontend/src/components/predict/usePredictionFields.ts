import { useForm } from 'vee-validate'
import { computed, type ComputedRef } from 'vue'

export const predictionModes = ['Manual', 'Upload file'].map((value) => ({ value, label: value }))

export function usePredictionFields(names: string[]): ComputedRef<Record<string, string>> {
  // Feature names may contain dots and brackets, which vee-validate treats as nested paths.
  const { values } = useForm({
    initialValues: { inputs: names.map(() => '') },
    keepValuesOnUnmount: true,
  })
  return computed(() =>
    Object.fromEntries(names.map((name, index) => [name, values.inputs[index]])),
  )
}
