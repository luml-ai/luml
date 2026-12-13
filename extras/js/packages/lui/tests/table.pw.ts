import { expect, test, type Page } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('gridcell', { name: 'E001' })).toBeVisible()
})

test('partially visible groups keep a native span and the sticky header while paging', async ({
  page,
}) => {
  const view = page.locator('.viewport')
  const header = page.locator('thead')
  const headerTop = (await header.boundingBox())!.y
  const height = (await page.getByText('Atlas').first().boundingBox())!.height
  const rowHeight = (await page.getByRole('gridcell', { name: 'Atlas' }).first().boundingBox())!
    .height
  await view.evaluate((element, offset) => (element.scrollTop = offset), rowHeight * 31)
  const id = page.getByRole('gridcell', { name: 'E011' })
  await expect(id).toHaveAttribute('rowspan', '3')
  const box = (await id.boundingBox())!
  const sticky = (await header.boundingBox())!
  expect(sticky.y).toBe(headerTop)
  expect(box.height).toBe(rowHeight * 3)
  expect(box.y).toBeLessThan(sticky.y + sticky.height)
  expect(box.y + box.height).toBeGreaterThan(sticky.y + sticky.height + height)
  await expect(page.getByRole('gridcell', { name: 'E001' })).toHaveCount(0)
  await view.evaluate((element) => (element.scrollTop = element.scrollHeight))
  await expect(page.getByText('60 of 300 evals', { exact: false })).toBeVisible()
  await expect(page.getByRole('gridcell', { name: 'E030' })).toHaveAttribute('rowspan', '3')
})

test('400 input columns cover the viewport on each scroll frame with only visible cells mounted', async ({
  page,
}) => {
  const result = await page.locator('.viewport').evaluate(async (element) => {
    const viewport = element.getBoundingClientRect()
    const max = element.scrollWidth - element.clientWidth
    for (const fraction of [0.1, 0.4, 0.85, 0.5, 1]) {
      element.scrollLeft = max * fraction
      await new Promise(requestAnimationFrame)
      const row = element.querySelector('tbody tr:not([aria-hidden])')!
      const cells = [...row.querySelectorAll('td[aria-colindex]')]
      const pinned = cells[0].getBoundingClientRect()
      if (pinned.left !== viewport.left + element.clientLeft) return 'first column moved'
      let edge = pinned.right
      for (const cell of cells.slice(1)) {
        const rect = cell.getBoundingClientRect()
        if (
          rect.left > edge ||
          rect.right <= pinned.right ||
          rect.left >= pinned.left + element.clientWidth
        )
          return 'gap or off-screen column'
        edge = rect.right
      }
      if (edge < pinned.left + element.clientWidth) return 'empty right edge'
    }
    return 'covered'
  })
  expect(result).toBe('covered')
  await expect(page.getByText('Input 400', { exact: true })).toBeVisible()
  await expect(page.getByText('Question', { exact: true })).toHaveCount(0)
  await expect(page.getByText('Inputs', { exact: true })).toBeVisible()
  await expect(page.getByText('Outputs', { exact: true })).toBeVisible()
})

test('dragged widths survive reload and double-click fits a column again', async ({ page }) => {
  const short = page.getByRole('columnheader', { name: 'Model', exact: true })
  const long = page.getByRole('columnheader', { name: 'Question', exact: true })
  const initial = (await short.boundingBox())!.width
  expect(initial).toBeLessThan((await long.boundingBox())!.width)
  const handle = page.getByRole('separator', { name: 'Resize Model' })
  const { x, y } = (await handle.boundingBox())!
  await page.mouse.move(x + 2, y + 10)
  await page.mouse.down()
  await page.mouse.move(x + 82, y + 10)
  await page.mouse.up()
  await expect.poll(async () => (await short.boundingBox())?.width).toBe(initial + 80)
  await page.reload()
  await expect(short).toBeVisible()
  expect((await short.boundingBox())!.width).toBe(initial + 80)
  await handle.dblclick()
  expect((await short.boundingBox())!.width).toBe(initial)
})

