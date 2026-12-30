import {
  PreviousNodeDataProviderType,
  CurrentIterationDataProviderType,
  CurrentNodeDataProviderType,
} from '@jadawel/modules/automation/dataProviderTypes'

/**
 * A list of all the data providers that can be used to configure automation nodes.
 *
 * @type {String[]}
 */
export const DATA_PROVIDERS_ALLOWED_NODE_ACTIONS = [
  CurrentIterationDataProviderType.getType(),
  PreviousNodeDataProviderType.getType(),
]

/**
 * The data providers of the retry condition of a node, the only formula that can read
 * the result of its own node.
 *
 * @type {String[]}
 */
export const DATA_PROVIDERS_ALLOWED_RETRY_CONDITION = [
  CurrentNodeDataProviderType.getType(),
  ...DATA_PROVIDERS_ALLOWED_NODE_ACTIONS,
]

/** What happens when a node fails, see `AutomationNodeOnFailure` in the backend. */
export const NODE_ON_FAILURE = {
  STOP: 'stop',
  RETRY: 'retry',
}

/** The limits of the number of retries of a node, as the backend enforces them. */
export const NODE_RETRIES = {
  MIN: 1,
  MAX: 5,
}
