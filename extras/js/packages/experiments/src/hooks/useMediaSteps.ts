import { computed, reactive, ref } from 'vue'

export function useMediaSteps() {
  const step = ref<number>()
  const panels = reactive(new Map<string, { steps: number[]; linked: boolean }>())
  function updateSteps(name: string, steps: number[], linked = true) {
    if (steps.length) panels.set(name, { steps, linked })
    else panels.delete(name)
  }
  // A panel that moves on its own adds no steps to the slider the others share.
  const linkedSteps = computed(() =>
    [...new Set([...panels.values()].flatMap((panel) => (panel.linked ? panel.steps : [])))].sort(
      (a, b) => a - b,
    ),
  )
  const linkable = computed(() => panels.size > 1)
  return { step, linkedSteps, linkable, updateSteps }
}
