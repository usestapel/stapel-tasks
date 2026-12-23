## What this is

A **generic task domain** — Board / Column / Task / ChecklistItem /
TaskComment, a REST surface, a full outbox event surface, and custom fields
via stapel-attributes. It is useful to any project by itself (a team runs a
board by hand), and it is the substrate an orchestrator *projects* onto: an
external state machine drives cards through opaque `origin_*` handles and the
`MOVE_POLICY` seam — the module knows nothing about the machine.

## Quick start

```bash
pip install stapel-tasks              # core
pip install "stapel-tasks[attributes]"  # + typed custom-field validation
```

```python
INSTALLED_APPS = [
    # ...
    "stapel_tasks",
]

# urls.py
path("tasks/", include("stapel_tasks.urls"))
```

> Core's background "comm Task" store (`stapel_core.django.taskstore`, label
> `stapel_taskstore`) installs alongside this module. The `task.*` actions are
> core's; this module emits `issue.*`.

## Concepts

- **Board** — an ordered set of columns and the cards on them. Owns the
  custom-field *schema* (`feature_defs`) and optional workflow `settings`.
- **Column** — a status. Its `key` is the card's status; its `category`
  (`backlog/active/review/waiting/done`) is the fixed machine semantic.
- **Task (card)** — status = its column; order within the column is a
  fractional `position` (drag-and-drop moves write one row). Custom-field
  values live in `features`; a projecting system writes `origin_meta`.
- **Move** — drag-and-drop is a `move` validated by `MOVE_POLICY`:
  `allow` / `deny(reason_key)` / `defer` (the managed-card path).

Two reads of the same cards, deliberately: `GET boards/{id}/tasks` is a keyset
**feed** (`-created_at`), `GET boards/{id}/cards` is the **board shape** —
columns in order, cards grouped by column key and sorted by `position`. A
kanban view wants the second. `GET boards/presets` serves the vocabularies a
board-creation form needs (presets, categories, checklist states, priority
scale) instead of making the client hard-code them.

```python
from stapel_tasks import services

board = services.create_board(name="Team", preset="simple")
card = services.create_task(board=board, title="Ship it")
services.move_task(card, to_column=board.columns.get(key="done"))  # emits issue.completed
```

## comm surface

| Kind | Name | Purpose |
|---|---|---|
| Emit | `issue.created` / `issue.updated` / `issue.moved` / `issue.assigned` / `issue.completed` / `issue.comment_added` / `issue.checklist_item_changed` / `issue.archived` | Card lifecycle facts (via the outbox) |
| Consume | `gdpr.erasure.requested` / `gdpr.owner.probe` / `user.deleted` | GDPR: account anonymization, workspace deletion |
| Function | `tasks.get` / `tasks.list_board` / `tasks.create` / `tasks.move` / `tasks.comment` | Machine interface / MCP-tool candidates |

## Settings (`STAPEL_TASKS`)

| Key | Default | What it customizes |
|---|---|---|
| `SCOPE_PROVIDER` | single global scope, allow-all | Tenancy resolution/filtering + permissions |
| `MOVE_POLICY` | allow any move (honours `transitions`) | Drag-and-drop authorization |
| `MEMBERSHIP_VALIDATOR` | any existing user | Who may be assigned to a card |
| `BOARD_PRESETS` | `{}` (merged over built-in `simple`) | Board-shape presets |
| `STORE_UNKNOWN_FEATURES` | `True` | Keep raw custom fields when attributes is absent |
| `DEFAULT_PAGE_SIZE` | `100` | Card-list page size |
| `BOARD_CARDS_MAX` | `2000` | Cap on the whole-board read (`truncated` beyond it) |
| `PRIORITY_SCALE` | low/normal/high/urgent | Priority steps served to clients |

See [MODULE.md](https://github.com/usestapel/stapel-tasks/blob/main/MODULE.md) for the full seam map (providers, registries, serializer
seams, comm tables, anti-patterns, override-vs-upstream).
