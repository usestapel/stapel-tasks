"""Find, and with ``--apply`` delete, the boards of given workspaces.

For workspaces erased before this module claimed the ``workspace`` subject.
Deleting here writes no erasure receipt.
"""
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from stapel_tasks.erasure import (
    ForeignCardsInWorkspace,
    erase_workspace,
    foreign_cards,
)
from stapel_tasks.models import Board, Task


class Command(BaseCommand):
    help = (
        "Without --workspace-id: list the workspaces that hold boards. With it: "
        "report what would be deleted; add --apply to delete."
    )

    def add_arguments(self, parser):
        parser.add_argument("--workspace-id", action="append", default=[], dest="ids")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, ids, apply, **options):
        if apply and not ids:
            raise CommandError("--apply needs at least one --workspace-id")
        if not ids:
            rows = (
                Board.objects.filter(workspace_id__isnull=False)
                .values("workspace_id")
                .annotate(boards=Count("id"))
                .order_by("workspace_id")
            )
            for row in rows:
                self.stdout.write(f"{row['workspace_id']} boards={row['boards']}")
            return
        # Every id, and every blocker, before the first delete.
        workspace_field = Board._meta.get_field("workspace_id")
        for workspace_id in ids:
            try:
                if not workspace_id:
                    raise ValidationError("empty")
                workspace_field.to_python(workspace_id)
            except ValidationError:
                raise CommandError(f"not a workspace id: {workspace_id!r}") from None
        blockers = {w: foreign_cards(w) for w in ids}

        if apply:
            blocked = [f"{w}: {ForeignCardsInWorkspace(c)}" for w, c in blockers.items() if c]
            if blocked:
                raise CommandError("nothing deleted. " + "; ".join(blocked))
            for workspace_id in ids:
                try:
                    counts = erase_workspace(workspace_id)
                except ForeignCardsInWorkspace as exc:
                    raise CommandError(f"{workspace_id}: {exc}") from None
                line = " ".join(f"{k}={v}" for k, v in counts.items())
                self.stdout.write(f"{workspace_id} deleted {line}")
            return

        for workspace_id in ids:
            boards = Board.objects.filter(workspace_id=workspace_id).count()
            cards = Task.objects.filter(board__workspace_id=workspace_id).count()
            self.stdout.write(f"{workspace_id} would delete boards={boards} cards={cards}")
            if blockers[workspace_id]:
                error = ForeignCardsInWorkspace(blockers[workspace_id])
                self.stdout.write(f"{workspace_id} BLOCKED: {error}")
        self.stdout.write("Dry run: nothing deleted. Re-run with --apply.")
