"""Undo and redo for the changes an AI assistant makes over MCP.

Every MCP call that writes runs in the undo session of its endpoint
(:mod:`arabase.mcp.undo.session`) and registers the normal undoable actions. The
``undo`` and ``redo`` tools then replay the latest call as a whole, after checking the
user's permissions, the endpoint's protected fields and whether somebody changed the
same data in the meantime (:mod:`arabase.mcp.undo.guards`).
"""
