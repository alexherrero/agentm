// Passes on the event watcher's messages to sessions that are open. The watcher
// (agentmwatch) runs outside the Claude app and leaves one in its outbox; this runs
// in every open session, and looks there. The session a message is for tells it to
// itself. If that one isn't running, another session in the app sends it with the
// app's own send_message, which starts it.
//
// A message changes nothing about what a session may do, and goes in as a message
// from a plugin: it approves nothing in the person's name. The words are the
// watcher's and no model touches them, so a session held to reading passes them on
// like any other: it can't write in the outbox.
//
// It also moves a session that the watcher started, or woke with the claude command,
// to the sidebar's section Now, once. Only the app's tools can, so the watcher leaves
// the app's id of it in now/, and one open session moves it.
// wiki/internals/Event-Watcher.md has the folders.
import type { EngineInterface, Register } from 'claude-code'

/** How often a session looks, in milliseconds. */
const LOOK = 15_000
/** How long a message is left for its own session before another one passes it on. */
const ITS_OWN_TURN = 20_000

/** How long a session may take to show up in the app before its move is given up. */
const A_DAY = 24 * 60 * 60_000
/** The sections a session may be moved to Now from. Any other is the person's own. */
const BY_WHEN = ['soon', 'later', 'whenever']

const JOB = /^([0-9a-f]{16})\.json$/

type Message = { session: string; app?: string; text: string }

async function watchFolder($: EngineInterface): Promise<string | undefined> {
  const set = await $.env.get('AGENTM_WATCH_HOME')
  if (set?.startsWith('/')) return set
  const home = await $.env.get('HOME')
  if (!home) return undefined
  return set?.startsWith('~/') ? `${home}/${set.slice(2)}` : `${home}/.agentm/watch`
}

/** Whether the app has the session, and this one can reach it. */
async function canReach($: EngineInterface, id: string): Promise<boolean> {
  try {
    return !(await $.mcp.call('ccd_session_mgmt', 'get_session', { session_id: id })).isError
  } catch {
    return false // a terminal, or a background session
  }
}

async function look($: EngineInterface) {
  const folder = await watchFolder($)
  if (!folder || !(await $.fs.exists(`${folder}/outbox`))) return
  const self = await $.session.id()
  for (const entry of await $.fs.list(`${folder}/outbox`)) {
    const job = JOB.exec(entry.name)?.[1]
    if (!job) continue
    const at = `${folder}/outbox/${entry.name}`
    let message: Message
    let age: number
    try {
      message = JSON.parse(await $.fs.read(at))
      age = (await $.clock.now()) - (await $.fs.stat(at)).mtimeMs
    } catch {
      continue // taken back in the meantime
    }
    if (typeof message?.session !== 'string' || typeof message.text !== 'string') continue
    const isMine = message.session === self
    if (!isMine) {
      if (!message.app || age < ITS_OWN_TURN) continue
      if (!(await canReach($, message.app))) continue
    }
    // Whoever makes this file has the last word on the job. The watcher makes it
    // too, when it gives the job up, so a message is never sent after that.
    const fate = `${folder}/fate/${job}`
    const { isSet } = await $.fs.write(fate, 'sending', { ifVersion: 0 })
    if (!isSet) continue
    // If either call throws, nobody knows whether it went out. Nothing is written
    // then, and the watcher says so and doesn't try again.
    let isRefused: boolean
    if (isMine) {
      isRefused = (await $.prompt.submit({ text: message.text, wait: false })).drop !== undefined
    } else {
      isRefused = (await $.mcp.call('ccd_session_mgmt', 'send_message', { session_id: message.app!, message: message.text })).isError === true
    }
    await $.fs.write(`${fate}${isRefused ? '.failed' : '.done'}`, '')
  }
}

/** What one of the app's tools answers, undefined when it can't be asked or can't say. */
async function ask($: EngineInterface, server: string, tool: string, args: Record<string, unknown>): Promise<any> {
  try {
    const { content, isError } = await $.mcp.call(server, tool, args)
    const first = content[0]
    return !isError && first?.type === 'text' ? JSON.parse(first.text ?? '') : undefined
  } catch {
    return undefined // a terminal, or a background session
  }
}

const plain = (name: unknown) => String(name).trim().toLowerCase()

async function moveToNow($: EngineInterface) {
  const folder = await watchFolder($)
  if (!folder || !(await $.fs.exists(`${folder}/now`))) return
  const entries = await $.fs.list(`${folder}/now`)
  const names = new Set(entries.map(entry => entry.name))
  const now = await $.clock.now()
  let sections: any
  for (const entry of entries) {
    const job = JOB.exec(entry.name)?.[1]
    if (!job || names.has(job) || now - entry.mtimeMs > A_DAY) continue
    sections ??= await ask($, 'ccd_sidebar', 'list_sections', {})
    if (!Array.isArray(sections)) return // another session may have the app's tools, or this one later
    let id: unknown
    try {
      id = JSON.parse(await $.fs.read(`${folder}/now/${entry.name}`))?.app
    } catch {
      continue
    }
    if (typeof id !== 'string') continue
    const session = await ask($, 'ccd_session_mgmt', 'get_session', { session_id: id })
    if (!session || session.group === undefined) continue // the app doesn't list it yet, or doesn't say where
    // Whoever makes this file decides, and nobody decides again: once it was moved, it
    // stays wherever the person puts it.
    if (!(await $.fs.write(`${folder}/now/${job}`, '', { ifVersion: 0 })).isSet) continue
    const to = sections.find(section => section.kind === 'manual' && plain(section.name) === 'now')
    const isFree = session.group === null || BY_WHEN.includes(plain(session.group.name))
    if (!to || !isFree || session.pinned || session.nestedUnder || session.sideChat || session.isArchived) continue
    await ask($, 'ccd_sidebar', 'move_sessions', { session_ids: [id], section_id: to.id })
  }
}

export const register: Register = on => {
  let timers: { cancel(): void }[] = []
  on('session.start', ($, e, next) => {
    for (const timer of timers) timer.cancel() // a cleared session starts again
    timers = [$.clock.every(LOOK, () => look($)), $.clock.every(LOOK, () => moveToNow($))]
    return next(e)
  })
}
