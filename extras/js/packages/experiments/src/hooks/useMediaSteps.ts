import { computed, reactive, ref } from 'vue'

export function useMediaSteps() {
  const step = ref<number>()
  const panelSteps = reactive(new Map<string, number[]>())
  function updateSteps(name: string, steps: number[]) {
    if (steps.length) panelSteps.set(name, steps)
    else panelSteps.delete(name)
  }
  const linkedSteps = computed(() =>
    [...new Set([...panelSteps.values()].flat())].sort((a, b) => a - b),
  )
  return { step, linkedSteps, updateSteps }
}
