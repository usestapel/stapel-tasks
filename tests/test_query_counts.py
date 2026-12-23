"""Card list reads run a constant number of queries, whatever the card count."""
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from stapel_core.comm import call

from stapel_tasks import services


def _board(users, cards):
    """Cards spread over every column; card i has i % 3 + 1 assignees and is
    blocked by up to three earlier cards."""
    board = services.create_board(name=f"B{cards}", preset="simple")
    columns = list(board.columns.order_by("order"))
    made = []
    for i in range(cards):
        task = services.create_task(
            board=board, title=f"t{i}", creator=users[0], column=columns[i % len(columns)],
            assignee_ids=[u.pk for u in users[: i % 3 + 1]],
        )
        services.add_checklist_item(task, text="step")
        task.blocked_by.add(*made[-3:])
        made.append(task)
    return board


def _board_cards(client, board):
    resp = client.get(reverse("tasks-board-cards", args=[board.id]))
    assert resp.status_code == 200
    return [c for column in resp.data["cards"].values() for c in column]


def _task_feed(client, board):
    resp = client.get(reverse("tasks-tasks", args=[board.id]))
    assert resp.status_code == 200
    return resp.data["items"]


def _list_board_function(client, board):
    out = call("tasks.list_board", {"board_id": str(board.id)})
    return [c for column in out["cards"].values() for c in column]


@pytest.mark.django_db
@pytest.mark.parametrize("read", [_board_cards, _task_feed, _list_board_function])
def test_query_count_does_not_grow_with_cards(
    read, auth_client, user, other_user, django_user_model
):
    third = django_user_model.objects.create_user(
        username="carol", email="carol@example.com", password="x"
    )
    users = [user, other_user, third]
    counts = {}
    for size in (5, 50):
        board = _board(users, size)
        with CaptureQueriesContext(connection) as queries:
            cards = read(auth_client, board)
        assert len(cards) == size
        assert len({c["column"] for c in cards}) == 3
        for card in cards:
            n = int(card["title"][1:]) % 3 + 1
            assert set(card["assignee_ids"]) == {str(u.pk) for u in users[:n]}
        if read is not _list_board_function:
            assert sum(len(c["blocked_by_ids"]) for c in cards) == 3 * size - 6
            assert all(len(c["checklist"]) == 1 for c in cards)
        counts[size] = len(queries)
    assert counts[5] == counts[50], counts
