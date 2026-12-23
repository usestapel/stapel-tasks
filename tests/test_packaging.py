"""Nothing under the ``task.`` namespace can reach a built package."""
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_no_task_schema_in_the_source_tree_or_build_output():
    # An in-tree build packs whatever a previous one left in build/.
    emits = [REPO / "schemas" / "emits", *REPO.glob("build/**/schemas/emits")]

    assert list(emits[0].glob("issue.*.json"))  # the subject is where we look
    assert not [p for d in emits for p in d.glob("task.*.json")]
