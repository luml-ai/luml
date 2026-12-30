import type { Meta, StoryObj } from '@storybook/vue3-vite'
import type { TableBlock } from '@/components/CellOutputTabContent/preview'
import { longTablePreview, ticketsTablePreview } from '../fixtures'
import CellTable from './CellTable.vue'

const tableOf = (content: typeof longTablePreview) =>
  (content.status === 'ready' ? content.blocks[0] : undefined) as TableBlock

const meta = {
  title: 'Proposals/UIP-007/CellTable',
  component: CellTable,
  args: { block: tableOf(ticketsTablePreview) },
  parameters: { app: 'lumlflow', base: 'Components/CellOutputTabContent', canvas: { width: 840 } },
} satisfies Meta<typeof CellTable>

export default meta
type Story = StoryObj<typeof meta>

export const LongText: Story = { name: 'long text: two lines, then clipped' }

export const Numbers: Story = {
  name: 'short values: six rows, the rest scroll',
  args: { block: tableOf(longTablePreview) },
}
