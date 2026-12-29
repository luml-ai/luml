<template>
  <LuiMessage v-if="actionError || error" severity="error">{{ actionError || error }}</LuiMessage>
  <UiPageLoader v-if="!memory && !error" />
  <template v-if="memory">
    <div class="toolbar">
      <div>
        <h2>Memory checkpoints ({{ memory.checkpoints.length }})</h2>
        <span
          v-if="agent.status !== 'not_paired' && memory.bucket"
          class="bucket-name"
          aria-label="Bucket for memory backups"
        >
          <FolderDot :size="14" /> {{ memory.bucket }}
        </span>
      </div>
      <div v-if="supported" class="backup">
        <label for="memory-backup">Back up memory</label>
        <LuiSwitch
          :key="controlsKey"
          id="memory-backup"
          :model-value="!!memory.schedule"
          :disabled="!editable || saving"
          @update:model-value="setSchedule($event ? 'daily' : null)"
        />
        <LuiSelect
          v-if="memory.schedule"
          :key="controlsKey"
          :model-value="memory.schedule"
          :options="schedules"
          aria-label="Backup schedule"
          size="small"
          :disabled="!editable || saving"
          @update:model-value="setSchedule($event as BackupSchedule)"
        />
      </div>
    </div>
    <LuiMessage v-if="memory.error === 'backup_failed'" severity="error">
      Backup failed: {{ agent.name }} could not write to {{ memory.bucket }}.
      <LuiButton
        v-if="editable && memory.schedule"
        label="Retry backup"
        variant="text"
        size="small"
        :disabled="saving || memory.pending"
        @click="mutate(() => api.agents.retryBackup(agent.organization_id, agent.id))"
      />
    </LuiMessage>
    <LuiMessage v-else-if="memory.error === 'bucket_unavailable'" severity="error">
      {{ memory.bucket ?? 'The bucket' }} cannot be reached.
      <RouterLink :to="{ name: 'organization-buckets', params: { id: agent.organization_id } }"
        >Open Buckets</RouterLink
      >
    </LuiMessage>
    <LuiMessage v-else-if="memory.error === 'restore_failed'" severity="error"
      >Restore failed.</LuiMessage
    >
    <div class="simple-table" role="table" aria-label="Memory checkpoints">
      <div class="simple-table__header" role="rowgroup">
        <div class="simple-table__row" role="row">
          <div role="columnheader">Taken</div>
          <div role="columnheader">Size</div>
          <div role="columnheader" aria-label="Actions"></div>
        </div>
      </div>
      <div class="simple-table__rows" role="rowgroup">
        <div v-if="!memory.checkpoints.length" class="simple-table__placeholder" role="row">
          <span role="cell">{{ emptyText }}</span>
        </div>
        <div
          v-for="checkpoint in memory.checkpoints"
          :key="checkpoint.id"
          class="simple-table__row"
          role="row"
        >
          <div role="cell">
            {{ taken(checkpoint) }}
            <span v-if="checkpoint.possibly_incompatible" class="mismatch"
              >May not fit this harness ({{ checkpoint.harness }})</span
            >
          </div>
          <div role="cell">{{ getSizeText(checkpoint.size).replace(/(\.\d)0 /, '$1 ') }}</div>
          <div role="cell" class="cell-end">
            <span v-if="editable" v-tooltip.top="restoreBlocked">
              <LuiButton
                label="Restore"
                severity="secondary"
                variant="outlined"
                size="small"
                :disabled="!!restoreBlocked || saving"
                @click="openRestore(checkpoint)"
              />
            </span>
          </div>
        </div>
      </div>
    </div>
  </template>
  <LuiDialog
    v-if="selected"
    :visible="true"
    :closable="!saving"
    :header="confirmMismatch ? 'Restore memory from a different harness?' : 'Restore checkpoint?'"
    :style="{ width: 'min(348px, calc(100vw - 32px))' }"
    @update:visible="closeDialog"
  >
    <LuiMessage v-if="actionError" severity="error">{{ actionError }}</LuiMessage>
    <p v-if="confirmMismatch">
      This checkpoint was taken with {{ selected.harness }}. It may not fit {{ agent.harness }}.
    </p>
    <p v-else>Memory changes after {{ taken(selected) }} are lost.</p>
    <template #footer>
      <LuiButton label="Cancel" :disabled="saving" @click="closeDialog" />
      <LuiButton
        label="Restore"
        severity="warn"
        variant="outlined"
        :loading="saving"
        :disabled="!!restoreBlocked || saving"
        @click="restore"
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { LuiButton, LuiDialog, LuiMessage, LuiSelect, LuiSwitch } from '@luml/lui'
import { FolderDot } from '@lucide/vue'
import { api } from '@/lib/api'
import type {
  AgentMemory,
  BackupSchedule,
  MemoryCheckpoint,
  OrganizationAgent,
} from '@/lib/api/agents/interfaces'
import { getErrorMessage, getSizeText } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'

