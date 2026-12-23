# Changelog

## [Unreleased]

Workspace erasure. No migration, no new setting.

### Added

- The `tasks` data owner registers through `register_gdpr_owner` for
  `account` and `workspace`, and answers `gdpr.erasure.requested` and
  `gdpr.owner.probe`. Account erasure does what it did before; its receipt now
  carries counts.
- `manage.py tasks_workspace_boards` — list or delete the boards of given
  workspaces; dry run unless `--apply`.

### Upgrade

- **Declare the workspace scope:** set `"tasks": ["account", "workspace"]` in
  `STAPEL_GDPR["DATA_OWNERS"]` and bump `DATA_OWNERS_VERSION`. Without it the
  erasure report may read complete before the boards are gone.
- **A workspace erasure now deletes boards.** Every board with the erased
  `workspace_id` is hard-deleted with its columns, cards, checklists and
  comments, archived ones included. It is on by default, and listing `tasks`
  in `DATA_OWNERS_OPT_OUT` or declaring it for `account` only does not stop it.
- **Remove your own registration** if the host calls `register_gdpr_owner` with
  the name `tasks`: it now fails at boot with "gdpr owner 'tasks' is already
  registered with different terms".
- A missing declaration does not by itself stop the boot. `gdpr.W012` reports
  it only where stapel-tasks and stapel-gdpr share a process.
- A card of another workspace sitting in a column of the erased one blocks the
  erasure (`ForeignCardsInWorkspace`, card and board ids only): no receipt, and
  nothing is deleted until the card is moved.
- Boards of workspaces erased before this release remain, and existing
  receipts are not recounted. See "Erasure" in MODULE.md for how to find and
  remove them.

## [0.5.1] — 2026-12-23

### Fixed

- Card list reads (`GET boards/{id}/cards`, `GET boards/{id}/tasks`,
  `tasks.list_board`) run a constant number of queries instead of one or two
  extra per card.
- Creating a card with assignees emits `issue.assigned` for each, after
  `issue.created`, as replacing the assignees already did. Subscribers that
  notify on `issue.assigned` will now notify on creation too.
- `services.create_task`, `move_task` and `upsert_task_by_origin` refuse a
  column of another board (`services.ColumnNotOnBoard`) before writing
  anything. REST and the comm Functions already did.

### Upgrade

- A host that already notifies assignees from its own create flow, or from
  `issue.created`, must drop that, or it will notify twice now that
  `issue.assigned` fires on creation.
- A service-layer call (`move_task` / `create_task` /
  `upsert_task_by_origin`) with a column from another board is now refused.
- The floor is `stapel-core>=0.100.0` (was 0.99.3): on older cores the
  committed `docs/errors.json` does not match what core declares.

### Known limits

- Erasing a workspace does not delete its boards; the host must do that
  itself, in one `transaction.atomic()` block:
  `Task.objects.filter(board__workspace_id=ws).delete()`, then
  `Board.objects.filter(workspace_id=ws).delete()`. Deleting a board or column
  that still holds cards raises Django's `ProtectedError`, whose text carries
  card titles, so do not log it verbatim. A card of another board sitting in
  one of these columns has to be moved out first; the Django admin can still
  put one there, as the services could before this release.

## [0.5.0] — 2026-12-23

Breaking minor. No migration.

### Renamed

Action names; payloads are unchanged. The `task.*` namespace belongs to
stapel-core's comm Tasks: with both declaring `task.completed`, a comm Task
could not reach DONE.

| Old | New |
|---|---|
| `task.created` | `issue.created` |
| `task.updated` | `issue.updated` |
| `task.moved` | `issue.moved` |
| `task.assigned` | `issue.assigned` |
| `task.completed` | `issue.completed` |
| `task.comment_added` | `issue.comment_added` |
| `task.checklist_item_changed` | `issue.checklist_item_changed` |
| `task.archived` | `issue.archived` |

Models, REST paths and fields, and the `tasks.*` comm Functions keep their names.

### Changed

- `PATCH` on a card: an explicit `null` clears `priority` and `due_at`; an
  absent field is left alone. `null` for `title`, `description` or `features`
  is still ignored.

### Added

