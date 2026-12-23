"""MEMBERSHIP_VALIDATOR: who may be assigned to a card."""
import uuid

import pytest
from django.urls import reverse

from stapel_tasks import services
from stapel_tasks.checks import check_membership_validator
from stapel_tasks.errors import ERR_400_INVALID_ASSIGNEES
from stapel_tasks.membership import InvalidAssignees
from stapel_tasks.models import Task

WORKSPACE = uuid.uuid4()
calls = []
allowed = set()


def everyone_asked(user_ids, workspace_id):
    """Members by the host's book, whether or not they have a row here."""
    return list(user_ids)


def shouting(user_ids, workspace_id):
    return [u.upper() for u in user_ids] + [None, "not-an-id"]


def only_listed(user_ids, workspace_id):
    calls.append((list(user_ids), workspace_id))
    return [u for u in user_ids if u in allowed]


@pytest.fixture
def custom_validator(settings):
    settings.STAPEL_TASKS = {"MEMBERSHIP_VALIDATOR": f"{__name__}.only_listed"}
    calls.clear()
    allowed.clear()


@pytest.fixture
def board(db):
    return services.create_board(name="Team", preset="simple", workspace_id=WORKSPACE)


@pytest.fixture
def card(board):
    return services.create_task(board=board, title="Card")


def _ids(card):
    return {str(pk) for pk in card.assignees.values_list("pk", flat=True)}


def _assign(client, card, ids):
    return client.post(
        reverse("tasks-task-assign", args=[card.id]),
        {"assignee_ids": ids},
        format="json",
    )


def _create(client, board, ids):
    return client.post(
        reverse("tasks-tasks", args=[board.id]),
        {"title": "New", "assignee_ids": ids},
        format="json",
    )


def _assert_refused(resp):
    assert resp.status_code == 400, resp.data
    assert ERR_400_INVALID_ASSIGNEES in str(resp.data)


@pytest.mark.django_db
class TestDefaultValidator:
    def test_existing_user_is_assigned(self, auth_client, card, other_user):
        resp = _assign(auth_client, card, [str(other_user.pk)])

        assert resp.status_code == 200
        assert _ids(card) == {str(other_user.pk)}

    @pytest.mark.parametrize("bad", [str(uuid.uuid4()), "not-an-id"])
    def test_unknown_id_is_refused(self, auth_client, card, user, captured_events, bad):
        _assert_refused(_assign(auth_client, card, [str(user.pk), bad]))

        assert _ids(card) == set()
        assert not [e for e in captured_events if e.event_type == "issue.assigned"]

    def test_unknown_id_on_create_writes_no_card(self, auth_client, board):
        _assert_refused(_create(auth_client, board, [str(uuid.uuid4())]))

        assert not Task.objects.filter(board=board).exists()

    def test_one_user_spelled_twice_stays_assigned(self, card, user):
        services.set_assignees(card, [user.pk])
        services.set_assignees(card, [str(user.pk).upper()])

        assert _ids(card) == {str(user.pk)}


@pytest.mark.django_db
class TestCustomValidator:
    def test_it_receives_the_ids_and_the_workspace(
        self, custom_validator, card, user
    ):
        allowed.add(str(user.pk))

        services.set_assignees(card, [user.pk])

        assert calls == [([str(user.pk)], str(WORKSPACE))]
        assert _ids(card) == {str(user.pk)}

    def test_rest_assign_is_refused(self, custom_validator, auth_client, card, user):
        _assert_refused(_assign(auth_client, card, [str(user.pk)]))

        assert _ids(card) == set()

    def test_rest_create_is_refused(self, custom_validator, auth_client, board, user):
        _assert_refused(_create(auth_client, board, [str(user.pk)]))

        assert not Task.objects.filter(board=board).exists()

    @pytest.mark.parametrize("call", ["create", "upsert", "set"])
    def test_service_paths_are_refused(
        self, custom_validator, board, card, user, call
    ):
        paths = {
            "create": lambda: services.create_task(
                board=board, title="New", assignee_ids=[user.pk]
            ),
            "upsert": lambda: services.upsert_task_by_origin(
                board=board,
                origin_type="external",
                origin_ref="1",
                title="New",
                assignee_ids=[user.pk],
            ),
            "set": lambda: services.set_assignees(card, [user.pk]),
        }

        with pytest.raises(InvalidAssignees) as refused:
            paths[call]()

        assert refused.value.user_ids == [str(user.pk)]
        assert list(Task.objects.filter(board=board)) == [card]
        assert _ids(card) == set()

    def test_only_added_ids_are_asked_about(
        self, custom_validator, card, user, other_user
    ):
        allowed.add(str(user.pk))
        services.set_assignees(card, [user.pk])
        allowed.clear()
        allowed.add(str(other_user.pk))
        calls.clear()

        services.set_assignees(card, [user.pk, other_user.pk])
        services.set_assignees(card, [])

        assert calls == [([str(other_user.pk)], str(WORKSPACE))]
        assert _ids(card) == set()


@pytest.mark.django_db
class TestValidatorAnswer:
    @pytest.fixture
    def members_without_rows(self, settings):
        settings.STAPEL_TASKS = {
            "MEMBERSHIP_VALIDATOR": f"{__name__}.everyone_asked"
        }

    def test_assigning_a_member_without_a_user_row_is_refused(
        self, members_without_rows, auth_client, card
    ):
        _assert_refused(_assign(auth_client, card, [str(uuid.uuid4())]))

        assert _ids(card) == set()

    def test_creating_with_a_member_without_a_user_row_writes_no_card(
        self, members_without_rows, auth_client, board
    ):
        _assert_refused(_create(auth_client, board, [str(uuid.uuid4())]))

        assert not Task.objects.filter(board=board).exists()

    def test_the_answer_is_canonicalized(self, settings, card, user):
        settings.STAPEL_TASKS = {"MEMBERSHIP_VALIDATOR": f"{__name__}.shouting"}

        services.set_assignees(card, [user.pk])

        assert _ids(card) == {str(user.pk)}

    def test_none_is_not_a_user_id(self, card):
        with pytest.raises(InvalidAssignees):
            services.set_assignees(card, [None])


class TestMembershipCheck:
    def test_default_passes(self):
        assert check_membership_validator(None) == []

    @pytest.mark.parametrize(
        "path, error_id",
        [("nope.missing", "stapel_tasks.E008"),
         ("stapel_tasks.errors.ERR_403_FORBIDDEN", "stapel_tasks.E009")],
    )
    def test_bad_validator_errors(self, settings, path, error_id):
        settings.STAPEL_TASKS = {"MEMBERSHIP_VALIDATOR": path}

        assert [m.id for m in check_membership_validator(None)] == [error_id]
