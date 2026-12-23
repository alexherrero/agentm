---
title: Memory↔Storage Seam (agentm)
status: launched
seeded: 2026-06-13
approved: 2026-06-21
kind: design
scope: arc
area: agentm/storage
parent: agentm-hld.md
governs:
  - scripts/storage_seam.py
  - scripts/backend_selection.py
  - scripts/harness_memory.py
  - scripts/repo_registry.py
  - scripts/storage_device_local.py
  - scripts/vault_lock.py
  - scripts/vault_backend_stub.py
  - scripts/storage_conformance.py
---

> This is the **living storage-seam design** for agentm. It absorbs six predecessor ADRs retired by the AG Phase 2 fold: **ADR 0009** (on-host state-mode config), **ADR 0012** (vault-write protocol), **ADR 0013** (seam and fail-loud selection), **ADR 0018** (V5-3 storage cutover, DC-1 reversed by ADR 0020), **ADR 0019** (V5-6 routing-plane de-vaulting), and **ADR 0020** (backend-aware harness state, the current truth for state routing). Decision history — rationale, why-not-the-alternative, re-audit triggers — is preserved in the **Amendment log** at the bottom. (AG Phase 2, 2026-06-21; see [Design governance](Design-Governance).)

# Memory↔Storage Seam

The storage seam is agentm's boundary between the memory engine and its backing store. It gives the engine a small, stable set of verbs (`resolve` / `read` / `write` / `list` / `exists` / `info` / `mkdir`) operating on opaque `Locator` handles so the backing store is swappable — the engine never holds a `pathlib.Path` into the store. Selection picks the configured backend on startup; fail-loud refusal prevents silent fall-back to device-local if the configured backend is unavailable.

## Current state (V5.10 / 2026-06-21)

| Layer | What shipped | Module |
|---|---|---|
| Seam interface | Verbs + `Locator` / `Capabilities` / `Info` + `BackendRegistry` | `storage_seam.py` |
| Device-local backend | `~/.agentm/memory/` markdown root; bytes-mode atomic writes | `storage_device_local.py` |
| Vault backend (plugin) | crickets `obsidian-vault` plugin — loaded on demand; kernel built-in **deleted** (V5-3, 2026-06-21) | `crickets/src/obsidian-vault/scripts/storage_vault.py` |
| Vault write protocol | `vault_mutex` + content-hash CAS + atomic `fsync→rename`; vendored to `/memory` skill | `vault_lock.py` |
| Backend selection | 3-step chain: `storage.backend` config → `$MEMORY_VAULT_PATH` env → device-local; fail-loud on misconfiguration; capability-request matching (`required=`) | `backend_selection.py` |
| Routing plane | `resolve_project` returns `{slug, project_locator, backend, …}` in `Locator`s; `repo_registry` keeps its registry in engine state, reading a backend's legacy copy only while it is the sole one; `state_mode: vault` → `backend` read-alias | `harness_memory.py`, `repo_registry.py` |
| Harness state I/O | Backend-aware: synced backend (`capabilities.sync=True`) → vault `_harness/`; else device-local `<project>/.harness/`. `.project-mode=local` opt-out wins over a synced backend | `harness_memory.py` |
| Gate enforcement | No-`Path`-leak (AST, return-type scan); no routing-import of capability plugins (LC-8); routing conformance suite | `check-storage-seam-no-path-leak.py`, `check-one-way-imports.py` (`lc8-storage-vault` rule), `storage_conformance.py` |

## Design

### 1. The seam interface — verbs + opaque `Locator`, never `Path`

`scripts/storage_seam.py` defines the seven seam verbs. They operate on, and return, the seam's own `Locator` type — an opaque, backend-relative key with only namespace operations (`child`, `name`, `parts`) — **never a `pathlib.Path`**. All I/O goes back through the verbs; the engine holds no filesystem assumption.

The no-`Path`-leak rule is gate-enforced: `check-storage-seam-no-path-leak.py` parses every `scripts/storage_*.py` file and flags any seam verb whose return annotation is a path type (however nested). A `Path` in a backend's body is fine; handing one back across the seam is the violation, and the return annotation is precisely where that surfaces.

