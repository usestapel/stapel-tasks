"""MEMBERSHIP_VALIDATOR — who may be put on a card.

The seam is a callable ``(user_ids, workspace_id) -> iterable of allowed ids``
named by dotted path in ``STAPEL_TASKS["MEMBERSHIP_VALIDATOR"]``. ``user_ids``
is a list of canonical string ids, ``workspace_id`` the board's scope as a
string or ``None``. The callable returns the subset that may be assigned.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError


class InvalidAssignees(ValueError):
    """Some of the requested ids may not be assigned on this board."""

    def __init__(self, user_ids):
        self.user_ids = sorted(user_ids)
        super().__init__(f"ids not assignable: {', '.join(self.user_ids)}")


def existing_users(user_ids, workspace_id):
    """Default validator: every existing user is assignable."""
    return get_user_model().objects.filter(pk__in=user_ids).values_list("pk", flat=True)


def _canonical(raw) -> str | None:
    """``raw`` as the user primary key spells it, or ``None`` if it cannot."""
    try:
        value = get_user_model()._meta.pk.to_python(raw)
    except (ValidationError, ValueError, TypeError):
        return None
    return None if value is None else str(value)


def canonical_user_ids(user_ids) -> set[str]:
    """Canonical string form of each id.

    Raises :class:`InvalidAssignees` for values that cannot be a user id.
    """
    canonical, malformed = set(), set()
    for raw in user_ids or []:
        value = _canonical(raw)
        if value is None:
            malformed.add(str(raw))
        else:
            canonical.add(value)
    if malformed:
        raise InvalidAssignees(malformed)
    return canonical


def check_assignable(user_ids: set[str], workspace_id) -> None:
    """Raise :class:`InvalidAssignees` unless every id is an existing user that
    the validator allows."""
    from .conf import tasks_settings

    if not user_ids:
        return
    scope = str(workspace_id) if workspace_id else None
    answer = tasks_settings.MEMBERSHIP_VALIDATOR(sorted(user_ids), scope)
    allowed = user_ids & {_canonical(u) for u in answer}
    # An assignment is a foreign key: an allowed id still needs its user row.
    assignable = {str(u) for u in existing_users(sorted(allowed), scope)}
    refused = user_ids - assignable
    if refused:
        raise InvalidAssignees(refused)
