import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { evaluateCell, trainModelCell } from '@/fixtures/notebook-cells'
import ExpandedCell from './ExpandedCell.vue'

const meta = {
  title: 'Proposals/UIP-007/ExpandedCell',
  component: ExpandedCell,
  args: { cell: evaluateCell },
  parameters: { app: 'lumlflow', base: 'Blocks/ExpandedCell', frame: { width: 1440, height: 900 } },
} satisfies Meta<typeof ExpandedCell>

export default meta
type Story = StoryObj<typeof meta>

export const Output: Story = {
  name: 'first output tab',
}

export const Code: Story = {
  name: 'code tab: Run beside the code',
  args: { cell: trainModelCell, initialTab: 'code' },
}