- `STAPEL_TASKS["MEMBERSHIP_VALIDATOR"]` — `(user_ids, workspace_id) ->
  allowed ids`, asked for every id being assigned (card creation and assignee
  replacement, REST and services). The default allows existing users only;
  refusal is 400 `error.400.tasks_invalid_assignees`. The validator's answer
  is narrowed to users that exist in this service. System checks `E008`,
  `E009`.

### Upgrade

- Subscribers must switch to the `issue.*` names; a subscription left on
  `task.*` receives nothing from this module, and `task.completed` /
  `task.failed` there are core's comm-Task facts. Deliver or drain pending
  `task.*` outbox rows emitted by this module before upgrading.
- Rename the events wherever else their names are written down: webhook
  public-event allow-lists and stored webhook rules, broker topics, ACLs and
  streams.
- `TASK_DISPATCH = "bus"` with `ACTION_TRANSPORT = "inprocess"`: stapel-core
  publishes every action named `task.*` to the bus, so the card events reached
  out-of-process consumers by that prefix. `issue.*` follow `ACTION_TRANSPORT`
  and stay in-process: such a consumer stops receiving them even after it
  renames its subscription. Core has no per-name route for actions; set
  `STAPEL_COMM["ACTION_TRANSPORT"] = "bus"` in the emitting service and run
  `manage.py consume_actions` in the consumer. The setting covers every action
  of the service, so its own `@on_action` handlers (this module's
  `user.deleted` and `user.merged` among them) then need `consume_actions` too.
- A user must be projected into this service before being assigned. The
  default validator refuses ids without a local user row, and so does the
  module whatever a custom validator answers.
- No data migration.

## [0.4.1] — 2026-11-20

Patch. No migration. Requires stapel-core 0.99.3.

- **Contract profile 2:** `docs/schema.v2.json` beside the unchanged-profile
  `docs/schema.json`, for a native client generator; `make contract-check`
  runs in CI.
