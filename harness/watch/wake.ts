// Passes on the event watcher's messages to sessions that are open. The watcher
// (agentmwatch) runs outside the Claude app and leaves one in its outbox; this runs
// in every open session, and looks there. The session a message is for tells it to
// itself. If that one isn't running, another session in the app sends it with the
// app's own send_message, which starts it.
//
// A message changes nothing about what a session may do, and goes in as a message
// from a plugin: it approves nothing in the person's name.
// wiki/internals/Event-Watcher.md has the folders.
import type { EngineInterface, Register } from 'claude-code'

/** How often a session looks, in milliseconds. */
const LOOK = 15_000
/** How long a message is left for its own session before another one passes it on. */
const ITS_OWN_TURN = 20_000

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

async function look($: EngineInterface, cwd: string) {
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
      // A session held to reading sends nothing to another.
      if (cwd.startsWith(`${folder}/rooms/`) || (await $.fs.exists(`${folder}/held/${self}`))) continue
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

export const register: Register = on => {
  let timer: { cancel(): void } | undefined
  on('session.start', ($, e, next) => {
    timer?.cancel() // a cleared session starts again
    timer = $.clock.every(LOOK, () => look($, e.cwd))
    return next(e)
  })
}
