import { expect, test, type Locator, type Page } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('gridcell', { name: 'E001' })).toBeVisible()
})

function background(cell: Locator): Promise<string> {
  return cell.evaluate((element) => getComputedStyle(element).backgroundColor)
}

test('stripes follow data groups across virtual scrolling and single rows without grouping', async ({
  page,
}) => {
  const rows = page.locator('tr.data')
  const id = (name: string): Locator => page.getByRole('gridcell', { name })
  const first = await background(id('E001'))
  const second = await background(id('E002'))
  expect(second).not.toBe(first)
  for (let i = 0; i < 6; i++) {
    const colors = await rows
      .nth(i)
      .locator('td')
      .evaluateAll((cells) => [
        ...new Set(cells.map((cell) => getComputedStyle(cell).backgroundColor)),
      ])
    expect(colors).toEqual([i < 3 ? first : second])
  }
  const view = page.locator('.viewport')
  const height = (await rows.first().boundingBox())!.height
  await view.evaluate((element, top) => (element.scrollTop = top), 18 * height)
  await expect(id('E001')).toHaveCount(0)
  await expect(id('E007')).toHaveCSS('background-color', first)
  await expect(id('E008')).toHaveCSS('background-color', second)
  await view.evaluate((element) => (element.scrollTop = 0))
  await page.getByLabel('Compare three models').uncheck()
  await expect(id('E001')).toHaveCSS('background-color', first)
  await expect(id('E002')).toHaveCSS('background-color', second)
  await expect(id('E003')).toHaveCSS('background-color', first)
  await page.evaluate(() => (document.documentElement.dataset.theme = 'dark'))
  expect(await background(id('E001'))).not.toBe(await background(id('E002')))
})

for (const theme of ['light', 'dark']) {
  test('hovering an ID or model highlights the whole evaluation in ' + theme, async ({ page }) => {
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    const id = page.getByRole('gridcell', { name: 'E001' })
    const nextId = page.getByRole('gridcell', { name: 'E002' })
    const models = page.locator('td[aria-colindex="2"]')
    const base = await background(id)
    const stripe = await background(nextId)
    await id.hover()
    const hover = await background(id)
    expect(hover).not.toBe(base)
    expect(hover).not.toBe(stripe)
    for (const [cell, first, second] of [
      [id, hover, stripe],
      [models.nth(1), hover, stripe],
      [models.nth(3), base, hover],
    ] as const) {
      await cell.hover()
      for (const [has, expected] of [
        [id, first],
        [nextId, second],
      ] as const) {
        const cells = page.getByRole('rowgroup').filter({ has }).getByRole('gridcell')
        const colors = await cells.evaluateAll((items) =>
          items.map((item) => getComputedStyle(item).backgroundColor),
        )
        expect([...new Set(colors)]).toEqual([expected])
      }
    }
  })
}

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
      const id = cells[0].getBoundingClientRect()
      const pinned = cells[1].getBoundingClientRect()
      if (id.left !== viewport.left + element.clientLeft) return 'first column moved'
      if (pinned.left !== id.right || cells[1].textContent !== 'Atlas') return 'model moved'
      let edge = pinned.right
      for (const cell of cells.slice(2)) {
        const rect = cell.getBoundingClientRect()
        if (
          rect.left > edge ||
          rect.right <= pinned.right ||
          rect.left >= id.left + element.clientWidth
        )
          return 'gap or off-screen column'
        edge = rect.right
      }
      if (edge < id.left + element.clientWidth) return 'empty right edge'
    }
    return 'covered'
  })
  expect(result).toBe('covered')
  await expect(page.getByText('Input 400', { exact: true })).toBeVisible()
  await expect(page.getByText('Question', { exact: true })).toHaveCount(0)
  await expect(page.getByText('Inputs', { exact: true })).not.toBeInViewport()
  await expect(page.getByText('Outputs', { exact: true })).toBeVisible()
})

test('the Inputs label travels with the first input and disappears behind the pins', async ({
  page,
}) => {
  const label = page.getByText('Inputs', { exact: true })
  const question = page.getByRole('columnheader', { name: 'Question' })
  const model = page.getByRole('columnheader', { name: 'Model' })
  const pin = (await model.boundingBox())!
  const start = (await question.boundingBox())!.x
  const labelBox = (): Promise<{ left: number; right: number }> =>
    label.evaluate((element) => {
      const range = document.createRange()
      range.selectNodeContents(element)
      const { left, right } = range.getBoundingClientRect()
      return { left, right }
    })
  const initial = await labelBox()
  expect(initial.left).toBeGreaterThanOrEqual(start)
  expect(initial.left).toBeLessThan(start + 24)
  const offset = start - pin.x - pin.width + 100
  await page.locator('.viewport').evaluate((view, left) => (view.scrollLeft = left), offset)
  expect((await labelBox()).right).toBeLessThan(pin.x + pin.width)
  expect((await model.boundingBox())!.x).toBe(pin.x)
  expect((await question.boundingBox())!.x).toBe(start - offset)
})

