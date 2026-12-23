# stapel-tasks — MODULE.md

> Agent-facing map of this module: what it provides, where to extend it
> without forking, and what not to do. Kept in the same PR as any change to a
> seam. See also README.md and CHANGELOG.md. Design of record:
> `docs/tasks-module.md` in the stapel workspace.

## What this module provides

- **Board / Column / Task / ChecklistItem / TaskComment** — the generic
  task/kanban domain. A card's **status is its column** (no separate status
  field); a column's `category` (`backlog/active/review/waiting/done`) is a
  fixed machine vocabulary that owns the semantics configuration must not
  (when to emit `issue.completed`, what "awaiting you" means, how to group
  columns in a summary view). All PKs are UUIDs; tenancy is an opaque nullable
  `workspace_id` — **no FK** to any Workspace model.
- **Workflow-as-data lite** — columns are per-board data; moves default to
  any→any. An optional `Board.settings["transitions"]` whitelist and the
  `MOVE_POLICY` seam constrain moves. There is deliberately no FSM engine.
- **Fractional-index positioning** — drag-and-drop is a `move` that writes a
  single row (the moved card's `position` = midpoint of its neighbours); a
  rare precision-exhausted gap triggers an O(n) column rebalance. `position`
  is not unique, so concurrent drags never contend on one row.
- **Projection seam (managed cards)** — opaque `origin_type` / `origin_ref` /
  `origin_meta`, uniquely keyed `(board, origin_type, origin_ref)`, let an
  external orchestrator project idempotently. The module never interprets
  these and knows nothing of any pipeline. `origin_meta` (written by the
  projector) is distinct from `features` (defined by the board's users).
- **Custom fields via stapel-attributes (a soft seam)** — the board owns the
  schema (`feature_defs`), the card stores DAO values (`features`);
  validation/normalization delegate to stapel-attributes when installed and
  degrade to a pass-through when it is not.
- **Event surface + comm Functions** — all mutations emit through the outbox;
  Functions mirror the service layer for microservice topologies / MCP tools.
- **REST API** — boards/columns/tasks/comments/checklist, DTO + serializer
  seams, scope+permission seam, anchor pagination, OpenAPI. Two reads of the
  same cards, on purpose: `GET boards/{id}/tasks` is a keyset **feed**
  (`-created_at`), `GET boards/{id}/cards` is the **board shape** — columns in
  order, cards grouped by column key and sorted by `position`, capped by
  `BOARD_CARDS_MAX` with a `truncated` flag. A kanban client reads the latter
  in one round trip; both go through the one `services.board_cards`, which the
  `tasks.list_board` Function also uses, so the two transports cannot disagree.
- **Discoverable vocabularies** — `GET boards/presets` serves the effective
  preset registry (built-ins + whatever the host merged in), the fixed column
  categories and checklist states, and the configured `PRIORITY_SCALE`. A
  board-creation form needs facts a host can change at runtime; guessing them
  from a hard-coded list in the client is how a client and a deployment drift.
- **Contract triad** — `make contract` emits `docs/schema.json`,
  `docs/flows.json` and `docs/errors.json` from a single-module
  `{tasks + core}` instance mounted at the canonical `/tasks/api/v1/` prefix
  (`_codegen.py`), plus `translations/errors.{ru,es}.json`. These are the
  files `@stapel/tasks-react`'s `gen:api` / `gen:flows` / `gen:errors` read;
  `make contract-check` (and `tests/test_contract.py`) fail on drift.
- **GDPR** — a data owner named `tasks` for `account` and `workspace` (see
  "Erasure" below); account erasure *anonymizes* (cards are shared team
  artifacts) and is paired with a `user.merged` consumer that *re-parents* —
  the opposite operation, and the one core 0.52.x requires alongside it
  (`stapel_core.lifecycle.E001`).

## Erasure (GDPR data owner `tasks`)

`apps.py` calls `register_gdpr_owner`; `erasure.py` holds what is erased.

| Subject | Effect |
|---|---|
| `account` | authorship de-linked, the user's comment bodies scrubbed, assignments dropped |
| `workspace` | hard delete of every board with that `workspace_id`, archived included: columns, cards, checklists, comments. Un-scoped (`NULL`) boards are never touched |

A card of another workspace sitting in one of the erased columns blocks a
workspace erasure: `ForeignCardsInWorkspace` (card and board ids only), no
receipt, nothing deleted. Move the card to a column of its own board.

No card events are emitted for an erasure. There is no workspace export:
`export` is keyed by user.

**Host declaration.** stapel-gdpr waits only for owners the host declares for
the subject type:

```python
STAPEL_GDPR = {"DATA_OWNERS": {"tasks": ["account", "workspace"], ...}}
```

Bump `DATA_OWNERS_VERSION` with it. Declared for `account` only (or as a bare
name in the list form), the boards are still deleted on a workspace erasure,
but the request can report itself deleted before, or without, this module
having run; stapel-gdpr warns `gdpr.W012` where both are installed together.

**Workspaces erased before the `workspace` claim.** Their boards remain and
their receipts do not cover them; nothing is back-filled. A request that was
left timed out waiting for `tasks` can be re-driven with stapel-gdpr's
`gdpr_redrive_timeouts`. For requests already reported deleted, take the ids
where stapel-gdpr runs:

```python
ErasureRequest.objects.filter(subject_type="workspace", state="deleted") \
    .values_list("subject_key", flat=True)
```

and pass them where the boards live:

```bash
manage.py tasks_workspace_boards                        # workspaces holding boards
manage.py tasks_workspace_boards --workspace-id <id>    # dry run
manage.py tasks_workspace_boards --workspace-id <id> --apply
```

The command writes no erasure receipt.

## Running next to stapel-core's comm Tasks

A stapel-core "comm Task" is a background function call, unrelated to the cards
here. Both apps install together: core's store
(`stapel_core.django.taskstore`) has the label `stapel_taskstore`, this module
has `stapel_tasks`. The action namespace `task.*` belongs to core's comm Tasks;
this module emits `issue.*` and declares no schema under `task.`
(`tests/test_comm_task_coexistence.py`).

## Admin categories (`@access`, admin-suite AS-5)

Reviewed against `stapel_core.access.access`'s three categories (business /
ops / secret). Outcome: **zero decorators** — every model here stays on the
implicit `@access.standard` default.

- `Board`, `Column`, `Task`, `ChecklistItem`, `TaskComment` are all
  business/domain rows staff and end users directly create, read, and edit
  through the admin or the API — a Trello-like kanban surface, not service
  machinery. None matches `ops` (outbox/dedup/TTL-expiring/audit-log shape:
  no queue, no delivery/attempt bookkeeping, nothing meant to be invisible to
  staff) or `secret` (no token/key/credential/password-shaped field on any
  model — `origin_meta`/`features`/`settings` are opaque JSON payloads owned
  by the host, not credentials).
- No hidden audit-log, webhook-delivery, or notification-delivery model
  exists elsewhere in this repo (checked: `models.py` is the only file
  defining a `models.Model` subclass outside migrations).
- No disputed/ambiguous cases.

Since nothing is decorated, `admin.py`'s existing `ModelAdmin` registrations
are unchanged (no swap to `StapelModelAdmin` was needed).

## Extension points (fork-free)

### 1. `SCOPE_PROVIDER` — tenancy + permissions (dotted path, REPLACE)

`STAPEL_TASKS["SCOPE_PROVIDER"]` points at a `stapel_tasks.scope.ScopeProvider`
subclass with three methods:

- `resolve(request) -> workspace_id | None` — the scope stamped on boards
  created via the request;
- `filter(queryset, request)` — restrict a queryset to the visible scope;
- `can(request, action, board=None) -> bool` — permission check for
  `READ` / `WRITE` / `ADMIN` (the constants in `stapel_tasks.scope`).
  Answer False for "no"; raise `MandateUnavailable` (503) for "could not find
  out" — a lookup that failed is not a permission that was granted.

The default `DefaultScopeProvider` is a single global scope. Its `can` no
longer answers True unconditionally: it answers with the third principal state
(`stapel_core.django.scope`), so a registered account holding no mandate in
any workspace is refused, and `filter` returns nothing for it. Where nothing
can answer the mandate question at all, the permissive single-tenant behaviour
stands.

Board creation refuses (503 `error.503.tasks_scope_unresolved`) when `resolve`
returns `None` in a deployment that knows what a workspace is: `NULL` tenancy
is valid in the table and legitimate for a single-tenant host, but in a
multi-tenant one it is a board no membership check can ever reach.

A stapel-workspaces-aware host swaps in a provider that reads the active
`workspace_id` and checks roles (viewer→READ, member→WRITE, admin→ADMIN). This
module never imports stapel-workspaces — the host's provider does. Guarded by
system checks `E001`/`E002` and `E007`/`W001` (running the shipped
single-scope provider is an ERROR where this deployment has workspaces, a
warning where it is genuinely standalone).

### 2. `MOVE_POLICY` — drag-and-drop authorization (dotted path, REPLACE)

`STAPEL_TASKS["MOVE_POLICY"]` points at a `stapel_tasks.policy.MovePolicy`
subclass. `check(task, from_column, to_column, actor)` returns a
`MoveDecision`: `allow()` (apply), `deny(reason_key)` (reject with a
localizable key → HTTP 409 / `{"result":"denied"}`), or `defer()` (accept as
a command but do not apply → HTTP 202 / `{"result":"deferred"}` — the managed
card is moved later by its external owner).

The default `AllowAllMovePolicy` allows any move but honours a per-board
`transitions` whitelist. A Studio-style host registers a policy that permits
human input only where its automaton allows it. Guarded by `E003`/`E004`.

### 3. `BOARD_PRESETS` — board-shape presets (open registry, MERGE)

`STAPEL_TASKS["BOARD_PRESETS"]` and `register_board_preset(key, factory)`
merge **over** the built-in `simple` preset (a `factory` is a zero-arg
callable returning `list[ColumnSpec]`; `None` removes a built-in). Only the
mechanism (registry + category vocabulary) is open — a specific set of
pipeline states is private product semantics registered by the host that owns
it, never shipped here. Guarded by `E005`/`E006`. Whatever a host merges in
becomes visible to clients through `GET boards/presets` — the registry is the
one source, no second list to keep in sync.

### 4. Custom-field seam (`features.py`, soft attributes integration)

`Board.feature_defs` is a stapel-attributes FeatureDef config list;
`Task.features` holds the normalized DAO. `services.create_task` /
`update_task` call `features.validate_features` + `normalize_features`. With
stapel-attributes installed these run the real DTO→DAO pipeline; without it
the seam is a pass-through governed by `STORE_UNKNOWN_FEATURES` (keep raw DTO
vs. drop). Add vertical field types with attributes' own
`register_feature_type` — no change here.

### 5. Serializer seams (per view)

Every APIView mixes in `SerializerSeamMixin` with
`request_serializer_class` / `response_serializer_class` (+ `get_*` methods).
Subclass a view and set these to reshape a contract without rewriting the
method body. The DTOs (`dto.py`) are the API models — never ORM instances.

### 6. Event surface (comm — subscribe, don't fork)

| Kind | Name | Payload (essentials) |
|---|---|---|
| Emit | `issue.created` | `board_id, task_id, title, column, category, creator_id, origin_*` |
| Emit | `issue.updated` | `task_id, board_id, changed_fields[], actor_id` |
| Emit | `issue.moved` | `task_id, board_id, from/to_column, from/to_category, actor_id` |
| Emit | `issue.assigned` | `task_id, board_id, assignee_id, op(assigned/unassigned), actor_id` (`actor_id == assignee_id` is self-assignment) |
| Emit | `issue.completed` | `task_id, board_id, completed_at, origin_ref` (entered a DONE column) |
| Emit | `issue.comment_added` | `task_id, board_id, comment_id, author_id` (human→projector reply channel) |
| Emit | `issue.checklist_item_changed` | `task_id, item_id, ref, state` (QA channel — a FAILED step) |
| Emit | `issue.archived` | `task_id, board_id, actor_id` |
| Consume | `gdpr.erasure.requested` | `account` / `workspace` erasure; answered with `gdpr.section.erased` |
| Consume | `gdpr.owner.probe` | answered with `gdpr.owner.alive` |
| Consume | `user.deleted` | GDPR anonymization (deprecated signal) |
| Consume | `user.merged` | `from_user_id, into_user_id, reason` — re-parent `Task.creator`, `Task.assignees` and `TaskComment.author` onto the surviving account |
| Function | `tasks.get` | `{task_id}` → `{task}` |
| Function | `tasks.list_board` | `{board_id, column?, category?, assignee_id?}` → columns + cards-by-column |
| Function | `tasks.create` | `{board_id, title, column?, features?, origin?}` → `{task_id}` |
| Function | `tasks.move` | `{task_id, to_column, index?}` → `{result: applied/deferred/denied, reason_key?}` |
| Function | `tasks.comment` | `{task_id, body}` → `{comment_id}` |

Reactions to these events (webhooks, notifications) are a subscription-layer
concern, not this module's — subscribe `@on_action` in-process until
stapel-webhooks arrives.

**Merge policy (`user.merged`).** All three user columns move, in one
transaction. Where both accounts are assigned to the same card the survivor's
membership stays and the guest's is dropped — the M2M through table is unique
on `(task, user)`, so the fold is what keeps the set a set. **No
`issue.assigned` fact is emitted**: that fact means "this card became somebody's
job", and here the same person keeps the same cards under a different id —
announcing it would fire an assignment notification for work they already had.
A guest with cards to carry and a survivor this deployment has not projected
yet raises `actions.MergeTargetNotReady`, so the outbox redelivers rather than
marking the transfer done. Schema: `schemas/consumes/user.merged.json`.

### 7. `MEMBERSHIP_VALIDATOR` — who may be assigned (dotted path, REPLACE)

`STAPEL_TASKS["MEMBERSHIP_VALIDATOR"]` points at a callable
`(user_ids, workspace_id) -> iterable of allowed ids`. `user_ids` is a sorted
list of canonical string ids; `workspace_id` is the board's scope as a string,
or `None`. The default `stapel_tasks.membership.existing_users` allows every
existing user. A workspaces-aware host returns the members of the workspace.

The answer is always narrowed to users that exist in this service: an
assignment is a foreign key, so a user must be projected here before they can
be assigned, whatever the validator says.

`services.create_task` and `services.set_assignees` ask it, so the REST views
and in-process callers share one rule; a refusal raises
`membership.InvalidAssignees` (REST: 400 `error.400.tasks_invalid_assignees`)
and nothing is written. Only ids being added are asked about: removing, or
keeping someone who no longer qualifies, is always possible. The `user.merged`
re-parenting and the Django admin do not go through it. Raise from the
validator for "could not find out" (`MandateUnavailable`, 503). Guarded by
`E008`/`E009`.

### 8. Service layer is the primary API

An in-process orchestrator projects cards by calling `stapel_tasks.services`
directly (`upsert_task_by_origin` / `move_task` / `update_task` /
`set_checklist_item_state`), which is the transport-agnostic core; the comm
Functions are the same operations for a microservice topology. There is no
special "orchestrator API" — origin handles + `MOVE_POLICY` + events suffice.

## Anti-patterns

- **Do not add a status field** — the column is the status; the category is
  the machine semantic. Splitting them re-introduces Jira-class drift.
- **Do not model pipeline states as categories** — categories are a fixed
  generic vocabulary. Private state machines belong in a private preset +
  `MOVE_POLICY`, projected via `origin_*`.
- **Do not make `position` unique** — it is a fractional index; uniqueness
  would turn every drag into an O(n) contended renumber.
- **Do not write `origin_meta` from a normal user path** — it is owned by the
  projecting system (service API / Function), read-only over REST.
- **Do not emit outside `mutate_and_emit`/`transaction.atomic`** — the
  `emit-check` gate fails the build; the outbox guarantee depends on it.
- **Do not import another module** — cross-module interaction is comm by
  string name only.

## App-layer override vs. upstream contribution

Litmus: **needs a monkeypatch or an edit inside the package → upstream**;
**a setting, subclass, registered provider or event subscription suffices →
app-layer.** Custom workflow rules (`MOVE_POLICY`), tenancy/permissions
(`SCOPE_PROVIDER`), board shapes (`BOARD_PRESETS`), field types (attributes'
`register_feature_type`), reshaped contracts (serializer seams) and reactions
to events are all app-layer. A missing seam ("should be configurable but only
a fork works") is an upstream bug — file it in
`docs/module-extension-gaps.md`.
