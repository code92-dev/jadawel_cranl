| File | Change | Reason |
|------|--------|--------|
| `backend/src/jadawel/core/mcp/registries.py` | `add_mcp_call_note()`, and `MCPTool.call` returns each note as an extra text after the result | A tool's answer has to say when its change can't be undone, without changing the JSON that clients already read (docs/MCP_SIGN_IN.md, "Undoing what an app did") |
| `backend/src/jadawel/contrib/database/rows/actions.py` | `DeleteRowsActionType.do` leaves the cell values out of its params for an MCP call on a table with protected fields | They would stay readable in the undo history. The undo restores the rows from the trash |
| `backend/tests/jadawel/contrib/database/mcp/test_mcp_table_tools.py` | `undo` and `redo` in the list of offered tools | The two new tools |
