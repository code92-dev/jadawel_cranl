"""Empties the builder trash before going back to an image that doesn't know it.

Pages, elements, data sources, workflow actions and integrations did not go to the
trash before. An older image shows the trashed ones again, publishes them, and its
clean-up of the trash stops at the first entry of a type it doesn't know. So this runs
with the new image, just before the older one is deployed.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from jadawel.core.models import TrashEntry
from jadawel.core.trash.handler import TrashHandler
from jadawel.core.trash.registries import trash_item_type_registry

# Parents first: what is inside them goes along.
TRASH_ITEM_TYPES = [
    "builder_page",
    "builder_element",
    "builder_workflow_action",
    "builder_data_source",
    "integration",
]


class Command(BaseCommand):
    help = (
        "Permanently deletes the trashed pages, elements, data sources, workflow "
        "actions and integrations, with their trash entries. Run it just before going "
        "back to an image from before these had a trash."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Really delete. Without it only the numbers are shown.",
        )

    def handle(self, *args, **options):
        entries = {
            name: TrashEntry.objects.filter(trash_item_type=name).count()
            for name in TRASH_ITEM_TYPES
        }
        items = {name: self._get_trashed(name).count() for name in TRASH_ITEM_TYPES}

        if options["yes"]:
            for name in TRASH_ITEM_TYPES:
                self._delete(name)

        self.stdout.write(
            "Permanently deleted:" if options["yes"] else "Would permanently delete:"
        )
        for name in TRASH_ITEM_TYPES:
            self.stdout.write(
                f"  {name}: {entries[name]} trash entries, {items[name]} trashed items"
            )
        if not options["yes"]:
            self.stdout.write("Nothing was deleted. Run it again with --yes to do so.")

    def _get_trashed(self, name):
        model = trash_item_type_registry.get(name).model_class
        return model.objects_and_trash.filter(trashed=True)

    def _delete(self, name):
        # One at a time, because deleting one can take others along.
        while entry := TrashEntry.objects.filter(trash_item_type=name).first():
            with transaction.atomic():
                TrashHandler.try_perm_delete_trash_entry(entry)
                entry.delete()

        # Children that went to the trash with their parent have no entry.
        while item := self._get_trashed(name).first():
            with transaction.atomic():
                TrashHandler.permanently_delete(item)
