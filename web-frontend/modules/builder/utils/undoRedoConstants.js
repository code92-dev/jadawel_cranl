// The different types of undo/redo scopes available for the builder module.
export const BUILDER_ACTION_SCOPES = {
  // The shared page holds the header, the footer and the data sources every page
  // uses. Its changes can be undone from whichever page is open.
  page(pageId, sharedPageId = null) {
    return {
      page: pageId,
      shared_page: sharedPageId,
    }
  },
}
