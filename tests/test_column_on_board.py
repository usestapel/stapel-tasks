"""A card never sits in another board's column."""
import uuid

import pytest

from stapel_tasks import services
from stapel_tasks.models import Board, Column, Task


@pytest.fixture
def boards(db):
    return (
        services.create_board(name="A", preset="simple"),
        services.create_board(name="B", preset="simple"),
    )


def test_create_refuses_a_foreign_column(boards, captured_events):
    a, b = boards
    with pytest.raises(services.ColumnNotOnBoard):
        services.create_task(board=a, title="t", column=b.columns.first())
    assert not Task.objects.exists()
    assert captured_events == []


def test_move_refuses_a_foreign_column(boards, captured_events):
    a, b = boards
    task = services.create_task(board=a, title="t")
    before = task.column_id
    captured_events.clear()

    with pytest.raises(services.ColumnNotOnBoard):
        services.move_task(task, to_column=b.columns.get(key="done"))

    task.refresh_from_db()
    assert (task.column_id, task.completed_at) == (before, None)
    assert captured_events == []


@pytest.mark.parametrize("exists", [False, True])
def test_upsert_refuses_a_foreign_column_before_writing(boards, exists):
    a, b = boards
    origin = {"board": a, "origin_type": "x", "origin_ref": "1"}
    if exists:
        services.upsert_task_by_origin(title="old", **origin)

    with pytest.raises(services.ColumnNotOnBoard):
        services.upsert_task_by_origin(title="new", column=b.columns.first(), **origin)

    assert list(Task.objects.values_list("title", flat=True)) == (["old"] if exists else [])


@pytest.mark.django_db
@pytest.mark.parametrize(
    "spell", [str, lambda u: u.hex, lambda u: str(u).upper()], ids=["str", "hex", "upper"]
)
def test_own_column_is_accepted_however_the_board_id_is_spelled(spell):
    pk = uuid.UUID("abcdef12-3456-4abc-8def-abcdef123456")
    board = Board.objects.create(id=spell(pk), name="B")
    for order, key in enumerate(("todo", "doing")):
        Column.objects.create(board=board, key=key, name=key, order=order)
    assert board.id == spell(pk)  # the instance still holds the string

    default = services.create_task(board=board, title="default column")
    fetched = Column.objects.get(board_id=pk, key="doing")
    explicit = services.create_task(board=board, title="fetched column", column=fetched)
    services.move_task(explicit, to_column=Column.objects.get(board_id=pk, key="todo"))
    services.upsert_task_by_origin(
        board=board, origin_type="x", origin_ref="1", title="u", column=fetched
    )

    assert default.column.key == "todo"
    assert Task.objects.filter(board_id=pk).count() == 3
