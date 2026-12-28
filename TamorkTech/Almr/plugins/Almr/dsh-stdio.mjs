import { fork } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

const profilePatch = mkdtempSync(join(tmpdir(), 'almr-dsh-'))
process.on('exit', () => rmSync(profilePatch, { recursive: true, force: true }))
const overlay = join(profilePatch, 'overlay.yml')
writeFileSync(overlay, JSON.stringify([{ insert: [
  { id: 'workspace', name: '@deepseek-ai/dsh-workspace' },
  { id: 'almr-control', name: fileURLToPath(new URL('./dsh-control.mjs', import.meta.url)).replaceAll('\\', '/') },
] }]))

const child = fork(process.argv[2], ['--profile', 'acp', '--patch', overlay], {
  stdio: ['pipe', 'pipe', 'inherit', 'ipc'],
  windowsHide: true,
})
const input = createInterface({ input: process.stdin })
const output = createInterface({ input: child.stdout })
const methods = new Set(['almr/compact', 'almr/delete', 'almr/historyInfo'])
const write = message => process.stdout.write(JSON.stringify(message) + '\n')

output.on('line', line => process.stdout.write(line + '\n'))
input.on('line', line => {
  const message = JSON.parse(line)
  if (!methods.has(message.method)) {
    child.stdin.write(line + '\n')
    return
  }
  child.send({ almr: message }, error => {
    if (error) write({ jsonrpc: '2.0', id: message.id, error: { code: -32603 } })
  })
})
child.on('message', message => { if (message?.almr) write(message.almr) })
input.on('close', () => child.stdin.end())
child.stdin.on('error', error => {
  if (error.code !== 'EPIPE' && error.code !== 'ERR_STREAM_DESTROYED') child.kill()
})
child.on('close', code => {
  process.stdin.pause()
  input.close()
  process.exitCode = code ?? 1
})
