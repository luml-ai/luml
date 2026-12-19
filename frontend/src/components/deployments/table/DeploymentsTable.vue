<template>
  <div>
    <div class="table-card">
      <div class="table-header">
        <div v-if="canDelete" class="toolbar">
          <div class="counter">{{ selectedDeployments.length }} Selected</div>
          <LuiButton
            variant="text"
            severity="secondary"
            aria-label="Stop"
            v-tooltip="'Stop'"
            :disabled="loading || !selectedDeployments.length"
            data-testid="batch-stop"
            @click="onStopClick"
          >
            <template #icon>
              <CircleStop :size="14" />
            </template>
          </LuiButton>
          <LuiButton
            variant="text"
            severity="secondary"
            aria-label="Force delete"
            v-tooltip="'Force delete'"
            :disabled="loading || !selectedDeployments.length"
            data-testid="batch-delete"
            @click="forceVisible = true"
          >
            <template #icon>
              <Trash2 :size="14" />
            </template>
          </LuiButton>
        </div>
        <LuiInput
          v-model="search"
          class="search"
          size="small"
          placeholder="Search"
          aria-label="Search deployments"
        >
          <template #suffix><Search :size="12" /></template>
        </LuiInput>
      </div>
      <div class="table-scroll">
        <table aria-label="Deployments">
          <thead>
            <tr>
              <th v-if="canDelete">
                <LuiCheckbox
                  v-model="allSelected"
                  aria-label="Select all deployments"
                  :disabled="loading || !rows.length"
                />
              </th>
              <th>Deployment name</th>
              <th
                v-for="column in sortableColumns"
                :key="column.key"
                :aria-sort="sort?.key === column.key ? sort.direction : undefined"
              >
                <button type="button" class="sort" @click="toggleSort(column.key)">
                  {{ column.label }}
                  <ArrowUpDown v-if="sort?.key !== column.key" :size="14" />
                  <ArrowUp v-else-if="sort.direction === 'ascending'" :size="14" />
                  <ArrowDown v-else :size="14" />
                </button>
              </th>
              <th>Tags</th>
              <th aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            <tr v-if="!rows.length">
              <td :colspan="canDelete ? 9 : 8">Deployments not found...</td>
            </tr>
            <tr v-for="data in rows" :key="data.id" :class="{ selected: selectedIds.has(data.id) }">
              <td v-if="canDelete">
                <LuiCheckbox
                  :model-value="selectedIds.has(data.id)"
                  :disabled="loading"
                  :aria-label="'Select ' + data.name"
                  @update:model-value="toggleSelection(data)"
                />
              </td>
              <td>
                <div class="cell cell--name">{{ data.name }}</div>
                <div class="id-row">
                  <span class="id-text">Id: </span>
                  <UiId :id="data.id" class="id-value"></UiId>
                </div>
              </td>
              <td>
                <div class="cell">
                  <RouterLink
                    :to="{
                      name: 'artifact',
                      params: { collectionId: data.collection_id, artifactId: data.artifact_id },
                    }"
                    class="link"
                  >
                    {{ data.artifact_name }}
                  </RouterLink>
                </div>
              </td>
              <td>
                <div class="cell">{{ data.satellite_name }}</div>
              </td>
              <td>
                <div class="cell">
                  <LuiTag
                    class="tag"
                    v-if="data.status === DeploymentStatusEnum.active"
                    severity="success"
                    >Active</LuiTag
                  >
                  <LuiTag
                    class="tag"
                    v-if="data.status === DeploymentStatusEnum.deletion_failed"
                    severity="danger"
                  >
                    Deletion failed
                  </LuiTag>
                  <LuiTag
                    class="tag"
                    v-if="data.status === DeploymentStatusEnum.pending"
                    severity="warn"
                  >
                    Pending
                  </LuiTag>
                  <div v-if="data.status === DeploymentStatusEnum.failed" class="tag-with-icon">
                    <LuiTag class="tag" severity="danger">Failed</LuiTag>
                    <button
                      v-if="data.error_message"
                      v-tooltip.top="'Show error'"
                      type="button"
                      class="error-button"
                      aria-label="Show error"
                      @click="error = data.error_message"
                    >
                      <TriangleAlert :size="14" color="var(--p-tag-danger-color)" />
                    </button>
                  </div>
                  <div
                    v-if="data.status === DeploymentStatusEnum.not_responding"
                    class="tag-with-icon"
                  >
                    <LuiTag class="tag" severity="danger">Not Responding</LuiTag>
                    <button
                      v-if="data.error_message"
                      v-tooltip.top="'Show error'"
                      type="button"
                      class="error-button"
                      aria-label="Show error"
                      @click="error = data.error_message"
                    >
                      <TriangleAlert :size="14" color="var(--p-tag-danger-color)" />
                    </button>
                  </div>
                  <LuiTag
                    class="tag"
                    v-if="data.status === DeploymentStatusEnum.deletion_pending"
                    severity="warn"
                  >
                    Shutting down
                  </LuiTag>
                  <span
                    v-if="showProgressNote(data)"
                    class="progress-note"
                    data-testid="deployment-progress-note"
                  >
                    {{ data.progress_note }}
                  </span>
                </div>
              </td>
              <td>
                <div class="cell">{{ new Date(data.created_at).toLocaleString() }}</div>
              </td>
              <td>
                <div class="cell">{{ data.created_by_user }}</div>
              </td>
              <td>
                <div class="cell">
                  <div class="tags">
                    <LuiTag class="tag" v-for="(tag, index) in data.tags" :key="index">{{
                      tag
                    }}</LuiTag>
                  </div>
                </div>
              </td>
              <td>
                <div class="actions">
                  <router-link
                    v-if="data.schemas && !!Object.keys(data.schemas).length"
                    v-tooltip.top="'View schema'"
                    :to="{ name: 'deployment-schema', params: { deploymentId: data.id } }"
                    class="icon-link"
                  >
                    <Braces :size="16" />
                  </router-link>
                  <span v-else v-tooltip.top="'No schema'" class="icon-link icon-link--disabled">
                    <Braces :size="16" />
                  </span>
                  <router-link
                    v-if="data.monitoring_mode !== MonitoringMode.off"
                    v-tooltip.top="'View monitoring'"
                    :to="{ name: 'deployment-monitoring', params: { deploymentId: data.id } }"
                    class="icon-link"
                  >
                    <Activity :size="16" />
                  </router-link>
                  <span
                    v-else
                    v-tooltip.top="'Monitoring is off'"
                    class="icon-link icon-link--disabled"
                  >
                    <Activity :size="16" />
                  </span>
                  <LuiButton
                    v-if="canEdit"
                    aria-label="Deployment settings"
                    severity="secondary"
                    variant="text"
                    @click="onSettingsClick(data)"
                  >
                    <template #icon>
                      <Bolt :size="14"></Bolt>
                    </template>
                  </LuiButton>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <ForceDeleteConfirmDialog
      v-if="canDelete"
      v-model:visible="forceVisible"
      :title="
        selectedDeployments.length > 1
          ? `Force delete ${selectedDeployments.length} deployments?`
          : 'Force delete this deployment?'
      "
      text='This removes deployment records without shutting down satellite workloads. Active deployments must be stopped first. Records with dependencies cannot be deleted. Type "delete" to confirm.'
      :loading="loading"
      @confirm="runBatchAction('delete')"
    />
    <LuiDialog
      style="width: 450px; --p-dialog-title-font-size: 16px; --p-dialog-title-font-weight: 600"
      :visible="!!failures.length"
      modal
      :draggable="false"
      @update:visible="failures = []"
    >
      <template #header
        ><span style="text-transform: uppercase">{{ failuresTitle }}</span></template
      >
      <div class="failures" data-testid="batch-results">
        <div v-for="failure in failures" :key="failure.deployment_id">
          <div class="failure-name">Deployment: {{ failure.name ?? failure.deployment_id }}</div>
          <div class="failure-reason">{{ failure.message }}</div>
        </div>
      </div>
      <template #footer>
        <LuiButton @click="failures = []">Close</LuiButton>
      </template>
    </LuiDialog>
    <DeploymentsEditor
      v-if="canEdit && editableDeployment"
      :visible="!!editableDeployment"
      :data="editableDeployment"
      :delete-available="canDelete"
      @update:visible="onUpdateEditorVisible"
    ></DeploymentsEditor>
  </div>
  <DeploymentErrorModal
    :error="error?.error || ''"
    :reason="error?.reason || ''"
    :visible="!!error"
    @update:visible="error = null"
  ></DeploymentErrorModal>
