import { readFileSync } from 'node:fs'
import { test, expect } from '@playwright/test'

const express = new URL('../../../wasm/packages/luml-express/luml_express/', import.meta.url)
const styles = readFileSync(new URL('_cards.css', express), 'utf8')
const viewer = readFileSync(new URL('prompt_optimization/graph_viewer.html', express), 'utf8')

for (const legacy of [false, true]) {
  test(`explores a ${legacy ? 'legacy' : 'current'} embedded prompt graph in the card sandbox`, async ({
    page,
  }) => {
    const ids = legacy ? '' : 'data-source="0" data-target="1"'
    const html = `<!doctype html>
      <style>* { box-sizing: border-box; margin: 0 } ${styles}</style>
      <div class="graph" style="width:624px;height:144px">
        <svg width="624" height="144">
          <path class="edge" d="M272 86 C312 86 312 86 352 86" ${ids}/>
          <circle cx="272" cy="86" r="4"/><circle cx="352" cy="86" r="4"/>
        </svg>
        <article class="node" style="left:32px;top:32px"><header><strong>Input</strong></header><div>text</div></article>
        <article class="node" style="left:352px;top:32px"><header><strong>Output</strong></header><div>text</div></article>
      </div>${viewer}`
    await page.setContent('<iframe sandbox="allow-scripts" width="800" height="420"></iframe>')
    await page.locator('iframe').evaluate((frame: HTMLIFrameElement, src) => {
      frame.srcdoc = src
    }, html)
    const card = page.frameLocator('iframe')
    const zoom = card.getByLabel('Zoom percentage')
    const node = card.locator('.node').first()
    const line = card.locator('.edge')
    const port = card.locator('circle').first()
    await expect(zoom).toHaveValue('100')
    await card.getByRole('button', { name: 'Zoom out' }).click()
    await expect(zoom).toHaveValue('80')
    const start = await node.boundingBox()
    if (!start) throw new Error('Missing input node')
    const drag = async (x: number, y: number) => {
      await page.mouse.move(x, y)
      await page.mouse.down()
      await page.mouse.move(x + 40, y + 20, { steps: 4 })
      await page.mouse.up()
    }
    await drag(start.x + 12, start.y + 12)
    await expect(node).toHaveCSS('left', '82px')
    await expect(port).toHaveAttribute('cx', '322')
    await expect(line).toHaveAttribute('d', /^M322 111 /)
    await drag(60, 60)
    expect((await node.boundingBox())?.x).toBeCloseTo(start.x + 80, 0)
    await page.mouse.wheel(0, -180)
    await expect.poll(async () => Number(await zoom.inputValue())).toBeGreaterThan(80)
    await zoom.fill('125')
    await zoom.press('Enter')
    await card.getByRole('button', { name: 'Zoom out' }).click()
    await expect(zoom).toHaveValue('100')
    await card.getByRole('button', { name: 'Fit graph' }).click()
    await expect(node).toHaveCSS('left', '82px')
    await card.getByRole('button', { name: 'Reset layout' }).click()
    await expect(node).toHaveCSS('left', '32px')
    await expect(line).toHaveAttribute('d', 'M272 86 C312 86 312 86 352 86')
    await node.press('ArrowDown')
    await expect(port).toHaveAttribute('cy', '96')
  })
}