- `errors.json` regenerated under stapel-core 0.99.3 (`error.429.rate_limit`
  text and params, `param_types`, core's `error.400.too_many_ids`).
- Gates: `tests/test_contract_profile2.py` on stapel-tools 0.84.0's
  `contract_gates` (profile 2 of the same surface, bound codes from
  `errors.json`, every example valid, no dead `@action` declaration).

## 0.4.0 — 2026-08-30

### `user.merged` — a card started as a guest stays the person's card

`Task.creator` and `TaskComment.author` are `SET_NULL`, and `Task.assignees`
is a plain M2M whose rows cascade with the user. So when stapel-auth folds an
anonymous guest into an existing account on sign-in and deletes the guest row,
this module's answer was *anonymization* — which is right for a deletion and
exactly wrong for a merge. The person is still there; their card came back
authored by nobody and assigned to nobody, seconds after they signed in.

stapel-core 0.52.1 turns the omission into a system-check ERROR
(`stapel_core.lifecycle.E001`): an app that handles `user.deleted` and not
`user.merged` is not neutral about the second event, it has a silent wrong
answer for it — and the failure has no symptom at the seam. Nothing raises,
nothing retries; the first report is a person saying their card lost its
author.

All three user columns now move, in one transaction: `Task.creator`,
`Task.assignees` and `TaskComment.author`. `Board` carries no owner (tenancy
is the opaque `workspace_id` the host's scope seam resolves) and
`Column`/`ChecklistItem` hang off a board or a card, so they follow by id.

- **The assignment collision.** The M2M through table is unique on
  `(task, user)`, so a card BOTH accounts sat on cannot be reassigned blindly.
  The survivor's membership stays, the guest's is dropped, and the person ends
  up on the card exactly once — the set is a set.
- **No `task.assigned` fact.** That fact means "this card became somebody's
  job". Here the same person keeps the same cards under a different id, and
  announcing it would fire an assignment notification for every card they
  already had.
- **Ordering.** A guest with cards to carry and a survivor this deployment has
  not projected yet raises `actions.MergeTargetNotReady` instead of returning
  success, so the outbox redelivers and the transfer lands once the survivor's
  user projection arrives. A guest that owns nothing is the quiet no-op —
  which is also the at-least-once idempotency path.
- **Malformed payloads never raise.** `"not-a-uuid"` raises `ValidationError`
  (which is *not* a `ValueError`) from a UUID pk filter; an escaping exception
  is a poison pill the bus would redeliver forever, and no redelivery fixes a
  typo.

Schema: `schemas/consumes/user.merged.json`. Tests: `tests/test_user_merged.py`.
No migration, no API change.

## 0.3.2 — 2026-08-26

- Contract docs regenerated for the 0.3.1 release: `docs/capabilities.json` and README still said 0.3.0, so the
  publish job's drift gate rejected the tag. The triad drift test now skips off the pinned 3.12 interpreter
  (`_codegen` refuses to emit there, which was failing the 3.11/3.13 legs), and `make contract-check` is wired into
  `make check` and into the pre-commit hook whenever `pyproject.toml` is staged, so a bump without `make contract`
  cannot land.

## 0.3.1 — 2026-08-24

- `attributes`/`all` extras follow stapel-attributes to 0.4.x. The 0.3.x ceiling pinned a stapel-core the
  rest of this package cannot install with, so `pip install stapel-tasks[all]==0.3.0` could not resolve and the
  release never reached PyPI.

All notable changes to stapel-tasks are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pre-1.0 semver: **minor = breaking**, patch = compatible.

## [0.3.0] — 2026-08-24

### The module emits its own contract triad

`@stapel/tasks-react` could not be generated: this repo shipped no
`docs/schema.json`, `docs/flows.json` or `docs/errors.json`, and tasks is not
in the monolith's unified schema either — so the frontend pair would have had
to hand-write its types from `dto.py` and pin them by hope. `make contract`
now emits all three from a single-module `{tasks + core}` Django instance
mounted at the canonical `/tasks/api/v1/` prefix, the geo/moderation recipe.

- `_codegen.py` / `_codegen_settings.py` / `codegen_urls.py` + `make contract`
  / `make contract-check`; `tests/test_contract.py` gates the triad byte-for-byte,
  so a serializer that changed without its docs is a red test here rather than
  a surprise in generated TypeScript.
- Every APIView method now declares `request=` / `responses=`. It had none, and
  drf-spectacular's graceful fallback meant an emitted schema described 13
  endpoints with **no bodies at all** — a generated client of untyped blobs.
  Two response DTOs existed only as ad-hoc dicts and now have names:
  `TaskPageResponse` (the keyset envelope) and `ArchivedResponse`.
- `translations/errors.{ru,es}.json` — owning error keys means shipping their
  catalogues; without them a translated deployment renders English.
- `flows.py`: three flows (`tasks.board_setup`, `tasks.card_lifecycle`,
  `tasks.card_move`) with `@flow_step` on the endpoints they run through.

### `GET boards/{board_id}/cards` — the board shape, not a feed

The paginated `boards/{id}/tasks` answers in `-created_at` order while a card's
place on a board is its fractional `position` inside its column. Every kanban
client would have had to drain pages and re-sort — with no whole-board read to
drain *toward*. The new endpoint answers board-shaped: columns in `order`,
cards grouped by column key and sorted by `position`, un-paginated, capped by
`STAPEL_TASKS["BOARD_CARDS_MAX"]` (default 2000) with a `truncated` flag.

- `services.board_cards()` is the single implementation; `tasks.list_board`
  (comm) was rewritten to call it, so the two transports cannot answer the same
  board in different orders.
- Filters: `column`, `category`, `assignee_id`, `include_archived`.

### Duplicate column key: 409, not 500

`POST boards/{id}/columns` with a key the board already has hit the
`(board, key)` unique constraint and surfaced as a **500** — a server fault
reported for ordinary user input. `services.add_column` now raises
`ColumnExists` (inside a savepoint, so a caller in `atomic()` survives the
catch) and the view answers `409 error.409.tasks_column_exists`.

### `GET boards/presets` — the undiscoverable vocabularies

Preset keys were a registry a host merges into at runtime, with no way for a
client to ask what is in it; `priority` is an unconstrained int with no scale;
the column categories and checklist states lived only in the enum. All four are
now served: `presets[{key, columns[]}]`, `categories[]`, `checklist_states[]`
and the configurable `PRIORITY_SCALE`.

**Minor, not patch** (pre-1.0: minor = breaking): the API grew two endpoints
and a new error key. Nothing existing changed shape — the two archive endpoints
answer the same `{"status": "archived"}` they always did, now under a name.

## [0.2.0] — 2026-08-16

### Security — the tenancy seam has a third answer

`DefaultScopeProvider.can` returned `True` unconditionally, so all eleven views
asked a question with exactly one possible answer. It now answers with the
third principal state (`stapel_core.django.scope`): a registered account
holding no mandate anywhere is not a member of one global scope, it is a member
of nothing. Where nothing can answer the question — a genuinely standalone
deployment — the permissive behaviour stands, and `checks.py` says so out loud
instead of leaving it implied.

- `error.503.tasks_scope_unresolved` (`ERR_503_SCOPE_UNRESOLVED`): a lookup
  that failed is not a permission that was granted. `ScopeProvider.can`
  documents `MandateUnavailable` as the way to say "could not find out".
- Board creation with NULL tenancy is refused where a workspace is expected —
  a board belonging to no workspace is visible to everyone who can list.
- New system checks for the shipped single-scope default carrying a
  multi-tenant host.

**Breaking** (pre-1.0: minor = breaking): a custom provider that answered
`can` with a bare `False` on lookup failure now hides a fault as a denial;
raise `MandateUnavailable` instead. Deployments where guests could reach
boards will see them refused.

### Changed — `stapel-core` floor raised to 0.27.0

The floor had been `>=0.10` since long before this module used any of core's
tenancy machinery. `django/scope.py` exists only in 0.27.0.

## [0.1.8] — 2026-08-02

Fix-up: 0.1.7's `publish.yml` test gate never installed `stapel-tools`,
unlike `ci.yml` — the new `docs/llms.txt` drift/determinism tests in
`tests/test_contract.py` failed at the tag-triggered publish workflow
(0.1.7 never reached PyPI). `publish.yml` now installs `stapel-tools`
the same way `ci.yml` does. No other change.

## [0.1.7] — 2026-08-02

Packaging/docs catch-up, no behavior change:

- Badge canon + Python 3.14 classifier; migration-lint enabled in CI.
- `docs/llms.txt` — the fifth contract artifact (badge-canon §3),
  rendered from the curated (hand-authored) `docs/capabilities.json` by
  `stapel_tools.llms_txt`; `capabilities.json`'s `version` field brought
  in sync with `pyproject.toml` (0.1.5 → 0.1.7), no other change to its
  hand-authored content.

## [0.1.5] — 2026-07-17

Fleet follow-up to stapel-core 0.12.0 (legacy shim sweep). No source
changes needed. Full suite green against core 0.12.0.

### Changed
- `stapel-core` dependency ceiling `<0.12` → `<0.13`.

## [0.1.4] — 2026-07-17

### Changed
- `stapel-core` ceiling raised `>=0.10,<0.11` → `>=0.10,<0.12` (core 0.11
  fleet re-pin: default bus, nav, config-checks, error params/language —
  additive for modules). Suite green as-is.

## [0.1.2] — 2026-07-11

Patch release: HEAD had advanced past the `v0.1.1` tag without a release;
`0.1.2` publishes the accumulated non-code housekeeping and fixes the core
pin. No behavior changes.

### Fixed
- Repinned `stapel-core` to the `>=0.10,<0.11` window — the published
  `0.10.0`; the old `>=0.8,<0.9` pin no longer resolved against PyPI.

### Added
- `CONFIG.MD` registry (static-scaffold-and-config.md §2): every key
  stapel-tasks reads through its AppSettings namespace, with source,
  purpose, required flag and default — aggregated into a scaffolded
  project's root CONFIG.MD by `assemble_scaffold`.
- `make migration-lint` + CI step (release-management.md §3; the CI step
  ships commented-out until module CI can install stapel-tools).

### Changed
- MODULE.md: AS-5 access-category review documented — all models stay on
  the implicit `@access.standard` (business/domain objects; none match the
  ops/secret shape).
- README: CI/coverage/PyPI badges.

## [0.1.1] — 2026-07-06

### Changed
- Pinned `stapel-core` to the `>=0.8,<0.9` window (library-standard §7.1: one
  minor window; floor `0.8.0` is published on PyPI — no pin into the void).
- Pinned `stapel-attributes` to the `>=0.3,<0.4` window (was `>=0.1,<0.2` —
  a stale sibling pin predating attributes 0.3.x; same §7.1 rule).

- CI: added the release-track job (library-standard §7.4) — installs the package
  the way an end user does (`pip install .`, dependencies resolved from PyPI
  strictly by the declared pins, no git-main core, no editable siblings), asserts
  `stapel-core` resolves inside the `0.8` window, and runs an import smoke.
  Advisory (continue-on-error) until the whole stapel graph is on PyPI; becomes
  the blocking precondition for a `vX.Y.Z` tag once it is.


## [0.1.0] — 2026-07-06

Initial release. A *generic* task/kanban domain for the Stapel framework —
useful to any project on its own, and the substrate Stapel Studio's kanban
(system-design §7.17) projects onto without inheriting a private pipeline
FSM. Design: `docs/tasks-module.md` in the stapel workspace.

### Added
- **Board / Column / Task / ChecklistItem / TaskComment** models. A card's
  status *is* its column; the fixed `ColumnCategory` enum
  (`backlog/active/review/waiting/done`) carries the machine semantics no
  configuration may own (when to complete a card, what "awaiting you" means).
  UUID primary keys throughout; opaque nullable `workspace_id` tenancy (no FK
  to any Workspace model).
- **Workflow-as-data lite** — columns are per-board data; an optional
  `Board.settings["transitions"]` whitelist plus the `MOVE_POLICY` seam gate
  moves (`allow` / `deny(reason_key)` / `defer`). No FSM engine in the module.
- **Fractional-index positioning** (`positioning.py`) — drag-and-drop is a
  `move` writing a single row (midpoint between neighbours); a rare
  precision-exhausted gap triggers an O(n) column rebalance. `position` is
  not unique — concurrent drags never contend on the same row.
- **Projection seam (managed cards)** — opaque `origin_type`/`origin_ref`/
  `origin_meta` with a `(board, origin_type, origin_ref)` uniqueness
  constraint make an external orchestrator's projection idempotent
  (`services.upsert_task_by_origin`). The module knows nothing about any
  pipeline.
- **Custom fields via stapel-attributes — a *soft* seam** (`features.py`):
  a board owns the schema (`feature_defs`), a card stores DAO values
  (`features`); validation/normalization delegate to stapel-attributes when
  installed and degrade to a documented pass-through when it is not.
- **Event surface** through the transactional outbox (`mutate_and_emit` from
  the first commit; `emit-check` CI gate): `task.created`, `task.updated`,
  `task.moved`, `task.assigned`, `task.completed`, `task.comment_added`,
  `task.checklist_item_changed`, `task.archived`. Categories travel in
  move/completed payloads so subscribers react to semantics, not column names.
- **comm Functions** — `tasks.get`, `tasks.list_board`, `tasks.create`,
  `tasks.move`, `tasks.comment` (schemas in `schemas/functions/`) — the
  transport-agnostic mirror of `services` and the natural MCP-tool candidates.
- **REST API** — boards CRUD, columns CRUD + reorder, tasks CRUD + move +
  assign, comments, checklist items. DTO/serializer seams
  (`SerializerSeamMixin`), scope+permission seam (`SCOPE_PROVIDER`), anchor
  pagination on the card list, OpenAPI (drf-spectacular).
- **Board preset registry** — an open merge registry (`register_board_preset`
  + `STAPEL_TASKS["BOARD_PRESETS"]`) with a built-in `simple` preset.
- **GDPR** — a `user.deleted` consumer + `TasksGDPRProvider` that
  *anonymizes* (cards are shared team artifacts): authored cards/comments are
  de-linked, assignments dropped, nothing another user owns is destroyed.
- **System checks** on every seam config (E: SCOPE_PROVIDER / MOVE_POLICY /
  BOARD_PRESETS).

### Requires
- **stapel-core with the renamed taskstore label.** stapel-core's background
  `taskstore` app historically used the Django label `stapel_tasks`; this
  module owns that label for the generic task domain, so it must be installed
  alongside a stapel-core whose taskstore label is `stapel_taskstore`. See
  MODULE.md §"stapel-core requirement".

[0.1.2]: https://github.com/usestapel/stapel-tasks/releases/tag/v0.1.2
[0.1.1]: https://github.com/usestapel/stapel-tasks/releases/tag/v0.1.1
[0.1.0]: https://github.com/usestapel/stapel-tasks/releases/tag/v0.1.0
