<template>
  <div>
    <Card>
      <template #content>
        <div class="flex flex-wrap items-center gap-2 mb-2">
          <div class="flex items-center gap-1">
            <Select
              aria-label="Sort by"
              size="small"
              :model-value="store.sortKey"
              :options="WORKSPACE_SORT_OPTIONS"
              option-label="label"
              option-value="value"
              :disabled="sortDisabled"
              @update:model-value="setSort($event, descending)"
            />
            <Button
              size="small"
              severity="secondary"
              variant="text"
              :disabled="sortDisabled || store.sort === 'default'"
              :aria-label="direction.label"
              :title="direction.title"
              @click="setSort(store.sortKey, !descending)"
            >
              <template #icon><component :is="direction.icon" /></template>
            </Button>
          </div>
          <span class="text-xs text-muted-color" :class="{ 'order-last w-full': selectedPath }">
            Notebooks (.flow) always come first.
          </span>
          <label class="ml-auto flex items-center gap-2 text-sm text-muted-color">
            Show hidden
            <ToggleSwitch
              :model-value="pendingHidden ?? store.showHidden"
              :disabled="pendingHidden !== null || store.isSorting"
              aria-label="Show hidden"
              @update:model-value="setHidden"
            />
          </label>
        </div>
        <div v-if="store.isDirectoryLoading">
          <Skeleton v-for="i in 4" :key="i" height="40px" class="not-last:mb-1" />
        </div>
        <p v-else-if="items.length === 0" class="text-sm">This directory is empty</p>
        <template v-else>
          <WorkspaceFolderItem
            v-for="item in items"
            :key="item.path"
            :item="item"
            :selected="item.path === selectedPath"
            :compact="!!selectedPath"
            :renaming="renameTarget?.path === item.path"
            :busy="busy"
            @open="openItem"
            @menu="openMenu"
            @cancel="renameTarget = null"
            @rename="rename(item, $event)"
          />
          <div
            v-if="store.nextOffset != null"
            class="flex flex-wrap items-center justify-between mt-2 gap-2"
          >
            <span class="text-sm text-muted-color"
              >Showing {{ items.length.toLocaleString('en-US') }} of
              {{ store.total.toLocaleString('en-US') }} items</span
            >
            <Button
              label="Show more"
              variant="text"
              size="small"
              :loading="store.isLoadingMore"
              @click="report(store.loadMore())"
            />
          </div>
        </template>
      </template>
    </Card>
    <Menu ref="menu" popup :model="actions" />
    <MoveEntryDialog
      v-if="moveTarget && store.currentDirectory"
      :item="moveTarget"
      :start="store.currentDirectory"
      :show-hidden="store.showHidden"
      :busy="busy"
      @close="moveTarget = null"
      @move="move(moveTarget, $event)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import { Button, Card, Menu, Select, Skeleton, ToggleSwitch, useConfirm, useToast } from 'primevue'
import SortAltIcon from '@primevue/icons/sortalt'
import SortAmountDownIcon from '@primevue/icons/sortamountdown'
import SortAmountUpAltIcon from '@primevue/icons/sortamountupalt'
import type { ConfirmationOptions } from 'primevue/confirmationoptions'
import type { MenuItem } from 'primevue/menuitem'
import { WorkspaceRefusedError, workspaceApi } from '@/api/slices/workspace/workspace.api'
import type { WorkspaceSortKey } from '@/api/slices/workspace/workspace.interface'
import { FLOW_FILE_EXTENSION, WORKSPACE_SORT_OPTIONS } from '@/components/workspace/workspace.const'
import { useWorkspaceStore } from '@/store/workspace'
import { errorToast, successToast } from '@/toasts'
import MoveEntryDialog from './MoveEntryDialog.vue'
import WorkspaceFolderItem from './WorkspaceFolderItem.vue'
import type { IWorkspaceFolderItem } from './interface'
import { deleteConfirmation, invalidName, operationError } from './operations'

const props = defineProps<{
  items: IWorkspaceFolderItem[]
  selectedPath?: string | null
  beforeOperation?: (path: string) => Promise<boolean>
}>()
const emit = defineEmits<{
  'open-file': [path: string]
  navigate: [path: string]
}>()
const store = useWorkspaceStore()
const toast = useToast()
const confirm = useConfirm()
const menu = useTemplateRef('menu')
const menuTarget = ref<IWorkspaceFolderItem | null>(null)
const renameTarget = ref<IWorkspaceFolderItem | null>(null)
const moveTarget = ref<IWorkspaceFolderItem | null>(null)
const busy = ref(false)
const pendingHidden = ref<boolean | null>(null)
const sortDisabled = computed(
  () => store.isDirectoryLoading || store.isSorting || pendingHidden.value !== null,
)
const descending = computed(() => store.sort.startsWith('-'))
const direction = computed(() => {
  if (store.sort === 'default') {
    return { icon: SortAltIcon, label: 'Sort direction', title: 'Choose a sort field' }
  }
  return descending.value
    ? { icon: SortAmountDownIcon, label: 'Sort ascending', title: 'Descending' }
    : { icon: SortAmountUpAltIcon, label: 'Sort descending', title: 'Ascending' }
})

