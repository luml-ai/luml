<template>
  <LuiButton severity="secondary" @click="visible = true">
    <template #icon>
      <UserCog :size="14" />
    </template>
  </LuiButton>
  <LuiDialog
    :visible="visible"
    :closable="!loading"
    :close-on-escape="!loading"
    style="width: 800px; padding: 24px; --p-dialog-header-padding: 12px"
    @update:visible="!loading && (visible = $event)"
  >
    <template #header><span class="dialog-title">Manage Orbit Members</span></template>
    <div class="dialog-content">
      <p class="text">
        Click Add members to add selected users immediately. Role changes require Save changes.
      </p>
      <div class="form">
        <LuiSelect
          v-model="selectedUserIds"
          placeholder="Search users in organization"
          searchable
          multiple
          fluid
          :options="memberOptions"
          :disabled="loading"
          class="autocomplete"
        />
        <LuiButton
          class="add-button"
          :disabled="loading || !selectedUserIds.length"
          :loading="loading"
          @click="addUsers"
          >Add members</LuiButton
        >
      </div>
      <div class="body">
        <div v-if="!orbitMembers.length" class="placeholder">
          There are currently no active members for this Orbit.
        </div>
        <div v-else class="table-wrapper">
          <div class="table">
            <div class="table-header">
              <div class="table-row">
                <div>Orbit members</div>
                <div>Role</div>
                <div></div>
              </div>
            </div>
            <div class="table-body">
              <div v-for="member in orbitMembers" :key="member.id" class="table-row">
                <div class="cell cell-user">
                  <LuiAvatar
                    :label="member.user.photo ? undefined : member.user.full_name[0]"
                    shape="circle"
                    :image="member.user.photo"
                    class="avatar"
                  />
                  <div>
                    <h4>{{ member.user.full_name }}</h4>
                  </div>
                </div>
                <div class="cell">
                  <LuiSelect
                    v-model="member.role"
                    :disabled="loading"
                    :options="OPTIONS"
                    name="role"
                    :aria-label="`Role for ${member.user.full_name}`"
                    fluid
                  />
                </div>
                <div class="buttons">
                  <LuiButton
                    severity="secondary"
                    variant="outlined"
                    :disabled="loading"
                    @click="onTrashClick(member.id)"
                  >
                    <template #icon>
                      <Trash2 :size="12" />
                    </template>
                  </LuiButton>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
    <template #footer>
      <div class="footer-buttons">
        <LuiButton :disabled="loading || !changedMembers.length" @click="saveChanges">
          Save changes
        </LuiButton>
      </div>
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import type { OrbitMember } from '@/lib/api/api.interfaces'
import { computed, ref, watch } from 'vue'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { UserCog, Trash2 } from '@lucide/vue'
import { LuiDialog, LuiButton, useToast, LuiAvatar, LuiSelect, useConfirm } from '@luml/lui'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { OrbitRoleEnum } from '../orbits/orbits.interfaces'
import { deleteUserConfirmOptions } from '@/constants/confirm'
import { useUserStore } from '@/stores/user'
import { getErrorMessage } from '@/helpers/helpers'

const OPTIONS = [
  {
    label: 'Admin',
    value: OrbitRoleEnum.admin,
  },
  {
    label: 'Member',
    value: OrbitRoleEnum.member,
  },
]

type Props = {
  orbitId: string
}

const props = defineProps<Props>()

const organizationsStore = useOrganizationStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
const confirm = useConfirm()
const userStore = useUserStore()

const visible = ref(false)
const loading = ref(false)
const initialOrbitMembers = ref<OrbitMember[]>([])
const orbitMembers = ref<OrbitMember[]>([])
const selectedUserIds = ref<string[]>([])

const changedMembers = computed(() =>
  orbitMembers.value.filter(
    (member) =>
      initialOrbitMembers.value.find((newMember) => newMember.id === member.id)?.role !==
      member.role,
  ),
)

const memberOptions = computed(() => {
  const members = organizationsStore.organizationDetails?.members ?? []
  const existing = new Set(orbitMembers.value.map((member) => member.user.id))
  return members
    .filter(({ user }) => user.id !== userStore.getUserId && !existing.has(user.id))
    .map(({ user }) => ({
      value: user.id,
      label: user.email,
      searchText: `${user.email} ${user.full_name}`,
    }))
})

