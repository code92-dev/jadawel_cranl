"""Ready first screens an assistant can start an app from.

Each is a whole page on the kit, for one kind of work, with the tables it needs in
``looks.json``. ``web-frontend/test/unit/arabase/kit/looks.spec.js`` runs every one of
them in both languages, so they cannot drift away from the kit.
"""

import json
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).parent


@lru_cache
def _read(name: str) -> str:
    return (FOLDER / name).read_text(encoding="utf-8")


def look_names() -> list[str]:
    return list(json.loads(_read("looks.json")))


def get_look(name: str) -> dict:
    """The tables, the page and the request of one ready screen."""

    look = json.loads(_read("looks.json"))[name]
    return {
        "name": name,
        "suits": look["when"],
        "how": (
            "Make tables like these with names and choices in the user's language, "
            "or use the ones they have. Then change the page to those exact names, "
            "and keep what makes it work: one sentence as the title, the main piece, "
            "one next step, undo. In the page, what a person reads is inside tr(); "
            "every other quoted name is a table key, a field or a choice."
        ),
        "tables": look["tables"],
        "app": {
            "kit": True,
            "tables": [
                {"key": table["key"], "table_id": None, "rights": table["rights"]}
                for table in look["tables"]
            ],
            "screens": look["screens"],
        },
        "html": _read(f"{name}.html"),
    }
