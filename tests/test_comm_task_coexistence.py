"""stapel_tasks installed next to core's comm-Task store.

The ``task.*`` actions are core's: this module declares nothing there, and a
comm Task runs to DONE with the module installed.
"""
import pytest
from django.apps import apps
from django.conf import settings as django_settings
from django.db import connection

from stapel_core.comm import action_registry
from stapel_core.comm import tasks as comm_tasks

KIND = "tests.coexistence.echo"


@pytest.fixture
def taskstore(transactional_db, settings):
    """Core's taskstore and outbox, with the default (outbox) delivery."""
    subscribers = {k: list(v) for k, v in action_registry._subscribers.items()}
    settings.STAPEL_COMM = {**django_settings.STAPEL_COMM, "OUTBOX_ENABLED": True}
    settings.INSTALLED_APPS = [
        *django_settings.INSTALLED_APPS,
        "stapel_core.django.outbox",
        "stapel_core.django.taskstore",
    ]

    from stapel_core.django.outbox.models import OutboxEvent
    from stapel_core.django.taskstore.models import TaskRecord

    models = [OutboxEvent, TaskRecord]
    with connection.schema_editor() as editor:
        for model in models:
            editor.create_model(model)
    comm_tasks.register_task(KIND, lambda payload: {"echo": payload["n"]})
    try:
        yield TaskRecord
    finally:
        comm_tasks._handlers.pop(KIND, None)
        action_registry._subscribers.clear()
        action_registry._subscribers.update(subscribers)
        with connection.schema_editor() as editor:
            for model in models:
                editor.delete_model(model)


def test_no_schema_of_this_module_is_under_the_task_namespace():
    owned = {
        name
        for name, owners in action_registry.emit_declarations().items()
        if "stapel_tasks" in owners
    }
    assert "issue.completed" in owned  # the autoload saw this module's schemas
    assert not {name for name in owned if name.startswith("task.")}


def test_comm_task_reaches_done(taskstore):
    assert apps.is_installed("stapel_tasks")

    task_id = comm_tasks.start(KIND, {"n": 1})

    record = taskstore.objects.get(pk=task_id)
    assert record.state == taskstore.DONE
    assert record.result == {"echo": 1}
