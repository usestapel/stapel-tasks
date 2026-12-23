"""Workspace erasure: the data-owner side of the protocol."""
import logging
import traceback
import uuid
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import transaction
from stapel_core.comm import action_registry, emit, subscribe_action
from stapel_core.gdpr import registered_gdpr_owners

from stapel_tasks import erasure, services
from stapel_tasks.models import Board, ChecklistItem, Column, Task, TaskComment


def _populate(workspace_id, user):
    board = services.create_board(name="B", preset="simple", workspace_id=workspace_id)
    first = services.create_task(board=board, title="a", creator=user,
                                 assignee_ids=[user.pk])
    second = services.create_task(board=board, title="b", parent=first)
    second.blocked_by.add(first)
    services.add_checklist_item(first, text="step")
    services.add_comment(first, body="hi", author=user)
    services.archive_task(second)
    return board


def _rows(workspace_id):
    on_board = {"task__board__workspace_id": workspace_id}
    return {
        "boards": Board.objects.filter(workspace_id=workspace_id).count(),
        "columns": Column.objects.filter(board__workspace_id=workspace_id).count(),
        "cards": Task.objects.filter(board__workspace_id=workspace_id).count(),
        "checklist_items": ChecklistItem.objects.filter(**on_board).count(),
        "comments": TaskComment.objects.filter(**on_board).count(),
        "assignments": Task.assignees.through.objects.filter(**on_board).count(),
        "blockers": Task.blocked_by.through.objects.filter(
            from_task__board__workspace_id=workspace_id
        ).count(),
    }


@pytest.fixture
def two_workspaces(user):
    a, b = uuid.uuid4(), uuid.uuid4()
    _populate(a, user)
    _populate(b, user)
    _populate(None, user)
    return a, b


@pytest.fixture
def protocol(db):
    """Receipts and probe answers this module emits."""
    seen = []

    def handler(event):
        if event.payload.get("owner") == "tasks":
            seen.append(event)

    names = ("gdpr.section.erased", "gdpr.owner.alive")
    for name in names:
        subscribe_action(name, handler)
    yield seen
    for name in names:
        action_registry._subscribers[name].remove(handler)


def _request(subject_type, subject_key, correlation_id="c1"):
    with transaction.atomic():
        emit("gdpr.erasure.requested", {
            "correlation_id": correlation_id,
            "subject_type": subject_type,
            "subject_key": str(subject_key),
            "workspace_id": "",
        })


def test_registered_for_both_scopes():
    assert registered_gdpr_owners()["tasks"] == ("account", "workspace")


@pytest.mark.django_db
def test_probe_answers_both_subject_types(protocol):
    with transaction.atomic():
        emit("gdpr.owner.probe", {"correlation_id": "p1"})
    assert [e.payload["subject_types"] for e in protocol] == [["account", "workspace"]]


@pytest.mark.django_db
def test_workspace_erasure_removes_that_workspace_only(two_workspaces, protocol):
    a, b = two_workspaces
    kept_b, kept_unscoped = _rows(b), _rows(None)
    assert all(_rows(a).values())  # every kind of row is there to be erased

    _request("workspace", a)

    assert not any(_rows(a).values()), _rows(a)
    assert _rows(b) == kept_b
    assert _rows(None) == kept_unscoped
    (receipt,) = protocol
    assert receipt.payload["subject_type"] == "workspace"
    assert receipt.payload["counts"] == {
        "boards": 1, "columns": 3, "cards": 2, "checklist_items": 1, "comments": 1,
    }


@pytest.mark.django_db
def test_redelivery_receipts_zeroes(two_workspaces, protocol):
    a, _ = two_workspaces
    _request("workspace", a)
    _request("workspace", a)
    first, second = [e.payload for e in protocol]
    assert first["receipt_id"] == second["receipt_id"]
    assert set(second["counts"].values()) == {0}


