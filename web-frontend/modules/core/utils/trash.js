// The registered types whose name is shown for something in the trash that has no name
// of its own. The backend names these `<type> (<id>)`.
const TYPE_NAMES = {
  builder_element: { namespace: 'element', property: 'name' },
  builder_workflow_action: { namespace: 'workflowAction', property: 'label' },
}

/**
 * Returns the name of a trash entry, with the technical type of a page element or
 * action replaced by the name the user knows it by, in their language.
 */
export function getTrashEntryName(registry, trashEntry) {
  const names = TYPE_NAMES[trashEntry.trash_item_type]
  const match = names && /^(\w+) \((\d+)\)$/.exec(trashEntry.name)
  if (!match || !registry.exists(names.namespace, match[1])) {
    return trashEntry.name
  }
  const type = registry.get(names.namespace, match[1])
  return `${type[names.property]} (${match[2]})`
}
