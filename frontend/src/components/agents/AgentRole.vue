<template>
  <div v-if="loadError" role="alert">
    {{ loadError }}
    <LuiButton label="Retry" variant="text" @click="loadRole" />
  </div>
  <UiPageLoader v-else-if="saved === null" />
  <template v-else>
    <LuiTextarea
      v-model="draft"
      name="role"
      aria-label="Role"
      :placeholder="readOnly ? 'No Role' : 'Describe what this agent does and how it should work'"
      class="role"
      fluid
      :readonly="readOnly || saving"
      :disabled="importing"
    />
    <div v-if="!readOnly" class="role-actions">
      <input ref="picker" hidden type="file" accept=".md,.txt" @change="selectFile" />
      <LuiButton
        :label="importing ? 'Importing' : 'Import file'"
        :loading="importing"
        :disabled="importing || saving"
        severity="secondary"
        @click="picker?.click()"
      >
        <template v-if="!importing" #icon><Upload :size="14" /></template>
      </LuiButton>
      <LuiButton
        label="Save changes"
        :loading="saving"
        :disabled="!changed || importing || saving"
        @click="saveRole"
      />
    </div>
    <LuiDialog
      v-if="pendingFile"
      :visible="true"
      header="Import over your changes?"
      :style="{ width: 'min(348px, calc(100vw - 32px))' }"
      @update:visible="pendingFile = null"
    >
      <p>The file replaces the text in the field. Changes you have not saved are lost.</p>
      <template #footer>
        <LuiButton label="Cancel" @click="pendingFile = null" />
        <LuiButton
          label="Import"
          severity="warn"
          variant="outlined"
          @click="importFile(pendingFile)"
        />
      </template>
    </LuiDialog>
  </template>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { LuiButton, LuiDialog, LuiTextarea, useToast } from '@luml/lui'
import { Upload } from '@lucide/vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'

const props = defineProps<{ agent: OrganizationAgent; readOnly: boolean }>()
const toast = useToast()
const picker = ref<HTMLInputElement | null>(null)
const saved = ref<string | null>(null)
const draft = ref('')
const changed = computed(() => saved.value !== null && draft.value !== saved.value)
const loadError = ref('')
const saving = ref(false)
const importing = ref(false)
const pendingFile = ref<File | null>(null)
let mounted = true

async function loadRole(): Promise<void> {
  loadError.value = ''
  try {
    saved.value = await api.agents.getRole(props.agent.organization_id, props.agent.id)
    draft.value = saved.value
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load Role')
  }
}

function notify(severity: 'success' | 'error', summary: string, detail: string): void {
  if (mounted) toast.add({ severity, summary, detail, life: 3000 })
}

async function saveRole(): Promise<void> {
  if (props.readOnly || saving.value || importing.value || !changed.value) return
  saving.value = true
  const role = draft.value
  try {
    await api.agents.update(props.agent.organization_id, props.agent.id, { role })
    saved.value = role
    notify('success', 'Saved', `${props.agent.name}'s Role is saved.`)
  } catch (error) {
    notify('error', 'Save failed', getErrorMessage(error, 'Could not save Role'))
  } finally {
    saving.value = false
  }
}

function selectFile(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || props.readOnly || importing.value || saving.value) return
  if (changed.value) pendingFile.value = file
  else void importFile(file)
}

async function importFile(file: File): Promise<void> {
  pendingFile.value = null
  const invalidFile = `${file.name} is not a text file. Choose a .md or .txt file.`
  if (!/\.(md|txt)$/i.test(file.name)) {
    notify('error', 'Import failed', invalidFile)
    return
  }
  if (file.size > 1024 * 1024) {
    notify('error', 'Import failed', 'Choose a file of at most 1 MiB.')
    return
  }
  importing.value = true
  try {
    const bytes = await file.arrayBuffer()
    const content = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
    if (content.includes('\0')) throw new TypeError(invalidFile)
    draft.value = content
  } catch (error) {
    notify(
      'error',
      'Import failed',
      error instanceof TypeError ? invalidFile : 'Could not read the file.',
    )
  } finally {
    importing.value = false
  }
}

onMounted(loadRole)
onBeforeUnmount(() => {
  mounted = false
})
</script>

<style scoped>
.role {
  field-sizing: content;
  min-height: 240px;
  max-height: 560px;
  overflow-y: auto;
  resize: none;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 14px;
}
.role-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 12px;
}
</style>