test('a wide band button stays clickable as its first column scrolls behind the pin', async ({
  page,
}) => {
  await page.goto('/tests/feedback.html')
  const view = page.locator('.viewport')
  const button = page.getByRole('button', { name: 'Feedback' })
  const first = page.getByRole('columnheader', { name: '1', exact: true })
  await expect(first).toHaveCSS('width', '64px')
  const edge = (await first.boundingBox())!.x
  await view.evaluate((element) => (element.scrollLeft = 63))
  const before = (await button.boundingBox())!
  await view.evaluate((element) => (element.scrollLeft = 64))
  await expect(first).toHaveCount(0)
  await expect(button).toBeInViewport()
  expect((await button.boundingBox())!.x).toBe(before.x - 1)
  const y = before.y + before.height / 2
  await page.mouse.click(edge - 5, y)
  await expect(button).toHaveAttribute('aria-expanded', 'false')
  await page.mouse.click(edge + 5, y)
  await expect(button).toHaveAttribute('aria-expanded', 'true')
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
  const pinned = page.getByRole('columnheader', { name: 'Model', exact: true })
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
  const wrap = page.getByRole('switch', { name: 'Wrap text' })
  await expect(wrap).not.toBeChecked()
  await wrap.click()
  await expect(wrap).toBeChecked()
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

test('measures expanding rows and keeps the scroll range when their content leaves the viewport', async ({
  page,
}) => {
  await page.goto('/tests/expansion.html')
  const view = page.locator('.viewport')
  const first = page.getByRole('gridcell', { name: 'Layer 0', exact: true })
  const scrollHeight = (): Promise<number> => view.evaluate((element) => element.scrollHeight)
  await expect(first).toBeVisible()
  const collapsed = await scrollHeight()
  await first.click()
  const slider = page.getByRole('slider', { name: 'Logged step' })
  await expect(slider).toBeVisible()
  const height = Math.round((await page.locator('.expansion').boundingBox())!.height)
  const expanded = collapsed + height
  await expect.poll(scrollHeight).toBe(expanded)

  const box = (await slider.boundingBox())!
  await page.mouse.move(box.x + 5, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width - 1, box.y + box.height / 2, { steps: 4 })
  await page.mouse.up()
  await expect(page.getByRole('status')).toHaveText('Step 10')
  await slider.press('ArrowLeft')
  await expect(page.getByRole('status')).toHaveText('Step 9')
  await expect.poll(scrollHeight).toBe(expanded + 40)

  await view.evaluate((element) => (element.scrollTop = element.scrollHeight))
  await expect(slider).toHaveCount(0)
  await expect(page.getByRole('gridcell', { name: 'Layer 99' })).toBeInViewport()
  await expect.poll(scrollHeight).toBe(expanded + 40)
  await view.evaluate((element) => (element.scrollTop = 0))
  await expect(slider).toHaveValue('9')
  await first.click()
  await expect(slider).toHaveCount(0)
  await expect.poll(scrollHeight).toBe(collapsed)
})

test('arrow keys cross an expanded group only after its last data row', async ({ page }) => {
  await page.setViewportSize({ width: 800, height: 260 })
  await page.goto('/tests/expansion.html?grouped')
  const first = page.getByRole('gridcell', { name: 'Layer 0', exact: true })
  await expect(first).toBeVisible()
  const view = page.locator('.viewport')
  const height = await view.evaluate((element) => element.scrollHeight)
  await first.click()
  await expect.poll(() => view.evaluate((element) => element.scrollHeight)).toBeGreaterThan(height)
  await page.keyboard.press('ArrowDown')
  const active = page.locator('td.active')
  await expect(active).toHaveText('Layer 1')
  expect(await view.evaluate((element) => element.scrollTop)).toBe(0)
  await expect(active).toBeInViewport({ ratio: 1 })
  await page.keyboard.press('ArrowDown')
  await expect(active).toHaveText('Layer 2')
  await expect(active).toBeInViewport({ ratio: 1 })
  await page.keyboard.press('ArrowUp')
  await expect(active).toHaveText('Layer 1')
  await expect(active).toBeInViewport({ ratio: 1 })
})