</template>

<script setup lang="ts">
import {
  LuiCheckbox,
  LuiInput,
  LuiTag,
  LuiButton,
  LuiDialog,
  useConfirm,
  useToast,
} from '@luml/lui'
import { useOrbitsStore } from '@/stores/orbits'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { computed, onBeforeMount, ref, watch } from 'vue'
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Search,
  Bolt,
  TriangleAlert,
  Braces,
  Activity,
  CircleStop,
  Trash2,
} from '@lucide/vue'
import {
  DeploymentStatusEnum,
  MonitoringMode,
  type Deployment,
  type DeploymentBatchAction,
  type DeploymentBatchFailure,
  type DeploymentErrorMessage,
} from '@/lib/api/deployments/interfaces'
import DeploymentsEditor from '../edit/DeploymentsEditor.vue'
import UiId from '@/components/ui/UiId.vue'
import DeploymentErrorModal from '../error/DeploymentErrorModal.vue'
import { useRoute, useRouter } from 'vue-router'
import { useDeploymentsStore } from '@/stores/deployments'
import ForceDeleteConfirmDialog from '@/components/ui/dialogs/ForceDeleteConfirmDialog.vue'
import { stopDeploymentsConfirmOptions } from '@/constants/confirm'
import { simpleSuccessToast } from '@/constants/toasts'