async function addUsers(): Promise<void> {
  if (loading.value || !selectedUserIds.value.length) return
  const organizationId = organizationsStore.organizationDetails?.id
  if (!organizationId) return

  const payloads = selectedUserIds.value.map((userId) => {
    return {
      role: OrbitRoleEnum.member,
      orbit_id: props.orbitId,
      user_id: userId,
    }
  })

  try {
    loading.value = true
    const results = await Promise.allSettled(
      payloads.map((payload) => orbitsStore.addMemberToOrbit(organizationId, payload)),
    )
    for (const result of results) {
      if (result.status === 'fulfilled') {
        orbitMembers.value.push({ ...result.value })
        initialOrbitMembers.value.push({ ...result.value })
      }
    }
    selectedUserIds.value = selectedUserIds.value.filter(
      (_, index) => results[index]?.status === 'rejected',
    )
    if (results.some((result) => result.status === 'fulfilled')) {
      toast.add(simpleSuccessToast('Members added to orbit'))
    }
    if (selectedUserIds.value.length) {
      toast.add(simpleErrorToast('Failed to add selected members to orbit. Please try again.'))
    }
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to add members to orbit')))
  } finally {
    loading.value = false
  }
}

async function getOrbitDetails() {
  loading.value = true
  try {
    const organizationId = organizationsStore.currentOrganization?.id
    if (!organizationId) throw new Error('Current organization not found')
    const details = await orbitsStore.getOrbitDetails(organizationId, props.orbitId)
    orbitMembers.value = details.members.map((member) => ({ ...member }))
    initialOrbitMembers.value = details.members.map((member) => ({ ...member }))
  } catch {
    toast.add(simpleErrorToast('Failed to load orbit details'))
  } finally {
    loading.value = false
  }
}

function onTrashClick(memberId: string) {
  confirm.require(
    deleteUserConfirmOptions(
      () => deleteMember(memberId),
      'You can add a user to your orbit at any time.',
    ),
  )
}

async function deleteMember(memberId: string) {
  try {
    loading.value = true
    const organizationId = organizationsStore.currentOrganization?.id
    if (!organizationId) throw new Error('Current organization not found')
    await orbitsStore.deleteMember(organizationId, props.orbitId, memberId)
    orbitMembers.value = orbitMembers.value.filter((member) => member.id !== memberId)
    initialOrbitMembers.value = initialOrbitMembers.value.filter((member) => member.id !== memberId)
    toast.add(simpleSuccessToast('The user has been successfully removed.'))
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to delete member')))
  } finally {
    loading.value = false
  }
}

async function saveChanges() {
  try {
    loading.value = true
    const organizationId = organizationsStore.currentOrganization?.id
    if (!organizationId) throw new Error('Current organization not found')
    const requests = changedMembers.value.map((member) =>
      orbitsStore.updateMember(organizationId, props.orbitId, { id: member.id, role: member.role }),
    )
    await Promise.all(requests)
    toast.add(simpleSuccessToast('Changes saved'))
    visible.value = false
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to save changes')))
  } finally {
    loading.value = false
  }
}

watch(visible, (val) => {
  if (val) {
    getOrbitDetails()
  } else {
    orbitMembers.value = []
    initialOrbitMembers.value = []
    selectedUserIds.value = []
  }
})
</script>

<style scoped>
.dialog-title {
  font-size: 20px;
  font-weight: 600;
  text-transform: uppercase;
}
.text {
  color: var(--p-text-muted-color);
  margin-bottom: 28px;
}
.form {
  display: flex;
  align-items: flex-start;
  gap: 16px;
}
.add-button {
  flex-shrink: 0;
  min-height: 46px;
  white-space: nowrap;
}
.footer-buttons {
  padding-top: 24px;
  width: 100%;
  display: flex;
  justify-content: flex-end;
}
.autocomplete {
  flex: 1 1 auto;
}
.body {
  padding: 28px 0 14px;
}
.placeholder {
  font-size: 20px;
}
.table-wrapper {
  overflow-x: auto;
  background: var(--p-content-background);
  border: 1px solid var(--p-content-border-color);
  padding: 16px;
  width: 100%;
  border-radius: 8px;
}
.table {
  min-width: 450px;
}
.table-header {
  font-weight: 500;
  text-align: left;
  border-bottom: 1px solid var(--p-divider-border-color);
  padding: 10px 0;
  margin-bottom: 12px;
}
.table-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.table-row {
  display: grid;
  grid-template-columns: 1fr 160px 35px;
  align-items: center;
  gap: 24px;
}
.cell {
  overflow: hidden;
  text-overflow: ellipsis;
}
.cell-user {
  display: flex;
  gap: 8px;
  align-items: center;
}
@media (max-width: 768px) {
  .form {
    flex-direction: column;
    gap: 8px;
  }
  .body {
    padding: 16px 0 8px;
  }
  .placeholder {
    font-size: 16px;
  }
}
</style>
