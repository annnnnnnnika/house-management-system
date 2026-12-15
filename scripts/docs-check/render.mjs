import { readdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright-core'

const root = process.argv[2] ?? '.'
const diagramBundle = fileURLToPath(new URL('./node_modules/mermaid/dist/mermaid.min.js', import.meta.url))

async function collect(directory) {
  const sources = []
  const entries = await readdir(directory, { withFileTypes: true })
  for (const entry of entries) {
    const path = join(directory, entry.name)
    if (entry.isDirectory()) {
      sources.push(...await collect(path))
    } else if (entry.name.endsWith('.mmd') || entry.name.endsWith('.md')) {
      const content = await readFile(path, 'utf8')
      if (entry.name.endsWith('.mmd')) {
        sources.push([path, content])
      } else {
        for (const [index, match] of [...content.matchAll(/^\x60{3}mermaid[ \t]*\r?\n([\s\S]*?)^\x60{3}[ \t]*$/gm)].entries()) {
          sources.push([`${path}#mermaid-${index + 1}`, match[1]])
        }
      }
    }
  }
  return sources
}

const sources = await collect(join(root, 'docs'))
const readme = await readFile(join(root, 'README.md'), 'utf8')
for (const [index, match] of [...readme.matchAll(/^\x60{3}mermaid[ \t]*\r?\n([\s\S]*?)^\x60{3}[ \t]*$/gm)].entries()) {
  sources.push([`README.md#mermaid-${index + 1}`, match[1]])
}

if (!sources.length) {
  throw new Error('No Mermaid diagrams found')
}

const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || undefined })
try {
  const page = await browser.newPage()
  await page.route('**/*', route => route.abort())
  await page.addScriptTag({ path: diagramBundle })
  await page.evaluate(() => window.mermaid.initialize({ startOnLoad: false, securityLevel: 'strict' }))
  for (const [index, [path, definition]] of sources.entries()) {
    try {
      const svg = await page.evaluate(async ({ definition, index }) => {
        return (await window.mermaid.render(`diagram-${index}`, definition)).svg
      }, { definition, index })
      if (!svg.startsWith('<svg')) throw new Error('Expected rendered SVG')
      console.log(path)
    } catch (error) {
      console.error(`${path} — ${error.message}`)
      process.exitCode = 1
    }
  }
} finally {
  await browser.close()
}