@pytest.mark.django_db
def test_no_receipt_and_no_partial_delete_when_erase_fails(
    two_workspaces, protocol, monkeypatch
):
    a, _ = two_workspaces
    before = _rows(a)

    def boom(*args, **kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(Board.objects, "filter", boom)
    with pytest.raises(Exception):
        _request("workspace", a)
    monkeypatch.undo()

    assert protocol == []
    assert _rows(a) == before


@pytest.mark.django_db
@pytest.mark.parametrize("key", ["", "   ", "not-a-uuid"])
def test_unusable_workspace_key_erases_nothing(two_workspaces, protocol, key):
    _request("workspace", key)
    assert protocol == []
    assert Board.objects.count() == 3


@pytest.mark.django_db
def test_account_erasure_receipts_once_and_keeps_boards(two_workspaces, user, protocol):
    _request("account", user.pk)

    (receipt,) = protocol
    assert receipt.payload["counts"] == {
        "cards_anonymized": 3, "comments_anonymized": 3, "assignments_removed": 3,
    }
    assert Board.objects.count() == 3 and Task.objects.count() == 6
    assert not Task.objects.filter(creator=user).exists()


@pytest.mark.django_db
def test_command_is_dry_run_by_default(two_workspaces):
    a, b = two_workspaces
    out = StringIO()
    call_command("tasks_workspace_boards", stdout=out)
    assert f"{a} boards=1" in out.getvalue() and f"{b} boards=1" in out.getvalue()

    call_command("tasks_workspace_boards", "--workspace-id", str(a), stdout=out)
    assert f"{a} would delete boards=1 cards=2" in out.getvalue()
    assert Board.objects.count() == 3

    call_command("tasks_workspace_boards", "--workspace-id", str(a), "--apply", stdout=out)
    assert not any(_rows(a).values())
    assert all(_rows(b).values())


@pytest.mark.django_db
@pytest.mark.parametrize("args", [["--apply"], ["--workspace-id", "", "--apply"]])
def test_command_refuses_without_a_workspace(two_workspaces, args):
    with pytest.raises(CommandError):
        call_command("tasks_workspace_boards", *args)
    assert Board.objects.count() == 3


def test_erase_workspace_refuses_an_empty_id():
    with pytest.raises(ValueError):
        erasure.erase_workspace(None)


def _strand(workspace_id, from_workspace):
    """Put another workspace's card into a column of ``workspace_id``."""
    board = services.create_board(name="other", workspace_id=from_workspace)
    card = services.create_task(board=board, title="FOREIGN-TITLE")
    column = Column.objects.filter(board__workspace_id=workspace_id, key="todo").get()
    # ORM write: the services refuse this; older rows may hold it.
    Task.objects.filter(pk=card.pk).update(column=column)
    return card


def _everything_said(exc):
    return str(exc) + repr(exc) + "".join(traceback.format_exception(exc))


@pytest.mark.django_db
@pytest.mark.parametrize("unscoped", [False, True])
def test_foreign_card_blocks_erasure_with_ids_only(
    two_workspaces, protocol, caplog, unscoped
):
    a, b = two_workspaces
    card = _strand(a, None if unscoped else b)
    before = _rows(a)

    with caplog.at_level(logging.DEBUG), pytest.raises(Exception) as caught:
        _request("workspace", a)

    said = _everything_said(caught.value) + caplog.text
    assert str(card.id) in said and str(card.board_id) in said
    assert "ForeignCardsInWorkspace" in said
    assert "FOREIGN-TITLE" not in said
    assert protocol == []
    assert _rows(a) == before


@pytest.mark.django_db
def test_card_stranded_after_the_check_is_reported_with_ids_only(
    two_workspaces, monkeypatch
):
    a, b = two_workspaces
    card = _strand(a, b)
    real = erasure.foreign_cards
    answers = iter([[]])
    monkeypatch.setattr(erasure, "foreign_cards", lambda w: next(answers, None) or real(w))

    with pytest.raises(erasure.ForeignCardsInWorkspace) as caught:
        erasure.erase_workspace(a)

    assert str(card.id) in str(caught.value)
    assert "FOREIGN-TITLE" not in _everything_said(caught.value)
    assert all(_rows(a).values())


def test_blocker_is_not_an_unusable_key():
    assert not issubclass(erasure.ForeignCardsInWorkspace, (TypeError, ValueError))


@pytest.mark.django_db
def test_command_reports_the_blocker_and_deletes_nothing(two_workspaces):
    a, b = two_workspaces
    card = _strand(a, b)
    out = StringIO()

    call_command("tasks_workspace_boards", "--workspace-id", str(a), stdout=out)
    assert "BLOCKED" in out.getvalue() and str(card.id) in out.getvalue()

    # b is clear of blockers and listed first: still nothing is deleted.
    boards = Board.objects.count()
    with pytest.raises(CommandError) as caught:
        call_command("tasks_workspace_boards", "--workspace-id", str(b),
                     "--workspace-id", str(a), "--apply", stdout=out)
    assert str(card.id) in str(caught.value)
    assert Board.objects.count() == boards
    assert "FOREIGN-TITLE" not in out.getvalue() + _everything_said(caught.value)


@pytest.mark.django_db
@pytest.mark.parametrize("bad", ["", "not-a-uuid"])
def test_command_validates_every_id_before_deleting(two_workspaces, bad):
    a, _ = two_workspaces
    with pytest.raises(CommandError):
        call_command("tasks_workspace_boards", "--workspace-id", str(a),
                     "--workspace-id", bad, "--apply")
    assert Board.objects.count() == 3
