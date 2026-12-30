/**
 * What an assistant connected over MCP may do, as the API lists it: tools with a
 * `name`, `title`, `group`, `read_only` and `destructive`, sorted by group.
 */

/**
 * The tools in their groups, in the order the API lists them.
 */
export function groupTools(tools) {
  const groups = new Map()
  for (const tool of tools) {
    if (!groups.has(tool.group)) groups.set(tool.group, [])
    groups.get(tool.group).push(tool)
  }
  return Array.from(groups, ([type, groupTools]) => ({
    type,
    tools: groupTools,
  }))
}

/** The tools somebody can give: in a workspace they only view, those that read. */
export function toolsToGive(tools, readOnly) {
  return readOnly ? tools.filter((tool) => tool.read_only) : tools
}

/** What a new connection starts with, so that changing data is opt-in. */
export function readOnlyToolNames(tools) {
  return tools.filter((tool) => tool.read_only).map((tool) => tool.name)
}

/** The names in `allowed` that can still be given, in the listed order. */
export function allowedToolNames(tools, allowed) {
  const names = new Set(allowed)
  return tools.map((tool) => tool.name).filter((name) => names.has(name))
}
