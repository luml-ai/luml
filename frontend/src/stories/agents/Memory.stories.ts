import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { userEvent, within } from 'storybook/test'
import OrganizationScene from '../organization/OrganizationScene.vue'

async function openMemory(canvas: HTMLElement): Promise<void> {
  const view = within(canvas)
  await userEvent.click(await view.findByRole('tab', { name: 'Memory' }))
  await view.findByRole('table', { name: 'Memory checkpoints' })
}

const meta = {
  title: 'AgentProfilePage/Memory',
  component: OrganizationScene,
  args: { scene: { profile: 'online', memory: {} } },
  play: async ({ canvasElement }) => openMemory(canvasElement),
} satisfies Meta<typeof OrganizationScene>
export default meta
type Story = StoryObj<typeof meta>

export const Memory: Story = { name: 'Memory' }
export const MemoryBackupOff: Story = {
  name: 'MemoryBackupOff',
  args: { scene: { profile: 'online', memory: { schedule: null, checkpoints: [] } } },
}
export const MemoryBackupOn: Story = {
  name: 'MemoryBackupOn',
  args: { scene: { profile: 'online', memory: { checkpoints: [] } } },
}
export const RestoreCheckpoint: Story = {
  name: 'RestoreCheckpoint',
  play: async ({ canvasElement }) => {
    await openMemory(canvasElement)
    await userEvent.click(within(canvasElement).getAllByRole('button', { name: 'Restore' })[0]!)
    await within(canvasElement.ownerDocument.body).findByRole('dialog', {
      name: 'Restore checkpoint?',
    })
  },
}
export const MemoryOffline: Story = {
  name: 'MemoryOffline',
  args: { scene: { profile: 'offline', memory: {} } },
}
export const MemoryBackupFailed: Story = {
  name: 'MemoryBackupFailed',
  args: { scene: { profile: 'online', memory: { error: 'backup_failed' } } },
}
export const MemoryBucketUnavailable: Story = {
  name: 'MemoryBucketUnavailable',
  args: { scene: { profile: 'online', memory: { error: 'bucket_unavailable' } } },
}
export const RetiredMemory: Story = {
  name: 'RetiredMemory',
  args: { scene: { profile: 'retired', memory: {} } },
}
