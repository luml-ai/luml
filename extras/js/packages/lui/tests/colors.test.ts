import { readdirSync, readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { expect, it } from 'vitest'

const names = ['transparent', ...Object.keys(createRequire(import.meta.url)('color-name'))]
const functions = 'rgba?|hsla?|hwb|(?:ok)?l(?:ab|ch)|color|device-cmyk'
const literal = new RegExp(
  String.raw`#[\da-f]{3,8}\b|(?<![\w-])(?:(?:${functions})\(|(?:${names.join('|')})(?![\w-]))`,
  'gi',
)

function literalColors(file: string): string[] {
  return readFileSync(file, 'utf8').match(literal) ?? []
}

it('detects transparent and hex colors in standalone stylesheets', () => {
  expect(literalColors(join(import.meta.dirname, 'colors.css'))).toEqual(['transparent', '#abc'])
})

it('keeps literal colors out of lui styles, including inline styles and editor themes', () => {
  const src = join(import.meta.dirname, '../src')
  for (const file of readdirSync(src, { encoding: 'utf8', recursive: true })) {
    if (/\.(css|vue|ts)$/.test(file)) expect(literalColors(join(src, file)), file).toEqual([])
  }
})