test('a drag continues behind the pinned column and survives reload', async ({ page }) => {
  const question = page.getByRole('columnheader', { name: 'Question', exact: true })
  const pinned = page.getByRole('columnheader', { name: 'Eval', exact: true })
  const initial = (await question.boundingBox())!
  const first = (await pinned.boundingBox())!
  const offset = initial.x + initial.width - (first.x + first.width) - 30
  await page.locator('.viewport').evaluate((view, left) => (view.scrollLeft = left), offset)
  const handle = page.getByRole('separator', { name: 'Resize Question' })
  const { x, y } = (await handle.boundingBox())!
  await page.mouse.move(x + 2, y + 10)
  await page.mouse.down()
  await page.mouse.move(x - 38, y + 10)
  await expect(handle).toHaveCount(0)
  await page.mouse.move(x - 58, y + 10)
  await page.mouse.up()
  await page.reload()
  await page.locator('.viewport').evaluate((view) => (view.scrollLeft = 0))
  await expect(question).toHaveCSS('width', initial.width - 60 + 'px')
})

test('resizing different columns in two open tabs preserves both widths', async ({
  page,
  context,
}) => {
  const other = await context.newPage()
  await other.goto('/')
  await expect(other.getByRole('columnheader', { name: 'Question' })).toBeVisible()

  async function resize(tab: Page, name: string): Promise<number> {
    const header = tab.getByRole('columnheader', { name, exact: true })
    const initial = (await header.boundingBox())!.width
    const handle = tab.getByRole('separator', { name: 'Resize ' + name })
    const { x, y } = (await handle.boundingBox())!
    await tab.mouse.move(x + 2, y + 10)
    await tab.mouse.down()
    await tab.mouse.move(x + 52, y + 10)
    await tab.mouse.up()
    return initial + 50
  }

  const model = await resize(page, 'Model')
  const question = await resize(other, 'Question')
  await page.reload()
  await expect(page.getByRole('columnheader', { name: 'Model' })).toHaveCSS('width', model + 'px')
  await expect(page.getByRole('columnheader', { name: 'Question' })).toHaveCSS(
    'width',
    question + 'px',
  )
})

test('wrap, full value dialog, copy and navigation work across spans and virtual boundaries', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-write', 'clipboard-read'])
  const question = page.getByRole('gridcell', { name: /^Question 1\./ }).first()
  const text = await question.innerText()
  const line = (await question.boundingBox())!.height
  await page.getByLabel('Wrap text').check()
  expect((await question.boundingBox())!.height).toBeGreaterThan(line)
  await question.dblclick()
  await expect(page.getByRole('dialog')).toContainText(text)
  await page.keyboard.press('Escape')
  const grid = page.getByRole('grid')
  await expect(grid).toBeFocused()
  await page.keyboard.press('Control+c')
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(text)
  await page.getByRole('gridcell', { name: 'E001' }).click()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toContainText('E002')
  await page.keyboard.press('Escape')
  await expect(grid).toBeFocused()
  for (let index = 0; index < 18; index++) await page.keyboard.press('ArrowRight')
  for (let index = 0; index < 12; index++) await page.keyboard.press('ArrowDown')
  const selected = page.locator('td.active')
  await expect(selected).toBeInViewport()
  await expect(selected).toHaveText('v20')
})

test('the demo sorts whole evals by the first score and also supports ungrouped rows', async ({
  page,
}) => {
  const accuracy = page.getByRole('button', { name: /Accuracy/ })
  await accuracy.click()
  const firstScore = page.locator('td[aria-colindex="3"]').first()
  await expect(firstScore).toHaveText('0.000')
  await expect(page.locator('tbody .data').first()).toContainText('Atlas')
  await accuracy.click()
  await expect(firstScore).toHaveText('1.000')
  await page.getByLabel('Compare three models').uncheck()
  await expect(page.getByText('Cedar')).toHaveCount(0)
  await expect(page.locator('tbody [rowspan="3"]')).toHaveCount(0)
  await expect(page.locator('td[aria-colindex="2"]').first()).toHaveText('1.000')
})
