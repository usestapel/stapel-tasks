"""PATCH tells an explicit null from an absent field."""
import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework import serializers

from stapel_tasks import services
from stapel_tasks.serializers import TaskUpdateRequestSerializer
from stapel_tasks.views import TaskDetailView


@pytest.fixture
def card(db):
    board = services.create_board(name="Team", preset="simple")
    return services.create_task(
        board=board,
        title="Card",
        description="Text",
        priority=3,
        due_at=timezone.now(),
    )


def _patch(client, card, body):
    resp = client.patch(
        reverse("tasks-task-detail", args=[card.id]), body, format="json"
    )
    assert resp.status_code == 200, resp.data
    card.refresh_from_db()
    return resp


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["priority", "due_at"])
def test_null_clears_the_field(auth_client, card, captured_events, name):
    resp = _patch(auth_client, card, {name: None})

    assert resp.data[name] is None
    assert getattr(card, name) is None
    updated = [e for e in captured_events if e.event_type == "issue.updated"]
    assert [e.payload["changed_fields"] for e in updated] == [[name]]


@pytest.mark.django_db
def test_absent_fields_are_left_alone(auth_client, card):
    due_at = card.due_at

    _patch(auth_client, card, {"title": "Renamed"})

    assert (card.title, card.priority, card.due_at) == ("Renamed", 3, due_at)


class ExcludedPriority(TaskUpdateRequestSerializer):
    class Meta(TaskUpdateRequestSerializer.Meta):
        exclude = ("priority",)


class ReadOnlyPriority(TaskUpdateRequestSerializer):
    class Meta(TaskUpdateRequestSerializer.Meta):
        read_only_fields = ("priority",)


class CamelDueAt(TaskUpdateRequestSerializer):
    dueAt = serializers.DateTimeField(source="due_at", required=False, allow_null=True)

    class Meta(TaskUpdateRequestSerializer.Meta):
        exclude = ("due_at",)


@pytest.mark.django_db
@pytest.mark.parametrize("host_serializer", [ExcludedPriority, ReadOnlyPriority])
def test_a_field_the_serializer_does_not_accept_is_left_alone(
    auth_client, card, monkeypatch, host_serializer
):
    monkeypatch.setattr(TaskDetailView, "request_serializer_class", host_serializer)

    _patch(auth_client, card, {"priority": 5})

    assert card.priority == 3


@pytest.mark.django_db
def test_null_clears_through_a_renamed_field(auth_client, card, monkeypatch):
    monkeypatch.setattr(TaskDetailView, "request_serializer_class", CamelDueAt)

    _patch(auth_client, card, {"dueAt": None})

    assert card.due_at is None


@pytest.mark.django_db
def test_null_for_a_required_column_is_ignored(auth_client, card):
    _patch(auth_client, card, {"title": None, "description": None})

    assert (card.title, card.description) == ("Card", "Text")
