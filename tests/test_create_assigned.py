"""A card created with assignees announces each of them."""
import pytest

from stapel_tasks import services


@pytest.mark.django_db
def test_create_emits_assigned_per_assignee(user, other_user, captured_events):
    board = services.create_board(name="B", preset="simple")
    task = services.create_task(
        board=board, title="t", creator=user, assignee_ids=[user.pk, other_user.pk]
    )

    assigned = [e.payload for e in captured_events if e.event_type == "issue.assigned"]
    assert sorted(p["assignee_id"] for p in assigned) == sorted(
        [str(user.pk), str(other_user.pk)]
    )
    assert {(p["op"], p["task_id"], p["actor_id"]) for p in assigned} == {
        ("assigned", str(task.id), str(user.pk))
    }
    assert [e.event_type for e in captured_events][0] == "issue.created"


@pytest.mark.django_db
def test_create_without_assignees_emits_none(captured_events):
    board = services.create_board(name="B", preset="simple")
    services.create_task(board=board, title="t")
    assert [e.event_type for e in captured_events] == ["issue.created"]