function setSort(key: WorkspaceSortKey | 'default' = 'default', reverse: boolean) {
  void report(store.setSort(key !== 'default' && reverse ? `-${key}` : key))
}

watch(
  () => store.currentDirectory,
  () => {
    menu.value?.hide()
    menuTarget.value = renameTarget.value = moveTarget.value = null
  },
)

function openItem(item: IWorkspaceFolderItem) {
  if (item.type === 'folder') emit('navigate', item.path)
  if (item.type === 'file') emit('open-file', item.path)
}

function openMenu(event: MouseEvent, item: IWorkspaceFolderItem) {
  menuTarget.value = item
  menu.value?.toggle(event)
}

async function report(task: Promise<unknown>) {
  try {
    await task
  } catch (error) {
    toast.add(errorToast(operationError(error)))
  }
}

async function setHidden(value: boolean) {
  pendingHidden.value = value
  await report(store.setShowHidden(value))
  pendingHidden.value = null
}

function ask(options: ConfirmationOptions) {
  return new Promise<boolean>((resolve) =>
    confirm.require({
      ...options,
      accept: () => resolve(true),
      reject: () => resolve(false),
      onHide: () => resolve(false),
    }),
  )
}

const actions = computed<MenuItem[]>(() => {
  const item = menuTarget.value
  if (!item) return []
  return [
    { label: 'Rename', command: () => begin('rename', item) },
    ...(item.type === 'flow'
      ? [{ label: 'Duplicate', command: () => report(duplicate(item)) }]
      : []),
    { label: 'Move to…', command: () => begin('move', item) },
    { label: 'Delete', command: () => begin('delete', item) },
  ]
})

async function begin(action: 'rename' | 'move' | 'delete', item: IWorkspaceFolderItem) {
  if (busy.value) return
  const directory = store.currentDirectory
  if (props.beforeOperation && !(await props.beforeOperation(item.path))) return
  if (directory !== store.currentDirectory) return
  if (action === 'rename') renameTarget.value = item
  else if (action === 'move') moveTarget.value = item
  else if (await ask(deleteConfirmation(item))) {
    const remove = item.type === 'flow' ? workspaceApi.deleteFlow : workspaceApi.deleteFile
    await change(item, (close) => remove(item.path, close), 'deleted')
  }
}

async function duplicate(item: IWorkspaceFolderItem) {
  await store.duplicateFlow(item.path)
  toast.add(successToast('Notebook duplicated successfully'))
}

function rename(item: IWorkspaceFolderItem, name: string) {
  const error =
    invalidName(name) ||
    (item.type === 'flow' && !name.endsWith(FLOW_FILE_EXTENSION)
      ? `Name must end with ${FLOW_FILE_EXTENSION}`
      : '')
  if (error) {
    toast.add(errorToast(new Error(error)))
    return
  }
  if (name === (item.entryName ?? item.name)) {
    renameTarget.value = null
    return
  }
  const renameEntry = item.type === 'flow' ? workspaceApi.renameFlow : workspaceApi.renameFile
  void change(item, (close) => renameEntry(item.path, name, close), 'renamed')
}

function move(item: IWorkspaceFolderItem, destination: string) {
  const moveEntry = item.type === 'flow' ? workspaceApi.moveFlow : workspaceApi.moveFile
  void change(item, (close) => moveEntry(item.path, destination, close), 'moved')
}

async function change(
  item: IWorkspaceFolderItem,
  operation: (closeOpen: false | string[]) => Promise<unknown>,
  verb: 'renamed' | 'deleted' | 'moved',
) {
  if (busy.value) return
  busy.value = true
  try {
    // Inline rename leaves the viewer interactive until the new name is saved.
    if (verb === 'renamed' && props.beforeOperation && !(await props.beforeOperation(item.path)))
      return
    let close: false | string[] = false
    while (true) {
      try {
        await operation(close)
        break
      } catch (error) {
        if (!(error instanceof WorkspaceRefusedError) || error.kind !== 'FlowOpen') throw error
        const flows = error.details.flows ?? []
        if (!flows.length || flows.some((flow) => !flow.session_id)) throw error
        const subject = `${flows.length} open notebook${flows.length === 1 ? '' : 's'}`
        const names = flows.map((flow) => flow.name).join(', ')
        const proceed = await ask({
          header: 'Close open notebooks?',
          message: `${subject} will be closed: ${names}. Running cells stop and agents working in them lose their session. Close and continue?`,
          acceptProps: { label: 'Close and continue' },
          rejectProps: { label: 'Cancel' },
        })
        if (!proceed) return
        close = flows.map((flow) => flow.session_id)
      }
    }
    renameTarget.value = moveTarget.value = null
    if (item.type === 'flow') toast.add(successToast(`Notebook ${verb} successfully`))
    await report(store.refreshDirectory())
  } catch (error) {
    toast.add(errorToast(operationError(error)))
  } finally {
    busy.value = false
  }
}
</script>
