"""``assignee_ids`` comes back sorted on every read, whatever the database order."""
import uuid

import pytest
from django.urls import reverse
from stapel_core.comm import call

from stapel_tasks import services


@pytest.mark.django_db
def test_assignee_ids_are_sorted_on_every_read(
    auth_client, django_user_model, monkeypatch
):
    # Usernames run against the ids, and the default ordering makes the
    # database answer in username order: the order a plan is free to pick.
    monkeypatch.setattr(django_user_model._meta, "ordering", ["username"])
    users = [
        django_user_model.objects.create_user(
            id=uuid.UUID(int=n), username=name, email=f"{name}@example.com", password="x"
        )
        for n, name in ((3, "a"), (1, "c"), (2, "b"))
    ]
    board = services.create_board(name="B", preset="simple")
    task = services.create_task(
        board=board, title="t", assignee_ids=[u.pk for u in users]
    )
    expected = sorted(str(u.pk) for u in users)
    assert [str(u.pk) for u in task.assignees.all()] != expected

    cards = auth_client.get(reverse("tasks-board-cards", args=[board.id])).data["cards"]
    detail = auth_client.get(reverse("tasks-task-detail", args=[task.id])).data
    function = call("tasks.get", {"task_id": str(task.id)})["task"]

    for card in (cards[task.column.key][0], detail, function):
        assert card["assignee_ids"] == expected