const sortableColumns = [
  { key: 'artifact_name', label: 'Model' },
  { key: 'satellite_name', label: 'Satellite' },
  { key: 'status', label: 'Status' },
  { key: 'created_at', label: 'Creation time' },
  { key: 'created_by_user', label: 'Created by' },
] as const

type SortKey = (typeof sortableColumns)[number]['key']

type Props = {
  data: Deployment[]
}

const props = defineProps<Props>()
const orbitsStore = useOrbitsStore()
const canEdit = computed(
  () => !!orbitsStore.getCurrentOrbitPermissions?.deployment?.includes(PermissionEnum.update),
)
const canDelete = computed(
  () => !!orbitsStore.getCurrentOrbitPermissions?.deployment?.includes(PermissionEnum.delete),
)
const route = useRoute()
const router = useRouter()

const search = ref('')
const sort = ref<{ key: SortKey; direction: 'ascending' | 'descending' }>()
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })
const rows = computed(() => {
  const query = search.value.trim().toLowerCase()
  const filtered = props.data.filter(
    (row) =>
      !query ||
      [
        row.name,
        row.id,
        row.artifact_name,
        row.satellite_name,
        row.status,
        row.created_at,
        row.created_by_user,
        ...(row.tags ?? []),
      ].some((value) => value?.toLowerCase().includes(query)),
  )
  if (!sort.value) return filtered
  const { key, direction } = sort.value
  return filtered.sort(
    (a, b) => collator.compare(a[key], b[key]) * (direction === 'ascending' ? 1 : -1),
  )
})

function toggleSort(key: SortKey): void {
  const descending = sort.value?.key === key && sort.value.direction === 'ascending'
  sort.value = { key, direction: descending ? 'descending' : 'ascending' }
}

const editableDeployment = ref<Deployment | null>(null)
const error = ref<DeploymentErrorMessage | null>(null)

const deploymentsStore = useDeploymentsStore()
const confirm = useConfirm()
const toast = useToast()
const selectedDeployments = ref<Deployment[]>([])
const loading = ref(false)
const forceVisible = ref(false)
const failures = ref<DeploymentBatchFailure[]>([])
const failuresAction = ref<DeploymentBatchAction>('undeploy')
const failuresTitle = computed(() => {
  const verb = failuresAction.value === 'delete' ? 'deleted' : 'stopped'
  return failures.value.length === 1
    ? `Deployment was not ${verb}`
    : `Some deployments were not ${verb}`
})
const selectedIds = computed(() => new Set(selectedDeployments.value.map((row) => row.id)))
const allSelected = computed({
  get: () => !!rows.value.length && rows.value.every((row) => selectedIds.value.has(row.id)),
  set: (checked: boolean) => {
    const visibleIds = new Set(rows.value.map((row) => row.id))
    const hidden = selectedDeployments.value.filter((row) => !visibleIds.has(row.id))
    selectedDeployments.value = checked ? [...hidden, ...rows.value] : hidden
  },
})

function toggleSelection(deployment: Deployment): void {
  selectedDeployments.value = selectedIds.value.has(deployment.id)
    ? selectedDeployments.value.filter(({ id }) => id !== deployment.id)
    : [...selectedDeployments.value, deployment]
}

watch(
  () => props.data,
  (data) => {
    const rows = new Map(data.map((deployment) => [deployment.id, deployment]))
    selectedDeployments.value = selectedDeployments.value.map(
      (deployment) => rows.get(deployment.id) ?? deployment,
    )
  },
)

watch(
  () => [route.params.organizationId, route.params.id],
  () => {
    selectedDeployments.value = []
    failures.value = []
  },
)

watch(canEdit, (value) => {
  if (value) checkDeploymentInQuery()
})

function onStopClick() {
  if (!canDelete.value || loading.value || !selectedDeployments.value.length) return
  confirm.require(
    stopDeploymentsConfirmOptions(
      () => runBatchAction('undeploy'),
      selectedDeployments.value.length,
    ),
  )
}