**Why opaque `Locator`, not `Path`:** if a verb returned a `Path`, the leak would be silent and total — downstream code would treat it as a real handle and swapping backends would quietly stop working. The vocabulary mirrors [fsspec](https://filesystem-spec.readthedocs.io/)'s method names and named-protocol registry, but imports nothing external. Bare markdown is the floor.

### 2. Backend registry and selection: fail-loud, never demotes

Selection (`scripts/backend_selection.py`) maps the on-device install config to a concrete, registered backend via a three-step chain:

1. Explicit `storage.backend` value in `.agentm-config.json` → that protocol name.
2. `$MEMORY_VAULT_PATH` env var set (non-empty) → `vault` (per-session escape hatch).
3. Else → `device-local` (fresh-install default).

When the configured backend **cannot be produced**, `select_backend` raises `StorageSelectionError` and **never** falls back silently to `device-local`. Three refusal cases:

- The named backend's plugin is unregistered (`registry.get → None`, vault excluded since it loads on-demand) → `_install_plugin_message` naming the missing backend and the installed alternatives.
- `vault` selected but the obsidian-vault plugin is undiscoverable → `_install_obsidian_vault_message`.
- `vault` selected but no `vault_path` configured to seed it → loud error.
- Install config corrupt or `storage.backend` present-but-not-a-string → loud error.

**Why never demote:** a silent fall-back to `device-local` is the single failure that mis-writes or orphans the vault. A loud refusal forces the operator to fix the install or change the config — always the correct outcome.

**Capability-request matching (V5-7):** `select_backend(required=Capabilities(...))` raises `CapabilityMismatchError` (a `StorageSelectionError` subclass) if the resolved backend doesn't satisfy every `True` flag. `required=None` (default) is backward-compatible. `--requires` in `_doctor_main` is the pre-flight surface, sharing the code path with the runtime guard.

**`storage_preview` mirrors `select_backend`:** the `doctor` storage check calls `storage_preview()` — never-raising, never-mutating — which reuses the resolver's code path and error messages, so the preview an operator sees is byte-identical to the runtime refusal.

**Import cycle guard (§2b DC-4):** `backend_selection.py` imports `harness_memory` at module top-level (it needs `harness_memory.vault_path()` to seed the vault backend). To avoid the cycle that would create, `harness_memory.py` never imports `backend_selection` at its own top-level — `resolve_project()` imports it lazily, inside the function body, at call time. This is the one guarded lazy import this design permits; no other cross-seam top-level cycles are allowed.

**Vault plugin discovery (post-V5-3):** the kernel `storage_vault.py` was deleted in V5-3 (the kernel built-in) and replaced by the crickets `obsidian-vault` plugin. `_load_vault_plugin_backend` discovers the plugin via `$OBSIDIAN_VAULT_SCRIPTS` override → sibling checkout → plugin-cache path, execs `scripts/storage_vault.py` in the plugin dir, and returns the `VaultBackend` class. The registry slot is always empty at entry (no built-in pre-registers it); the `finally` block pops whatever the plugin registered, leaving the slot empty on exit.

### 3. Backend-aware harness state

**The V5-3 cutover, in one line (this is the canonical statement other pages point to):** in V5-3 (v5.5.0) the kernel's memory read path went device-local only — `phase_recall` now returns `""` and `resolve_documenter_context` now returns `None` — and the built-in vault backend was deleted from `harness_memory.py`, so the vault is no longer in the kernel's call path. It survives as the `obsidian-vault` plugin, selected by name when configured. State I/O is the one thing that stayed backend-aware, described next; ADR 0020 reversed the original device-local-only decision for it (see §2b and the amendment log).

`harness_state_dir`, `read_state_file`, and `write_state_file` are **backend-aware**. A single private helper, `_state_backend_target(resolution)`, encodes the routing rule:

- **Synced backend active** (`resolution["backend"].capabilities.sync is True` + `project_locator` present) → state targets `<vault>/projects/<slug>/_harness/<file>` via the backend verbs.
- **Otherwise** (no backend, `sync=False`, missing root, or `.project-mode=local` opt-out) → state stays at `<project_root>/.harness/<file>`.

The `.project-mode=local` opt-out is checked first and wins over a synced backend — a per-repo or per-device opt-out is an explicit operator choice to keep that checkout's state off the shared vault.

**Graceful degradation:** on a machine with no vault, `select_backend` resolves `device-local` (`sync=False`) or `resolve_project` returns `backend=None` — either way `_state_backend_target` returns `None` and state falls to `<project_root>/.harness/`. This degradation is structural (a property of the discriminator), not a special code path.

**Writes through the seam:** `write_state_file` on a synced backend calls `backend.write(locator, content)`, composing the full V5-0 vault-write protocol: `vault_mutex` + content-hash CAS + atomic `fsync→rename`. The device-local branch keeps the lighter `atomic_write`-only path.

**Why route via `capabilities.sync`, not `isinstance(backend, VaultBackend)`:** `harness_memory.py` must not import the obsidian-vault plugin (the process-seam import-direction gate forbids it). The `capabilities.sync` flag is the contract; a backend that can't answer its capabilities degrades to device-local.

**The session hooks have a reader of their own.** Four hooks (`agentmd hook harness-context`, `project-brief`, `compaction-marker` and `compaction-reanchor`) ask where a repository's plans are and which one the session is bound to. They answer it in Go, in `daemon/internal/planstate/`, and not through the bridge, so they run on a machine with no Python. The rules are the bridge's: the same storage settings, the same project layouts, the same meaning of a finished task. `scripts/test_plan_state_differential.py` builds each case once and holds both readers to one answer, and does the same for the opening brief, which Python still prints for crickets' `/open`. A repository's own `progress.md` is read as the sibling of its `PLAN.md`.

### 4. Vault write protocol (V5-0 concurrency floor)

`scripts/vault_lock.py` is the one canonical write library: `vault_mutex` (advisory lock-dir outside the vault at `~/.cache/agentm/locks/<sha256(realpath(vault))>/lock`; heartbeat-liveness; bounded-block-with-backoff) + `content_hash` (sha256 CAS currency) + `atomic_write` (bytes-mode `fsync→rename`). It is vendored byte-identically to `harness/skills/memory/scripts/vault_lock.py`, enforced by `check-vault-lock-parity.sh`.

Key decisions:
- **Lock lives outside the vault** (never synced by Drive — a lock inside a synced tree is itself synced, which defeats mutual exclusion).
- **CAS keys on content hash, not mtime** (Drive re-downloads rewrite mtimes, producing false CAS matches; sha256 of bytes is the only reliable currency).
- **One global lock per vault, not per-file** (ownership-partitioning keeps real contention near zero; per-file locking adds machinery for contention that partitioning already prevents).
- **Plain `fsync`, not `F_FULLFSYNC`** (the cloud copy is the durability backstop; plain `fsync` before rename keeps each uploaded snapshot internally consistent at the right cost).
- **Cross-device mutual exclusion is out of scope** (impossible on Drive; out-of-band writers — another device, Obsidian itself — are the Phase-1 broker's problem).

### 5. State-mode configuration

The state mode (vault-backed vs. device-local) is an on-host configuration:

- **Device-level:** `state_mode` key in `.agentm-config.json` (set by `install.sh --local-state`, `agentmd config --set state_mode=local` or `agentm_config.py --state-mode`).
- **Per-repo override:** `<project>/.harness/.project-mode` marker — higher precedence than the device default.
- **Neither:** vault-first, guarded by a `ValueError` so a missing/unreachable vault fails loudly.

**`state_mode: vault` → `backend` read-alias (§2b):** the canonical non-local value is `"backend"`. Any `"vault"` value in config or per-repo marker is returned as `"backend"` at read time **without rewriting the file**. `"vault"` is retained as a deprecated CLI alias and normalized to `"backend"` at write time. No operator action required.

**Why on-host, not in-vault:** you cannot read a marker out of a store you do not have. Configuration must be reachable on a vault-less machine. `.agentm-config.json` is already read vault-free.

**Why explicit, not inferred from `vault_path == null`:** a null `vault_path` is ambiguous between never-configured and transiently-unreachable (Drive not yet mounted). Inferring local from absence causes a transiently-unreachable vault to silently split state across two stores — the V4 #35 split-brain class.

### 6. Routing plane (V5-6)

`resolve_project` returns `{slug, project_locator, backend, project_root, layout}`:
- `project_locator` is a `Locator`, not a `Path`.
- `backend` is the resolved `StorageBackend` (vault plugin or device-local).
- `_vault_projects_dir(backend: StorageBackend) -> Locator` calls `backend.resolve("projects")` — the desk-generation rung, kept as a documented fallback.
- **Vault-level spaces resolve through a second backend instance** (filing-v2 part 2b, 2026-09-03). The project space now lives at the vault root — `Projects/`, a *sibling* of the memory root the backend is rooted in — and a `Locator` cannot reach it: Locators are root-confined by construction, with no `..`. `_root_projects_candidates(backend)` therefore yields `(backend, parts)` pairs: the primary backend's own flat `Projects` first, then a **second instance of the same backend class rooted one level up** (`type(backend)(root.parent, …)`), built from the backend's own root — never from global config — and only when that backend reports `capabilities.sync`, the root is nested inside an Obsidian vault (`.obsidian/` at the parent, none at the root itself: the witness that makes "sibling" mean *vault-root* sibling, because a flat vault's parent is the operator's home, where a `Projects/` directory is common and is not the vault's), and the sibling directory already exists ("discovered, never conjured"). `resolve_project` probes those candidates before the desk and legacy rungs and reports `layout: "root"` on a hit; `_project_group_segment` names the matching group prefix for writers. `_DEFAULT_SPACES["projects"]` is `../Projects` — a memory-root-relative *spelling* consumed by path builders and the consistency gate, never a Locator; the daemon spells the same place `Projects` from the vault root, and a test pins both.

`repo_registry` keeps the registry in the engine state directory, as `repos.json` behind a `DeviceLocalBackend` rooted there, whichever backend is active. Its functions still take `backend: StorageBackend`, and they consult it for one thing: a legacy `_meta/repos.json`. While the backend holds the only copy, `registry_store()` reads and writes that copy in place, so a vault from before the memory-root trims keeps a single registry until its migration moves the file. Once an engine copy exists, the engine copy wins. V5-6 had the registry ride the active backend; the 2026-09-13 amendment below records the move.

**LC-8 gate (import direction):** the `lc8-storage-vault` rule of `check-one-way-imports.py` scans `harness_memory.py` and `repo_registry.py` for `import storage_vault` / `from storage_vault import` — the routing layer must never import capability plugins. `check-all.sh` runs the checker as `check-one-way-imports`.

**Routing conformance suite:** `storage_conformance.py`'s `check_routing_repo_registry(make_backend)` proves the legacy case on any conforming backend. It seeds `_meta/repos.json` through the backend's own verbs, inside an empty engine state directory of its own, and fails unless register, list and unregister read and write that copy and leave the engine state without a registry. `RoutingConformanceReport` runs it against `DeviceLocalBackend` and `vault_backend_stub.VaultBackend`, the crickets `obsidian-vault` plugin runs it through the `ConformanceSuite` mixin, and the fixtures in `test_storage_conformance_negative.py` prove it fails when the registry never reaches the backend.

### 7. Writing user space (T1) — a separate seam call

The seam's normal write verb targets the active backend's store — `Agent/`, which holds the agent-controlled tiers (T2 curated, T3 agentm-sole; the [memory-system tier model](agentm-memory-system)). The operator's personal space (T1) sits *above* the `Agent/` folder, outside that store, so the normal verbs cannot reach it — its path lies above the store root the seam operates in.

Writing T1 takes a **separate, explicit seam call**, distinct from `write`, that targets a path above the store root and runs only when an operator request authorizes it. The separation is the guard: reaching T1 means calling a different verb deliberately, with no tier flag to set wrong — so the seam itself draws the line between agent-controlled space (`write`) and user-controlled space (the personal-write call, opened only on request).

[PENDING-IMPL — the personal-write call ships with the T1/T2/T3 tier work; the documenter flips this to as-built when the seam method lands. It composes the same V5-0 write protocol (`vault_mutex` + CAS + atomic `fsync→rename`) as the normal path; only the target root and the explicit-authorization gate differ.]

### 8. Gate summary

| Gate | What it checks |
|---|---|
| `check-storage-seam-no-path-leak` | Return types of seam verbs in `storage_*.py` — no `Path` escapes |
| `check-one-way-imports`, `lc8-storage-vault` rule (LC-8) | `harness_memory.py`, `repo_registry.py` never import `storage_vault` |
| `check-vault-lock-parity` | `vault_lock.py` byte-identical to vendored skill copy |
| `storage_conformance` | Universal verb battery on any backend, plus the registry's legacy copy riding the backend that holds it |

## §2b In-body resolutions

| Tag | Resolution |
|---|---|
| **DC-1 → 0020** | The current truth for `harness_state_dir` / `read_state_file` / `write_state_file` is **ADR 0020**: backend-aware, not device-local-only. ADR 0018 DC-1 (device-local only) was reversed by ADR 0020. See §3 above. |
| **DC-4 import** | "No top-level cycle; one guarded lazy import at `resolve_project`." `backend_selection.py` imports `harness_memory` at module top-level; `harness_memory.py`'s `resolve_project()` imports `backend_selection` lazily, inside the call body, to break the cycle that would otherwise create. All other cross-seam top-level imports are forbidden. See §2 above. |
| **`state_mode`** | The canonical non-local value is `"backend"`. `"vault"` is a deprecated read-alias (normalized at read time, no file rewrite needed). See §5 above. |
| **`storage_vault` DELETE** | The kernel `storage_vault.py` was deleted in V5-3 (this commit, 2026-06-21). The vault backend now lives exclusively in the crickets `obsidian-vault` plugin. Tests use `vault_backend_stub.VaultBackend`. See §2 ("Vault plugin discovery") above. |

**Cross-design pointer:** ADR 0018's "re-audit if `personal-private/` → `personal/` rename ships" trigger fired in V5-3. See [Foundations HLD](agentm-foundations-hld) (vault taxonomy).

## Amendment log

This log preserves the decision history from the six retired ADRs. Each entry records the original decision, why-not-the-alternative, re-audit triggers, and any later amendments. Entries appear **newest-first** (most recent at the top), matching the other designs; **0020** (backend-aware harness state) remains the current substantive truth for state routing.

---

### 2026-12-23 — The settings file is changed from Go too

**Decision:** `agentmd config` reads and changes `.agentm-config.json` (task 214): `--get`, `--set`, `--vault-path` and `--unset`. A machine with no Python can now name its vault, choose a backend and set `state_mode`. The code is `daemon/internal/settings/`. `agentm_config.py` stays for its importers, the maintainer scripts and the settings of jobs that need Python.

**Why a second writer:** the two write the same bytes, so either can follow the other. `scripts/test_config_parity.py` runs both over the same starting files and compares the file, its mode, what is printed and the exit code.

**What differs on purpose:** Go does not change a file that is there and is not a JSON object. Python starts it again from nothing, and one misplaced comma loses every setting. Go also refuses an empty `--vault-path`, a link to a file that is not there, and a setting it does not know.

**Re-audit trigger:** `agentm_config.py` has no caller left, and can go.

---

### 2026-12-23 — The vault is not offered setup

**Decision:** A session that starts in the vault, or in a repository kept inside it, is no longer told "New project — I haven't configured this repo". Both readers ask it: `planstate` in Go and `project_config.py should-nudge`. The vault keeps itself in git, so it looked like a repository nobody had set up, and the harness re-audit (task 237) counted the offer made there 19 times.

**Why the vault's path and not a marker file:** `.agentm-no-register` already silences one folder, but each vault would need its own, put there by hand.

**Re-audit trigger:** a project's code is kept inside the vault and should be set up.

---

### 2026-12-22 — The opening brief reads the same way, and Python keeps its copy

**Decision:** `agentmd hook project-brief` prints where a project and its task stand (task 214), over the same reader in `daemon/internal/planstate/`. `scripts/project_brief.py` stays, without the part only the hook used, because crickets' `/open` runs it for the project it opens.

**Why not one copy:** crickets is outside task 214, and its bridge finds the script by name. `scripts/test_plan_state_differential.py` holds the two to the same bytes over every case it builds.

**Re-audit trigger:** crickets' `/open` asks `agentmd` for the brief, which leaves the Python copy with no caller.

---

### 2026-12-22 — The session hooks read plan state in Go, beside the bridge

**Decision:** The three hooks that keep a session on its plan moved into `agentmd` (task 214), and with them a reader of plan state in `daemon/internal/planstate/`. It answers what `list-plans`, `resolve-active-plan`, `append-progress` and `project_config.py should-nudge` answer for a repository. The bridge keeps those verbs for the commands that plan and do the work.

**Why a second reader and not a call to the bridge:** the hooks must run on a machine with no Python. Two readers can drift, so `scripts/test_plan_state_differential.py` runs both over the same built cases and compares which plans are open, which one is bound, whether setup is offered, and which log is written.

**What differs on purpose:** Go finds the vault from the config alone, so it needs no storage plugin installed. It runs git only in a repository. The compaction marker reads its log inside the vault's lock and keeps the log's line endings.

**Re-audit triggers:** a third storage backend is named in the config, since Go knows `vault` and `device-local` and says nothing for any other; the bridge's rules for layouts, bindings or finished tasks change, which the comparison catches only for the cases it builds.

---

### 2026-09-13 — The LC-8 gate is named by its rule in `check-one-way-imports.py`

**Decision:** CONS-1 merged `check-process-seam-import-direction.sh` into `scripts/check-one-way-imports.py`. The LC-8 scan is now its `lc8-storage-vault` rule, and `check-all.sh` runs the checker as `check-one-way-imports`. The current-state table, §6 and §8 still named the retired script. They now name the rule, which scans the same two files for the same imports.

**Why the rule and not only the checker:** the checker holds five one-way rules, and the rule name says which one guards LC-8. `--rule lc8-storage-vault` runs it alone.

**Re-audit trigger:** `check-one-way-imports.py` renames, splits or drops the `lc8-storage-vault` rule.

---

### 2026-09-13 — The registry lives in engine state, and the routing check proves the legacy copy

**Decision:** The memory-root trims (agentm-vault plan 05, deployed 2026-09-12) moved the repo registry from the active backend's `_meta/repos.json` to `repos.json` in the engine state directory. That supersedes LC-4, which had settled V5-6's one open fork as "the registry rides the active backend". The move shipped without an amendment here, and this entry records it. A backend still matters in one case. While it holds the only copy of the registry, `registry_store()` reads and writes that copy in place. `check_routing_repo_registry` now proves exactly that case: it seeds the legacy copy on a fresh backend, inside an engine state directory of its own, and fails unless register, list and unregister read and write the backend's copy and leave the engine state without a registry. See §6.

**Why the registry left the backend:** it is a machine's index of its own clones. Its `root_path` values only make sense on the machine that wrote them, which is the device-coherence concern LC-4 deferred. Plan 05 took the alternative LC-4 declined, a registry per device, once the vault became the place for knowledge and the engine state directory the place for machine state.

**Why not retire the check:** after the move it passed for any backend at all, because a fresh backend is never asked about the registry, and outside the battery it rewrote the caller's own registry. Retiring it would have fixed both. The legacy case is still live code on any machine whose vault has not been migrated, though, and there the registry is only as sound as the backend that holds it. Narrowed to that case, the check now proves it on every conforming backend, including the real `obsidian-vault` plugin, whose suite inherits the check through the `ConformanceSuite` mixin.

**Why the check owns its engine state:** an engine copy wins over the backend's, so on a machine that already has a registry the legacy case is unreachable. An empty directory of the check's own makes the case reachable and leaves the caller's registry byte-identical, whichever suite imports the check.

**Re-audit triggers:** (1) `registry_store()` stops consulting the backend, once no vault still carries a legacy registry. The check then fails by design, so retire it in that change, together with `ROUTING_CHECKS` and `run_conformance(include_routing=…)`. (2) Cross-machine work designs a shared registry, which reopens LC-4's question of where the registry lives.

---

### 2026-09-03 — Vault-level spaces resolve through a second backend instance (filing-v2 part 2b)

**Decision:** A space that sits above the backend's root — today the vault-root `Projects/` sibling of the memory root, where every project's working tree and `_harness/` state now lives — is reached through a second instance of the same backend class, rooted one level up and derived from the backend's own root (`_root_projects_candidates` in `harness_memory.py`). The candidate is offered only when the backend reports `capabilities.sync`, the root is nested inside an Obsidian vault — `.obsidian/` at the parent and none at the root itself, the witness the pre-tag review added after showing that a flat vault's parent is the operator's home, where a `Projects/` directory is common — and the sibling directory already exists; nothing creates it. The same predicate (`_root_projects_dir`, vendored per skill script and pinned byte-identical by test) governs every Path-based walker and writer, and it also names the flat generation `<memory-root>/Projects` — matched by the directory's exact name, since on a case-insensitive disk `Projects/` answers for the V4-era `projects/` rung and every legacy project would read as root-space. `resolve_project` probes the root candidates first and reports `layout: "root"`; the desk and legacy rungs stay behind them as documented fallbacks. See §6.

**Why not a `..` Locator:** Locators are root-confined by construction (namespace operations only, no parent traversal), and that confinement is what keeps "swap the backend, the engine doesn't notice" true. A relative escape would also be joined onto the memory root by every downstream consumer that treats a key as vault-relative — on a case-insensitive disk that mis-roots writes onto the operator's own folders silently, the failure class the vault-path convention (see [CI-Gates](../reference/CI-Gates)) exists to prevent. A second instance keeps every key relative to *its* root.

**Why not the sibling root from global config:** the backend's own root is the one truth that survives a relocated vault, a test vault, or a foreign host; a configured absolute path re-introduces the hardcoded-path class `check-no-hardcoded-vault-path` forbids, and would let the Python and Go sides disagree about where the space is.

**Re-audit triggers:** (1) a backend with no filesystem parent (a remote store) — the candidate list must then come from the backend's own space table, not `root.parent`; (2) the daemon's `spaces.projects` (`Projects`, vault-root-relative) and the Python `_DEFAULT_SPACES["projects"]` (`../Projects`, memory-root-relative) naming different places — `test_memory_root.py` and the Go config tests pin each side, and the memory-root consistency gate allows exactly this one sibling; (3) filing-v2 part 3 retiring the last desk-era path — drop the `desk/projects` rung then, and fold `_vault_projects_dir` into the candidate list; (4) a vault presented without `.obsidian/` (a non-Obsidian front end) — the witness would then have to come from the config's `memory_root` key instead of the marker.

---

### 2026-07-03 — import-cycle direction corrected + governs-overlap fix (R0.10 / agentmDesigns#0, agTrack#0)

Two corrections, landed in the same commit:

**Import direction (agentmDesigns#0).** §2 and §2b stated `backend_selection.py` "lazy-imports `harness_memory` only at call time... never at module top-level" — backwards. The live code (`backend_selection.py:63`) top-level-imports `harness_memory` unconditionally (it needs `harness_memory.vault_path()` to seed the vault backend); the guarded lazy import runs the other direction — `harness_memory.py`'s `resolve_project()` imports `backend_selection` inside its own function body, at call time, specifically to avoid the cycle a top-level import there would create. Corrected both mentions (§2's "Import cycle guard" note and §2b's DC-4 row) to name the actual direction. *Re-audit trigger:* if either module's import structure changes, re-verify this note against the live `import` lines rather than trusting it as documentation.

**Governs-overlap (agTrack#0).** [agentm-memory-system](agentm-memory-system.md) had also stamped `governs: scripts/harness_memory.py`, so `governs_resolver.py` resolved the file as `{"governed": false, "reason": "overlap"}`. This design keeps `scripts/harness_memory.py` (it already governs the file's storage-seam siblings — `backend_selection.py`, `storage_seam.py`, etc. — as one cohesive cohort); agentm-memory-system dropped the duplicate stamp, keeping only its broader `harness/skills/memory/scripts/` directory pattern (see that design's own amendment log entry, same date). *Re-audit trigger:* if `harness_memory.py` is ever split into a storage-facing half and an engine-facing half, re-evaluate whether the engine half should move to agentm-memory-system's governs list.

---

### 2026-06-28 — lock-down sweep (operator review)

**Locked** as a v5–v8 guidepost (final AG design sweep). No change to the seam contract; this log was reordered **newest-first** to match the other designs (it had been earliest-first as a preserved-evolution record). The six absorbed-ADR entries cite each other by number, so the reversed order doesn't break the cross-references — **0020** (backend-aware harness state) remains the current substantive truth for state routing.

---

### 2026-06-26 — The T1 user-space write: a separate, explicit seam call

**Decision:** Writing T1 (the operator's personal space, above the `Agent/` store root) is a **separate seam call**, distinct from the normal `write` verb, run only on an authorized operator request. The normal verbs target the agent-controlled store (`Agent/` = T2/T3); T1 is unreachable through them, since its path lies above the store root. Grounds the tier model in [memory-system](agentm-memory-system).

**Why not a tier flag on `write`:** a flag is fat-fingerable — one wrong argument spills agent output into the operator's notes. A distinct verb makes reaching user space a deliberate act, so the seam itself carries the agent-controlled / user-controlled line; the call is the gate.

**Why it still composes the V5-0 protocol:** a T1 write is still a vault write — it takes the same `vault_mutex` + CAS + atomic `fsync→rename` floor; only the target root (above `Agent/`) and the authorization gate differ.

**Re-audit triggers:** the vault becomes git-backed (a non-revertable T1 write stops being a concern — revisit whether the gate can relax); a host exposes a finer permission surface for user space; multi-vault support lands (a per-project shared vault may need its own tier mapping).

---

### 2026-06-19 — ADR 0020: Backend-aware harness state (current truth for DC-1)

**Decision:** Reverse ADR 0018 DC-1. The three kernel state functions (`harness_state_dir`, `read_state_file`, `write_state_file`) are backend-aware: synced-backend active → vault `_harness/`; otherwise → device-local `<project>/.harness/`. Single discriminator: `resolution["backend"].capabilities.sync`. `.project-mode=local` opt-out wins over a synced backend.

**Why reverse DC-1:** ADR 0018 DC-1 conflated *recall* (read-only context bundles — correctly device-local / MCP-owned, per DC-2/DC-3) with *execution state* (`PLAN.md` / `progress.md` / `ROADMAP.md`, which the synced vault exists to hold across devices). The concrete failure: a `storage.backend=vault` project's plan was invisible at session start because the SessionStart hook read the empty device-local `.harness/` instead of the vault's `_harness/`.

**Why `capabilities.sync`, not `isinstance(backend, VaultBackend)`:** `harness_memory.py` must not import the obsidian-vault plugin (process-seam import-direction gate). The `capabilities.sync` flag is the contract; the implementation detail of which plugin provides it is invisible to the kernel.

**Why the discriminator is the live backend, not the `vault_path` key:** ADR 0019 removed `vault_path` from the resolution shape; V5-7 removed implicit vault selection from a config-supplied `vault_path`. Honoring a bare path would resurrect the implicit inference ADR 0018 DC-4/DC-5 guard against. The backend object is the single source of truth for "is a synced store active."

**Why writes go through `backend.write()`, not raw path I/O:** writing the vault directly would bypass `vault_mutex` + CAS + `atomic_write`, reintroducing the torn-write and lost-update hazards ADR 0012 exists to prevent.

**Re-audit triggers:** a future backend is `sync=True` but not an appropriate state home (add a more specific capability than `sync`); any change lets a backend-selection error propagate out of `resolve_project` (crash session boot instead of degrading); vault layout moves `_harness/` out from under `projects/<slug>/`; the hook gains a second plan-discovery path that doesn't route through the bridge.

---

### 2026-06-18 — ADR 0019: V5-6 routing-plane de-vaulting

**Decisions:** (task 1) `resolve_project` / `_vault_projects_dir` speak `Locator`s: signature change from `(vault: Path) -> Path` to `(backend: StorageBackend) -> Locator`; `resolve_project` returns `{slug, project_locator, backend, project_root, layout}`. (task 2) `repo_registry` rides the active backend: `registry_locator(backend) -> Locator`, all five public functions take `backend: StorageBackend`. (task 3) `state_mode: vault` → `"backend"` read-alias at both `_read_config_state_mode` and `_read_project_mode`; canonical value is `"backend"`; no file rewrite. (task 4) Gate extensions: no-`Path`-leak Pass 2 on routing functions; LC-8 block on routing-to-plugin imports; `storage_conformance.py` routing suite.

**Task 2 amendment — 2026-09-13 (the registry left the backend):** the memory-root trims moved the registry to the engine state directory, taking the device-local alternative LC-4 had declined, and a backend now holds it only as a legacy copy. See the 2026-09-13 entry above.

**Why not preserve `vault_path: Path` in the resolve_project return value:** V5-7 removed implicit vault selection from a bare `vault_path` config key (a configured path ≠ a chosen backend). Honoring a bare path would resurrect implicit inference and route state to a vault the selection chain deliberately did not pick — the exact split-brain ADR 0018 DC-4/DC-5 guard against.

**Why `state_mode: vault` → `"backend"` at read time, not file rewrite:** every operator's config written before V5-6 carries `state_mode: vault`; a file rewrite would require operator action for zero functional change. The alias makes the rename transparent.

**Re-audit triggers:** `VaultBackend.write()` is refactored to not hold `vault_mutex` internally (update `_mutate_registry`); `"local"` state-mode value ever needs a rename; V8 multi-agent / cross-machine support is designed (cross-machine registry coherence is device-specific by assumption today).

---

### 2026-06-18 — ADR 0018: V5-3 storage cutover

**Decisions:** (DC-1 — reversed by ADR 0020, see §3 and the §2b block) make state functions device-local only *(reversed)*. (DC-2) `phase_recall → ""` (context now V5-9 MCP). (DC-3) `resolve_documenter_context → None`. (DC-4) `vault_path()` raises `StorageBackendNotInstalledError` when `storage.backend=vault` + no vault accessible — a central fail-loud guard. (DC-5) `$MEMORY_VAULT_PATH` env override is a graceful-skip (per-session escape hatch, not a durable commitment). (DC-6) Routing/index layer retained (`resolve_project`, `_vault_projects_dir`, `repo_registry`, etc. — probes for vault identity, not state reads). (DC-7) `personal-private/` → `personal/` rename shipped in lockstep with V5-3.

**Why DC-4 in `vault_path()`, not only in `select_backend()`:** the guard fires on every call path that reaches vault resolution, not only through explicit selection. Also avoids circular import (`harness_memory.py` does not import `backend_selection.py`).

**Why DC-2 empty-string return, not removal:** `phase_recall` is part of the frozen process-seam surface; callers get a no-op result, not an import error. V5-9 MCP replaces the recall capability at the process boundary.

**DC-1 amendment — 2026-06-19 (ADR 0020 reverses DC-1):** making state functions device-local only conflated *recall* (read-only context bundles, correctly device-local / MCP-owned) with *execution state* (`PLAN.md` / `progress.md` / `ROADMAP.md`, which a synced vault exists to hold). See ADR 0020 / §3.

**Re-audit triggers:** V5-9 MCP server is removed (restore a minimal recall path in the kernel); any installer auto-writes `storage.backend=vault` without ensuring a vault path; a harness state dir move (update `harness_state_dir` and callers); a proposal to write state through the routing layer (route through the seam instead).

**Cross-design pointer:** ADR 0018 DC-7's `personal-private/` → `personal/` rename fires ADR 0010's first key-assumption re-audit trigger — see [Foundations HLD — Vault internal taxonomy](agentm-foundations-hld).

---

### 2026-06-13 — ADR 0013: Memory↔storage seam (V5-1)

**Decision:** Ship the seam interface (`Locator`-based verbs in `storage_seam.py`), the device-local backend, fail-loud selection (`StorageSelectionError` — never demote), and the `doctor` preview sharing the resolver's code path. The engine cutover (live read/write via the seam) was deferred to V5-3.

**Why opaque `Locator`, not `Path`:** a path-returning verb leaks a filesystem assumption silently and totally. The opaque handle means "swap the backend, the engine doesn't notice" holds by construction.

**Why the no-`Path`-leak rule is AST-gated, not grepped:** a filesystem backend legitimately writes `Path` all through its body. Only handing one back across the seam is the violation; the return annotation is precisely where that shows up.

**Why `registry.get → None` is absence, not corruption:** a registry miss is an absent backend (not a malformed key — that's `ProtocolError` / `TypeError` immediately). Folding a raise into `get` would scatter the fail-loud policy across every lookup; concentrating it in selection keeps "what a miss means" in one place.

**Why never demote:** a silent fall-back to `device-local` is the single failure that mis-writes or orphans the vault. A loud refusal forces the operator to fix the install — always the correct outcome for a misconfiguration.

**Amendment — 2026-06-18 (V5-7): capability-request matching extends DC-4** (same fail-loud principle). `select_backend(required=Capabilities(...))` raises `CapabilityMismatchError` on mismatch. Silent downgrade, partial satisfaction, and return-a-warning were all rejected for the same reason DC-4 carries: a wrong-but-running engine is worse than a stopped one. `--requires` in `_doctor_main` extends DC-5's preview/runtime shared path.

**Re-audit triggers:** a deployment needs a missing backend to degrade rather than block (add a config-gated soft mode); text is no longer the v1 currency (widen the verb contract deliberately); the V6 index needs change-detection finer than mtime survives.

---

### 2026-06-12 — ADR 0012: Vault write protocol (V5-0 concurrency floor)

**Decision:** Ship the write-safety floor for N≥2 concurrent vault writers: per-vault advisory mutex (lock-dir outside vault, mtime heartbeat, bounded-block-with-backoff), content-hash CAS (replacing mtime CAS), atomic `fsync→rename` writer, broadened conflict-janitor, and operator pin-offline / ownership-partitioning guidance. Not the singleton MCP broker, SQLite-WAL journal, or encryption-at-rest.

**Why not build the broker now:** R4 sequences those as Phase 1 / V5-9 / optional. The floor unblocks N≥2 writers and is the prerequisite the broker imports — shipping the floor first keeps each diff reviewable and the cutover an expand→contract.

**Why one global lock, not per-file:** writes are short and rare, so one lock suffices. Ownership-partitioning (agents write different slugs → different files) already keeps contention near zero; per-file locking adds machinery for contention that doesn't exist.

**Why content-hash over mtime:** Drive re-downloads rewrite mtimes, producing false "changed" and false "unchanged" CAS verdicts. sha256 of bytes is the only reliable currency.

**Why plain `fsync`, not `F_FULLFSYNC`:** the cloud copy is the durability backstop; plain `fsync` before rename ensures each uploaded snapshot is internally consistent at the right cost for short markdown writes. `fsync ≠ durable` on macOS is a documented limit, not a bug.

**Why vendored, not imported cross-tree (DC-9):** the `/memory` skill scripts are self-contained by construction (three install scopes; top-level `scripts/` is not installed into target prefixes). Byte-identity gate (`check-vault-lock-parity`) makes drift a hard CI failure.

**Re-audit triggers:** a write path ever approaches seconds (grows the stale window); top-level `scripts/` ever ships into target prefixes (collapse the vendored copy to an import); vault runs on a non-synced/local-only backend (re-evaluate `F_FULLFSYNC`); a second machine ever becomes a writer (broker becomes mandatory).

---

### 2026-06-03 — ADR 0009: On-host state-mode config (Hardening I)

**Decision:** State mode (vault vs. local) is configured on-host only — `state_mode` in `.agentm-config.json`, with an optional per-repo `<repo>/.harness/.project-mode` marker override. No configuration lives in the vault.

**Why not in-vault markers:** a marker inside the vault is structurally unreachable on a vault-less machine — the exact machine the vault-less feature targets. The retired design read `.project-mode` from `<vault>/_harness/` (deleted); the `harness_state_mode` registry field (write-only, never read by any resolution path) was deleted as dead weight.

**Why not overload the existing `mode` key:** `mode` means install mode (`source` vs. `release`) — a different axis. Conflating "how this harness was installed" with "where it writes state" would require every reader to know which bits mean what.

**Why explicit, not inferred from `vault_path == null`:** a null `vault_path` is ambiguous between never-set and transiently-unreachable (Drive not yet mounted). Silent inference causes the V4 #35 split-brain class; an explicit setting is the only one that distinguishes "I chose local" from "my vault is late to mount."

**Resolution order (DC-2):** (1) repo-local `<repo>/.harness/.project-mode` marker; (2) device `state_mode` in `.agentm-config.json`; (3) neither → vault-first, guarded `ValueError`.

**Re-audit triggers:** `.agentm-config.json` fragments across multiple files; `vault_path == null` ambiguity is resolved (inference becomes safe); multi-vault-per-device becomes a real use case; per-repo marker proves to be the common path.