const props = defineProps<{ agent: OrganizationAgent }>()
const memory = ref<AgentMemory | null>(null)
const selected = ref<MemoryCheckpoint | null>(null)
const confirmMismatch = ref(false)
const saving = ref(false)
const error = ref('')
const actionError = ref('')
const controlsKey = ref(0)
const schedules = [
  { label: 'Daily', value: 'daily' },
  { label: 'Weekly', value: 'weekly' },
]
const supported = computed(() => props.agent.capabilities.memory?.version === 1)
const editable = computed(
  () => supported.value && ['online', 'offline'].includes(props.agent.status),
)
const emptyText = computed(() => {
  if (!supported.value && props.agent.status !== 'not_paired')
    return 'This agent does not support memory checkpoints.'
  if (editable.value && !memory.value?.schedule)
    return 'Memory backup is off. Turn on Back up memory to take checkpoints.'
  return props.agent.status === 'retired' ? 'No checkpoints.' : 'No checkpoints yet.'
})
const restoreBlocked = computed(() => {
  if (memory.value?.error === 'bucket_unavailable')
    return `${memory.value.bucket ?? 'The bucket'} cannot be reached`
  if (props.agent.status !== 'online') return `Available when ${props.agent.name} is online`
  if (memory.value?.pending) return 'A memory operation is in progress'
  return null
})
let request = 0

function taken(checkpoint: MemoryCheckpoint): string {
  return new Date(checkpoint.taken_at).toLocaleString(undefined, {
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

async function refresh(): Promise<void> {
  const current = ++request
  try {
    const result = await api.agents.getMemory(props.agent.organization_id, props.agent.id)
    if (current === request) {
      memory.value = result
      error.value = ''
    }
  } catch (cause) {
    if (current === request) {
      memory.value = null
      closeDialog()
      error.value = getErrorMessage(cause, 'Could not load memory checkpoints')
    }
  }
}

async function mutate(action: () => Promise<void>): Promise<boolean> {
  if (!editable.value || saving.value) return false
  saving.value = true
  actionError.value = ''
  ++request
  try {
    await action()
    await refresh()
    return true
  } catch (cause) {
    await refresh()
    // The switch and select keep the value the user picked until they are re-created.
    controlsKey.value++
    actionError.value = getErrorMessage(cause, 'Could not change agent memory')
    return false
  } finally {
    saving.value = false
  }
}

function setSchedule(schedule: BackupSchedule | null): void {
  void mutate(() => api.agents.setBackup(props.agent.organization_id, props.agent.id, schedule))
}

function openRestore(checkpoint: MemoryCheckpoint): void {
  actionError.value = ''
  selected.value = checkpoint
}

function closeDialog(): void {
  selected.value = null
  confirmMismatch.value = false
}

async function restore(): Promise<void> {
  const checkpoint = selected.value
  if (!checkpoint || restoreBlocked.value || !editable.value) return
  if (checkpoint.possibly_incompatible && !confirmMismatch.value) {
    confirmMismatch.value = true
    return
  }
  const restored = await mutate(() =>
    api.agents.restoreCheckpoint(
      props.agent.organization_id,
      props.agent.id,
      checkpoint.id,
      confirmMismatch.value ? props.agent.harness : null,
    ),
  )
  if (restored) closeDialog()
}

watch(
  () => props.agent,
  () => {
    if (!saving.value) void refresh()
  },
  { immediate: true },
)
watch([editable, restoreBlocked, () => props.agent.harness], closeDialog)
</script>

<style scoped>
.toolbar,
.backup,
.bucket-name {
  display: flex;
  align-items: center;
  gap: 8px;
}
.toolbar {
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
h2 {
  font-size: 20px;
  font-weight: 500;
}
.bucket-name,
.mismatch {
  color: var(--p-text-muted-color);
  font-size: 14px;
}
.bucket-name {
  margin-top: 4px;
  gap: 6px;
}
.mismatch {
  display: block;
}
.lui-message {
  margin-bottom: 12px;
}
.lui-message .lui-button {
  margin-block: -6px;
}
.simple-table__row {
  grid-template-columns: minmax(0, 1fr) 120px 90px;
}
.cell-end {
  justify-self: end;
}
@media (max-width: 600px) {
  .simple-table__row {
    grid-template-columns: minmax(0, 1fr) auto auto;
    gap: 8px;
  }
}
</style>
