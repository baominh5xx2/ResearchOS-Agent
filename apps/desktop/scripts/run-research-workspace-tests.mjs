import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const desktopRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const tempRoot = mkdtempSync(join(tmpdir(), 'researchos-desktop-vitest-'))
const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm'
const npx = process.platform === 'win32' ? 'npx.cmd' : 'npx'
const config = join(desktopRoot, 'vitest.research-workspace.config.mjs')

function run(command, args, options) {
  if (process.platform === 'win32') {
    return execFileSync(process.env.ComSpec ?? 'cmd.exe', ['/d', '/s', '/c', [command, ...args].join(' ')], options)
  }
  return execFileSync(command, args, options)
}

try {
  run(
    npm,
    [
      'install',
      '--prefix',
      tempRoot,
      '--ignore-scripts',
      '--no-save',
      '--package-lock=false',
      '--no-audit',
      '--no-fund',
      'vitest@4.1.10',
      'jsdom@29.1.1',
      'react@19.2.7',
      'react-dom@19.2.7',
      '@testing-library/react@16.3.2',
      'nanostores@1.4.2',
      '@nanostores/react@1.1.0'
    ],
    { cwd: desktopRoot, stdio: 'inherit' }
  )

  run(
    npx,
    [
      '--prefix',
      tempRoot,
      'vitest',
      'run',
      '--config',
      config,
      'src/app/research/research-workspace.test.tsx',
      '--reporter=dot'
    ],
    {
      cwd: desktopRoot,
      env: { ...process.env, RESEARCH_TEST_NODE_MODULES: join(tempRoot, 'node_modules') },
      stdio: 'inherit'
    }
  )
} finally {
  rmSync(tempRoot, { force: true, recursive: true })
}