async function runBatchAction(action: DeploymentBatchAction) {
  if (!canDelete.value || loading.value || !selectedDeployments.value.length) return
  const selected = [...selectedDeployments.value]
  const names = new Map(selected.map(({ id, name }) => [id, name]))
  const organizationId = route.params.organizationId as string
  const orbitId = route.params.id as string
  loading.value = true
  try {
    const result = await deploymentsStore.batchAction(
      organizationId,
      orbitId,
      selected.map(({ id }) => id),
      action,
    )
    const succeeded = new Set(result.succeeded)
    selectedDeployments.value = selectedDeployments.value.filter(({ id }) => !succeeded.has(id))
    if (result.succeeded.length) {
      toast.add(simpleSuccessToast(successMessage(action, result.succeeded, names)))
    }
    failuresAction.value = action
    failures.value = result.failed.map((failure) => ({
      ...failure,
      name: failure.name ?? names.get(failure.deployment_id) ?? null,
    }))
  } finally {
    loading.value = false
    forceVisible.value = false
  }
}

function successMessage(
  action: DeploymentBatchAction,
  ids: string[],
  names: Map<string, string>,
): string {
  if (ids.length === 1) {
    const name = names.get(ids[0]) ?? ids[0]
    return action === 'delete' ? `Deployment "${name}" deleted` : `Deployment "${name}" is stopping`
  }
  return action === 'delete'
    ? `${ids.length} deployments deleted`
    : `${ids.length} deployments are stopping`
}

function onSettingsClick(deployment: Deployment) {
  if (!canEdit.value) return
  editableDeployment.value = deployment
}

function showProgressNote(deployment: Deployment) {
  return (
    !!deployment.progress_note &&
    [DeploymentStatusEnum.pending, DeploymentStatusEnum.not_responding].includes(deployment.status)
  )
}

function checkDeploymentInQuery() {
  if (!canEdit.value || !route.query.deployment) return
  const deployment = props.data.find((d) => d.id === route.query.deployment)
  if (!deployment) return
  editableDeployment.value = deployment
}

function onUpdateEditorVisible() {
  editableDeployment.value = null
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { deployment: _deployment, ...restQuery } = route.query
  router.replace({
    name: 'orbit-deployments',
    params: route.params,
    query: restQuery,
  })
}

onBeforeMount(() => {
  checkDeploymentInQuery()
})
</script>

<style scoped>
.table-header {
  padding: 0 0 16px 12px;
  display: flex;
  gap: 20px;
  justify-content: space-between;
  align-items: center;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  font-weight: 500;
}

.counter {
  font-variant-numeric: tabular-nums;
}

.search {
  margin-left: auto;
}

.failures {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.failure-name {
  margin-bottom: 4px;
  color: var(--p-text-muted-color);
  font-size: 12px;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.failure-reason {
  font-size: 14px;
  line-height: 1.5;
}

.table-card {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
}

@media (min-width: 769px) {
  .table-card {
    margin: 0 -87px;
  }
}

.table-scroll {
  overflow-x: auto;
}

table {
  border-collapse: collapse;
  width: 100%;
  text-align: left;
}

th,
td {
  padding: 12px 16px;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
}

th {
  background: var(--p-datatable-header-cell-background);
  color: var(--p-datatable-header-cell-color);
  font-weight: var(--p-datatable-column-title-font-weight);
  white-space: nowrap;
}

.sort {
  display: flex;
  align-items: center;
  gap: var(--p-datatable-header-cell-gap);
  font: inherit;
  color: inherit;
  cursor: pointer;
}

th[aria-sort] {
  background: var(--p-datatable-header-cell-selected-background);
  color: var(--p-datatable-header-cell-selected-color);
}

.selected {
  background: var(--p-datatable-row-selected-background);
  color: var(--p-datatable-row-selected-color);
}

.cell {
  width: 145px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 14px;
}

.cell--name {
  width: 168px;
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.tag {
  padding: 2px 4px;
}

.link {
  text-decoration: underline;
}

.actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}

.icon-link {
  display: inline-flex;
  align-items: center;
  color: var(--p-primary-color);
}

.icon-link--disabled {
  color: var(--p-text-muted-color);
  opacity: 0.4;
  cursor: default;
}

.id-row {
  font-size: 12px;
}

.id-text {
  color: var(--p-text-muted-color);
}

.tag-with-icon {
  display: flex;
  align-items: center;
  gap: 6px;
}

.error-button {
  display: inline-flex;
  align-items: center;
  padding: 0;
  border: 0;
  background: none;
  cursor: pointer;
}

.progress-note {
  display: block;
  margin-top: 4px;
  color: var(--p-text-muted-color);
  font-size: 12px;
  white-space: normal;
}
</style>
