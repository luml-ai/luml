import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { featuresCell } from '@/fixtures/notebook-cells'
import NotebookRunnableCode from './NotebookRunnableCode.vue'

const meta = {
  title: 'Proposals/UIP-007/NotebookRunnableCode',
  component: NotebookRunnableCode,
  args: { slug: featuresCell.slug, source: featuresCell.source },
  parameters: { app: 'lumlflow', canvas: { width: 640 } },
} satisfies Meta<typeof NotebookRunnableCode>

export default meta
type Story = StoryObj<typeof meta>

export const Default: Story = {
  name: 'code with Run beside it',
}

export const Dirty: Story = {
  name: 'changed, not saved',
  args: { dirty: true, changedLines: [6, 7] },
}

export const Running: Story = {
  name: 'running',
  args: { running: true },
}
