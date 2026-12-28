// Run with `claude plugin test <the built plugin>`: scripts/test_build_claude_plugin.py.
import type { McpToolResult, On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

const NOW = Date.UTC(2026, 2, 10, 18)
const JOB = '0123456789abcdef'
const BOX = `/made-up/ana/.agentm/watch/outbox/${JOB}.json`
const FATE = `/made-up/ana/.agentm/watch/fate/${JOB}`
const ME = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const OTHER = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'

/** Stands in for the disk and the app. `lacksApp`: this session is in a terminal. */
function machine(
  on: On,
  message: object | string | undefined,
  { lacksApp = false, refuses = false, breaks = false, drop = undefined as string | undefined, set = '', more = {} as Record<string, string> } = {},
) {
  const files = new Map<string, string>(Object.entries(more))
  if (message !== undefined) files.set(BOX, typeof message === 'string' ? message : JSON.stringify(message))
  const sent: string[] = []
  const clock = mock.clock(on, { now: NOW })
  mock.env(on, { HOME: '/made-up/ana', ...(set && { AGENTM_WATCH_HOME: set }) })
  const has = (path: string) => files.has(path) || [...files.keys()].some(name => name.startsWith(`${path}/`))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.id', () => ({ value: ME }))
  on('fs.exists', (_, e) => ({ value: has(e.path) }))
  on('fs.list', (_, e) => ({
    value: [...files].filter(([name]) => name.startsWith(`${e.path}/`)).map(([name, text]) => ({ name: name.slice(e.path.length + 1), kind: 'file' as const, size: text.length, mtimeMs: NOW })),
  }))
  on('fs.read', (_, e) => ({ value: files.get(e.path) ?? '' }))
  on('fs.stat', (_, e) => ({ value: { kind: 'file' as const, size: files.get(e.path)!.length, mtimeMs: NOW, version: 1, isLink: false } }))
  on('fs.write', (_, e) => {
    if (e.ifVersion === 0 && files.has(e.path)) return { value: { isSet: false, version: 1 } }
    files.set(e.path, e.text)
    return { value: { isSet: true, version: 1 } }
  })
  on('mcp.call', (_, { tool, args }): { value: McpToolResult } | { deny: string } => {
    if (lacksApp) return { deny: 'No such server.' }
    if (tool === 'send_message') {
      if (breaks) return { deny: 'The connection closed.' }
      if (!refuses) sent.push(`app ${args.session_id}: ${args.message}`)
    }
    return { value: { content: [{ type: 'text', text: '{}' }], isError: tool === 'send_message' && refuses } }
  })
  on('prompt.submit', (_, e) => {
    if (drop) return { text: e.text, drop }
    sent.push(`self: ${e.text}`)
    return { text: e.text }
  })
  return { files, sent, clock }
}

const start = ($: any) => $.session.start({ source: 'startup', cwd: '/code' })

test('a session takes its own message, once', async ($, on) => {
  const m = machine(on, { session: ME, app: 'local_1', text: 'Look at this.' })
  await start($)
  await m.clock.advance(15_000)
  expect(m.sent).toEqual(['self: Look at this.'])
  expect(m.files.get(FATE)).toBe('sending')
  expect(m.files.has(`${FATE}.done`)).toBe(true)
  await m.clock.advance(60_000)
  expect(m.sent.length).toBe(1)
})

test("another session's message is left to it first, and then sent by the app", async ($, on) => {
  const m = machine(on, { session: OTHER, app: 'local_2', text: 'Look at this.' })
  await start($)
  await m.clock.advance(15_000)
  expect(m.sent).toEqual([])
  expect(m.files.has(FATE)).toBe(false)
  await m.clock.advance(15_000)
  expect(m.sent).toEqual(['app local_2: Look at this.'])
  expect(m.files.has(`${FATE}.done`)).toBe(true)
})

test('nothing is sent once the watcher has given the job up', async ($, on) => {
  const m = machine(on, { session: ME, text: 'Look at this.' }, { more: { [FATE]: 'dropped' } })
  await start($)
  await m.clock.advance(60_000)
  expect(m.sent).toEqual([])
  expect(m.files.get(FATE)).toBe('dropped')
})

test('a session that must not or cannot reach the other leaves the job alone', async ($, on) => {
  const m = machine(on, { session: OTHER, app: 'local_2', text: 'x' }, { more: { [`/made-up/ana/.agentm/watch/held/${ME}`]: '{}' } })
  await start($)
  await m.clock.advance(60_000)
  expect(m.sent).toEqual([])
  expect(m.files.has(FATE)).toBe(false)
})

test('a session in a terminal leaves the job alone', async ($, on) => {
  const m = machine(on, { session: OTHER, app: 'local_2', text: 'x' }, { lacksApp: true })
  await start($)
  await m.clock.advance(60_000)
  expect(m.files.has(FATE)).toBe(false)
})

test('a refusal is written down, so that the job is offered again', async ($, on) => {
  const m = machine(on, { session: OTHER, app: 'local_2', text: 'x' }, { refuses: true })
  await start($)
  await m.clock.advance(60_000)
  expect(m.files.has(`${FATE}.failed`)).toBe(true)
  expect(m.files.has(`${FATE}.done`)).toBe(false)
})

test('a message its own session drops is written down too', async ($, on) => {
  const m = machine(on, { session: ME, text: 'x' }, { drop: 'A hook said no.' })
  await start($)
  await m.clock.advance(60_000)
  expect(m.files.has(`${FATE}.failed`)).toBe(true)
})

test('when nobody can tell, nothing is said and nothing is sent again', async ($, on) => {
  const m = machine(on, { session: OTHER, app: 'local_2', text: 'x' }, { breaks: true })
  await start($)
  await m.clock.advance(120_000)
  expect(m.files.get(FATE)).toBe('sending')
  expect(m.files.has(`${FATE}.failed`) || m.files.has(`${FATE}.done`)).toBe(false)
})

test('a session in a room leaves the job alone', async ($, on) => {
  const m = machine(on, { session: OTHER, app: 'local_2', text: 'x' })
  await $.session.start({ source: 'startup', cwd: `/made-up/ana/.agentm/watch/rooms/${JOB}` })
  await m.clock.advance(60_000)
  expect(m.files.has(FATE)).toBe(false)
})

test('a message that is nothing does not hold up the next one', async ($, on) => {
  const first = BOX.replace(JOB, '0000000000000000')
  const m = machine(on, { session: ME, text: 'Look at this.' }, { more: { [first]: 'null' } })
  await start($)
  await m.clock.advance(15_000)
  expect(m.sent).toEqual(['self: Look at this.'])
})

test('the folder can be named from the home folder', async ($, on) => {
  const box = BOX.replace('.agentm/watch', 'other')
  const m = machine(on, undefined, { set: '~/other', more: { [box]: JSON.stringify({ session: ME, text: 'Look at this.' }) } })
  await start($)
  await m.clock.advance(15_000)
  expect(m.sent).toEqual(['self: Look at this.'])
})

test('an empty outbox and a broken message do no harm', async ($, on) => {
  const m = machine(on, '{')
  await start($)
  await m.clock.advance(60_000)
  expect(m.sent).toEqual([])
  expect(m.files.has(FATE)).toBe(false)
})
