from pydantic import BaseModel, ConfigDict, Field

from arabase.mcp.undo.exceptions import UNDO_REFUSAL_MESSAGES
from arabase.mcp.undo.service import (
    ReplayResult,
    describe_action,
    redo_last_change,
    undo_last_change,
)
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.registries import MCPTool


class UndoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skip: int = Field(
        0,
        ge=0,
        le=50,
        description=(
            "How many of the latest changes to leave in place, to undo the one before "
            "them. You can't undo what is skipped any more, only the user can, in the "
            "settings. Only use it when the user wants to keep those changes."
        ),
    )


class RedoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _to_answer(result: ReplayResult) -> dict:
    answer = {
        "status": result.status,
        "changes": [describe_action(action) for action in result.actions],
    }
    if result.refusal is not None:
        answer["reason"] = result.refusal.value
        answer["message"] = (
            f"Nothing was changed. {UNDO_REFUSAL_MESSAGES[result.refusal]}"
        )
    return answer


class UndoMcpTool(MCPTool):
    """
    Undo the latest change made through this connection. Everything one tool call
    changed is undone together. Call it again for the change before it. Changes the
    user made in Jadawel, or that came through another connection, are never undone,
    but every chat that uses this connection shares its changes, so the latest one can
    come from another chat. The answer names what was undone. With status 'refused'
    nothing was changed and 'reason' and 'message' say why, for example because
    somebody has worked on the same data since: tell the user instead of forcing it.
    Changes can be undone for a limited time, by default two hours. After that the
    status is 'nothing_to_undo', and deleted items can still be restored by the user
    from the trash.
    """

    type = "undo"
    input_schema = UndoInput

    def _sync_call(self, endpoint: MCPEndpoint, args: UndoInput) -> dict:
        return _to_answer(undo_last_change(endpoint, skip=args.skip))


class RedoMcpTool(MCPTool):
    """
    Redo the change that was undone last with 'undo'. Nothing can be redone once
    another change was made through this connection after the undo. What the user undid
    in Jadawel stays undone. The answer has the same shape as the one of 'undo'.
    """

    type = "redo"
    input_schema = RedoInput

    def _sync_call(self, endpoint: MCPEndpoint, args: RedoInput) -> dict:
        return _to_answer(redo_last_change(endpoint))
