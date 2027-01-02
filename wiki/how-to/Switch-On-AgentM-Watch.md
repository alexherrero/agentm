<!-- mode: how-to -->
# How to switch on AgentM Watch in Antigravity

> [!NOTE]
> **Goal:** Let AgentM's event watcher start and wake sessions in the Antigravity app, and switch that off again.
> **Prereqs:** A Mac with the Antigravity app, AgentM installed from a release, and a Claude Code plugin that gives [the event watcher](Event-Watcher) its list of what to look for. The list also says which app a job opens in. If yours says Claude, you don't need this page, though with AgentM Watch on, a comment can also wake the Antigravity session that made a pull request.

AgentM's event watcher looks at GitHub every 30 minutes and starts a session when something needs one. It can't start sessions in Antigravity from outside the app. AgentM Watch is a small helper that runs inside the app and does that part.

An install or an update puts AgentM Watch in the app, switched off. If you update from 10.41.0 or older, run `agentm-update` twice: the first run is still done by the old version, which doesn't know AgentM Watch. Otherwise it arrives with your next update. Only you can switch it on, and you do it once.

## Steps

### 1. Switch it on

1. Open Antigravity.
2. Open the **Automations** page.
3. Find **AgentM Watch** and click **Enable**.

It asks for no permissions. From then on it starts with the app and stops with it.

If it isn't on the page, wait ten seconds: the app looks for new ones that often. If it still isn't there, run `agentm-update`, which puts it back.

### 2. Check that it works

After the next check, this says what was started and what is waiting:

```bash
agentmwatch status
```

If a job is waiting because "AgentM Watch is off in Antigravity", it isn't on yet. If no job is meant for Antigravity, this says nothing either way: AgentM Watch's own row on the Automations page shows that it's on.

### 3. Switch it off

On the **Automations** page, switch **AgentM Watch** off. Jobs for Antigravity then wait, and you get one notification. Nothing about Claude changes.

Which app a job opens in is set by the plugin that the list came with. To stop jobs for Antigravity from waiting, switch that plugin off in Claude Code, or install a version that says Claude.

## What it does

- It looks for a job in the watcher's folder every few seconds. For each one it starts a new session, or wakes one that it started before for the same pull request, and writes down how it went. It never wakes a session you started in Antigravity yourself.
- It never asks GitHub anything, and calls no model itself. The sessions it starts use your Antigravity plan.
- A new session works in a separate copy of the files, so your own copy of the repository stays as it is. If Claude Code doesn't trust your folder, the watcher clones the repository once and works from that.
- Sessions that may only read always open in Claude, because Antigravity can't hold a session to reading. So do jobs in a repository that isn't yours.

A session it starts can do what your Antigravity settings allow without asking. Antigravity's guide says it refuses the rest when nobody is there to approve it. If a session stops for that reason, allow the command in Antigravity's settings.

## Troubleshooting

| You see | Do this |
|---|---|
| The notification "Open Antigravity to start this" | Open the app. The job goes out at the next check |
| The notification "Switch on AgentM Watch in Antigravity" | Follow step 1 |
| A job that waits although AgentM Watch is on | Run `agentmwatch status` for the reason, and open AgentM Watch on the Automations page for its log |

After you uninstall AgentM, the app keeps your choice to have AgentM Watch on. It does nothing, unless you install AgentM again: then AgentM Watch is on from the start.

## See also

- [Run the background jobs](Run-The-Background-Jobs): the schedule that starts the watcher.
- [Compatibility](Compatibility): what each app and operating system gets.
