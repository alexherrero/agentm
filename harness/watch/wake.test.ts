// Run with `claude plugin test <the built plugin>`: scripts/test_build_claude_plugin.py.
import type { McpToolResult, On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

const NOW = Date.UTC(2026, 2, 10, 18)
const JOB = '0123456789abcdef'
const BOX = `/made-up/ana/.agentm/watch/outbox/${JOB}.json`
const FATE = `/made-up/ana/.agentm/watch/fate/${JOB}`
const ME = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const OTHER = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'

/**
 * Stands in for the disk and the app. `lacksApp`: this session is in a terminal. `app`: what the
 * app's tools answer, and a refusal for undefined. `left`: when the files were left there.
 */
function machine(
  on: On,
  message: object | string | undefined,
  { lacksApp = false, refuses = false, breaks = false, drop = undefined as string | undefined, set = '', more = {} as Record<string, string>, app = undefined as ((tool: string, args: any, server: string) => unknown) | undefined, left = NOW } = {},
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
    value: [...files].filter(([name]) => name.startsWith(`${e.path}/`)).map(([name, text]) => ({ name: name.slice(e.path.length + 1), kind: 'file' as const, size: text.length, mtimeMs: left })),
  }))
  on('fs.read', (_, e) => ({ value: files.get(e.path) ?? '' }))
  on('fs.stat', (_, e) => ({ value: { kind: 'file' as const, size: files.get(e.path)!.length, mtimeMs: NOW, version: 1, isLink: false } }))
  on('fs.write', (_, e) => {
    if (e.ifVersion === 0 && files.has(e.path)) return { value: { isSet: false, version: 1 } }
    files.set(e.path, e.text)
    return { value: { isSet: true, version: 1 } }
  })
  on('mcp.call', (_, { server, tool, args }): { value: McpToolResult } | { deny: string } => {
    if (lacksApp) return { deny: 'No such server.' }
    if (app) {
      const answer = app(tool, args, server)
      return { value: { content: [{ type: 'text', text: answer === undefined ? 'No.' : JSON.stringify(answer) }], isError: answer === undefined } }
    }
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

test("a session held to reading passes on the watcher's words like any other", async ($, on) => {
  const m = machine(on, { session: OTHER, app: 'local_2', text: 'x' }, { more: { [`/made-up/ana/.agentm/watch/held/${ME}`]: '{}' } })
  await start($)
  await m.clock.advance(30_000)
  expect(m.sent).toEqual(['app local_2: x'])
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

// ── to Now ───────────────────────────────────────────────────────────────────

const ASKED = `/made-up/ana/.agentm/watch/now/${JOB}.json`
const DECIDED = `/made-up/ana/.agentm/watch/now/${JOB}`
const SECTIONS = ['Pixels', 'Now', 'Soon', 'Later', 'Whenever'].map(name => ({ id: `cg-${name}`, kind: 'manual', name }))

/** The watcher's session local_1, in an app that has these sections. */
function sidebar(on: On, row: () => object | undefined, { sections = (() => SECTIONS) as () => unknown, left = NOW, refuses = false } = {}) {
  const moves: unknown[] = []
  const asked: string[] = []
  const m = machine(on, undefined, {
    left,
    more: { [ASKED]: '{"app":"local_1"}' },
    app: (tool, args, server) => {
      asked.push(tool)
      if (server !== (tool === 'get_session' ? 'ccd_session_mgmt' : 'ccd_sidebar')) return undefined
      if (tool === 'list_sections') return sections()
      if (tool === 'get_session') return args.session_id === 'local_1' ? row() : undefined
      if (tool !== 'move_sessions') return undefined
      moves.push(args)
      return refuses ? undefined : {}
    },
  })
  return { ...m, moves, asked }
}

const TO_NOW = [{ session_ids: ['local_1'], section_id: 'cg-Now' }]
const inSection = (name: string) => ({ group: { id: `cg-${name}`, name }, pinned: false })

for (const [where, row] of Object.entries({ 'no section': { group: null }, Soon: inSection('Soon'), Later: inSection('Later'), Whenever: inSection('Whenever') })) {
  test(`the watcher's session goes to Now from ${where}, once`, async ($, on) => {
    const m = sidebar(on, () => row)
    await start($)
    await m.clock.advance(15_000)
    expect(m.moves).toEqual(TO_NOW)
    await m.clock.advance(600_000) // it still says the same place, as if the person had dragged it back
    expect(m.moves).toEqual(TO_NOW)
    expect(m.sent).toEqual([])
  })
}

for (const [what, row] of Object.entries({
  "in a section of the person's own": inSection('Pixels'),
  'in Now already': inSection('Now'),
  pinned: { group: null, pinned: true },
  'under another session': { group: null, nestedUnder: 'local_9' },
  'a side chat': { group: null, sideChat: true },
  archived: { group: null, isArchived: true },
})) {
  test(`a session that is ${what} stays there, for good`, async ($, on) => {
    let now: object = row
    const m = sidebar(on, () => now)
    await start($)
    await m.clock.advance(15_000)
    now = { group: null }
    await m.clock.advance(60_000)
    expect(m.moves).toEqual([])
    expect(m.files.has(DECIDED)).toBe(true)
  })
}

test('without a section named Now nothing moves', async ($, on) => {
  const m = sidebar(on, () => ({ group: null }), { sections: () => [...SECTIONS.filter(s => s.name !== 'Now'), { id: 'sessions', kind: 'sessions', name: 'Now' }] })
  await start($)
  await m.clock.advance(60_000)
  expect(m.moves).toEqual([])
})

test('a session the app does not list yet, or not where, is waited for', async ($, on) => {
  let row: object | undefined
  const m = sidebar(on, () => row)
  await start($)
  await m.clock.advance(60_000)
  row = { pinned: false }
  await m.clock.advance(60_000)
  expect(m.moves).toEqual([])
  expect(m.files.has(DECIDED)).toBe(false)
  row = { group: null }
  await m.clock.advance(15_000)
  expect(m.moves).toEqual(TO_NOW)
})

test("without the app's tools, or its window, the move is left for later", async ($, on) => {
  let sections: unknown
  const m = sidebar(on, () => ({ group: null }), { sections: () => sections })
  await start($)
  await m.clock.advance(60_000)
  expect(m.asked.includes('get_session')).toBe(false)
  expect(m.files.has(DECIDED)).toBe(false)
  sections = SECTIONS
  await m.clock.advance(15_000)
  expect(m.moves).toEqual(TO_NOW)
})

test('a session in a terminal leaves the move alone', async ($, on) => {
  const m = machine(on, undefined, { lacksApp: true, more: { [ASKED]: '{"app":"local_1"}' } })
  await start($)
  await m.clock.advance(60_000)
  expect(m.files.has(DECIDED)).toBe(false)
})

test('after a day it is given up, and the app is not asked any more', async ($, on) => {
  let row: object | undefined
  const m = sidebar(on, () => row, { left: NOW - 24 * 60 * 60_000 + 30_000 })
  await start($)
  await m.clock.advance(30_000)
  const before = m.asked.length
  expect(before > 0).toBe(true)
  row = { group: null }
  await m.clock.advance(60_000)
  expect(m.asked.length).toBe(before)
  expect(m.moves).toEqual([])
})

test('of two open sessions only one moves it', async ($, on) => {
  const m = sidebar(on, () => {
    m.files.set(DECIDED, '') // the other one, at the same moment
    return { group: null }
  })
  await start($)
  await m.clock.advance(60_000)
  expect(m.moves).toEqual([])
})

test('a move that fails is not tried again, and holds up no message', async ($, on) => {
  const m = sidebar(on, () => ({ group: null }), { refuses: true })
  m.files.set(BOX, JSON.stringify({ session: ME, text: 'Look at this.' }))
  await start($)
  await m.clock.advance(60_000)
  expect(m.moves).toEqual(TO_NOW)
  expect(m.sent).toEqual(['self: Look at this.'])
  expect(m.files.has(`${FATE}.failed`)).toBe(false)
})

test('a request that is nothing does not hold up the next one', async ($, on) => {
  const m = sidebar(on, () => ({ group: null }))
  for (const [n, text] of ['{', 'null', '{"app":7}'].entries()) m.files.set(ASKED.replace(JOB, `000000000000000${n}`), text)
  const last = ASKED.replace(JOB, 'ffffffffffffffff')
  m.files.set(last, m.files.get(ASKED)!)
  m.files.delete(ASKED)
  await start($)
  await m.clock.advance(15_000)
  expect(m.moves).toEqual(TO_NOW)
})
