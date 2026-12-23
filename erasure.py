"""What stapel-tasks erases when a subject is erased.

``account`` anonymizes: cards are shared team work, so authorship is de-linked,
comment bodies are scrubbed and assignments dropped. ``workspace`` deletes the
workspace's boards with everything on them.
"""
from __future__ import annotations

from django.db import transaction
from django.db.models import ProtectedError

#: Name in ``STAPEL_GDPR["DATA_OWNERS"]``; same as the provider's ``section``.
OWNER = "tasks"

SUBJECT_TYPES = ("account", "workspace")


class ForeignCardsInWorkspace(Exception):
    """Cards of other workspaces sit in this workspace's columns.

    Carries ids only: the text reaches logs and the outbox ``last_error``. Not a
    ``ValueError``: core drops those as an unusable key and never retries.
    """

    def __init__(self, cards: list):
        self.cards = cards  # [(card_id, board_id)]
        shown = ", ".join(f"card={c} board={b}" for c, b in cards[:20])
        more = f" and {len(cards) - 20} more" if len(cards) > 20 else ""
        super().__init__(f"{len(cards)} card(s) block the erasure: {shown}{more}")


def foreign_cards(workspace_id) -> list:
    """``(card_id, board_id)`` of cards from elsewhere in this workspace's columns."""
    from .models import Task

    return list(
        Task.objects.filter(column__board__workspace_id=workspace_id)
        .exclude(board__workspace_id=workspace_id)
        .order_by("id")
        .values_list("id", "board_id")
    )


def erase_subject(subject_type: str, subject_key, workspace_id=None) -> dict | None:
    """``register_gdpr_owner`` entry point. ``None`` means "nothing of mine".

    ``workspace_id`` is ignored: an account is erased in every workspace.
    """
    if subject_type not in SUBJECT_TYPES:
        return None
    key = subject_key.strip() if isinstance(subject_key, str) else subject_key
    if key is None or key == "":
        return None
    if subject_type == "workspace":
        return erase_workspace(key)
    return erase_account(key)


def erase_account(user_id) -> dict:
    from django.contrib.auth import get_user_model

    from .models import Task, TaskComment

    with transaction.atomic():
        cards = Task.objects.filter(creator_id=user_id).update(creator=None)
        comments = TaskComment.objects.filter(author_id=user_id).update(
            author=None, body=""
        )
        assignments = 0
        user = get_user_model().objects.filter(pk=user_id).first()
        if user is not None:
            for task in Task.objects.filter(assignees__pk=user_id):
                task.assignees.remove(user)
                assignments += 1
    return {
        "cards_anonymized": cards,
        "comments_anonymized": comments,
        "assignments_removed": assignments,
    }


def erase_workspace(workspace_id) -> dict:
    """Hard-delete a workspace's boards, archived ones included.

    Raises :class:`ForeignCardsInWorkspace`, deleting nothing.
    """
    from .models import Board, Task

    # An empty id must never select the un-scoped (NULL) boards.
    if not workspace_id:
        raise ValueError("erase_workspace() needs a workspace id")
    try:
        with transaction.atomic():
            blockers = foreign_cards(workspace_id)
            if blockers:
                raise ForeignCardsInWorkspace(blockers)
            # Cards first: Task.column is PROTECT, so a board with cards cannot go.
            _, from_cards = Task.objects.filter(
                board__workspace_id=workspace_id
            ).delete()
            _, from_boards = Board.objects.filter(workspace_id=workspace_id).delete()
    except ProtectedError:
        # A card moved in after the check. ProtectedError's text holds titles.
        raise ForeignCardsInWorkspace(foreign_cards(workspace_id)) from None
    return {
        "boards": from_boards.get("stapel_tasks.Board", 0),
        "columns": from_boards.get("stapel_tasks.Column", 0),
        "cards": from_cards.get("stapel_tasks.Task", 0),
        "checklist_items": from_cards.get("stapel_tasks.ChecklistItem", 0),
        "comments": from_cards.get("stapel_tasks.TaskComment", 0),
    }


__all__ = [
    "OWNER",
    "SUBJECT_TYPES",
    "ForeignCardsInWorkspace",
    "erase_account",
    "erase_subject",
    "erase_workspace",
    "foreign_cards",
]
