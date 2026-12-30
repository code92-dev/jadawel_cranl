from typing import List, Type

from django.db.models import QuerySet

from jadawel.core.mixins import OrderableMixin


def order_objects_with_trash(
    model: Type[OrderableMixin],
    queryset: QuerySet,
    queryset_with_trash: QuerySet,
    new_order: List[int],
) -> List[int]:
    """
    Orders the objects of the queryset, and gives the other objects of
    `queryset_with_trash` (the trashed ones) a place after the same neighbour as
    before. Without this a restored object could share its order with another one.

    :param model: The model of the objects to order.
    :param queryset: The objects that may be ordered.
    :param queryset_with_trash: The same objects plus the trashed ones.
    :param new_order: The ids in the desired order, which can be partial.
    :return: The full order of the objects of the first queryset.
    """

    previous_order = list(
        queryset_with_trash.order_by("order", "id").values_list("id", flat=True)
    )

    full_order = model.order_objects(queryset, new_order)

    if len(previous_order) == len(full_order):
        return full_order

    ordered_ids = set(full_order)
    followers = {None: []}
    neighbour = None
    for object_id in previous_order:
        if object_id in ordered_ids:
            neighbour = object_id
        else:
            followers.setdefault(neighbour, []).append(object_id)

    merged_order = list(followers[None])
    for object_id in full_order:
        merged_order.append(object_id)
        merged_order.extend(followers.get(object_id, []))

    model.order_objects(queryset_with_trash, merged_order)

    return full_order
