<template>
  <div v-if="draft" class="nodrag flex flex-col gap-2 shrink-0">
    <Message v-if="draft.conflicted" severity="warn" size="small" data-testid="edit-conflict">
      This cell changed after you started to edit it.
      <div class="flex gap-2 mt-2">
        <Button
          label="Overwrite"
          size="small"
          :disabled="saving || !!store.cellLiveStates[slug]"
          @click="store.runCell(slug, true)"
        />
        <Button
          text
          severity="secondary"
          label="Keep theirs"
          size="small"
          :disabled="saving"
          @click="keepTheirs"
        />
      </div>
    </Message>
    <div class="flex items-center justify-between gap-4" role="status">
      <div class="flex items-center gap-1.5 min-w-0">
        <PencilLine :size="14" class="shrink-0 text-(--p-button-text-secondary-color)" />
        <h3>Unsaved changes</h3>
        <span class="text-muted-color" aria-hidden="true">·</span>
        <button
          type="button"
          class="text-sm text-muted-color hover:text-primary cursor-pointer"
          :disabled="saving"
          @click="discard"
        >
          Discard
        </button>
      </div>
      <CellRunButton v-if="run" :slug="slug" footer />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, Message, useToast } from 'primevue'
import { PencilLine } from '@lucide/vue'
import { useFlowStore } from '@/store/flow'
import { errorToast } from '@/toasts'
import { useDiscardConfirm } from '@/composables/useDiscardConfirm'
import CellRunButton from './CellRunButton.vue'

const props = defineProps<{ slug: string; run?: boolean }>()
const store = useFlowStore()
const toast = useToast()
const { confirmDiscard } = useDiscardConfirm()
const draft = computed(() => store.drafts.get(props.slug))
const saving = computed(() => store.savingCells.has(props.slug))

async function discard() {
  const held = draft.value
  if (!(await confirmDiscard()) || draft.value !== held) return
  if (held?.conflicted) await keepTheirs()
  else store.drafts.delete(props.slug)
}

async function keepTheirs() {
  const slug = props.slug
  store.drafts.delete(slug)
  store.sources.delete(slug)
  try {
    const saved = await store.fetchCellSource(slug)
    if (
      saved.context.flow === (store.currentFlow ?? undefined) &&
      saved.context.branch === store.currentBranch?.branch
    ) {
      store.sources.set(slug, saved)
    }
  } catch (error) {
    toast.add(errorToast(error, 'Failed to load code'))
  }
}
</script>
