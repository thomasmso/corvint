"""
The integration agent's one write: replace text that occurs exactly once in a repository file.
"""

from __future__ import annotations

from agents import RunContextWrapper, function_tool
from pydantic import BaseModel

from adtech_agents.tools.code_search import read_text, resolve_repo_file
from adtech_agents.tools.common import AuditContext, ToolError, tool_error

MAX_EDIT_CHARS = 4_000


class Edit(BaseModel):
    path: str
    line: int
    """
    The line where the replaced text started.
    """


@function_tool(name_override="replace_text", failure_error_function=tool_error)
def replace_text_tool(
    ctx: RunContextWrapper[AuditContext], path: str, old_text: str, new_text: str
) -> str:
    """
    Replace text in a repository file. old_text must occur exactly once in the file, copied
    exactly from read_file_lines output (without the line-number prefixes), whitespace included.

    Args:
        path: Repository-relative path, e.g. "android/src/main/java/com/example/Ads.java".
        old_text: The exact text to replace; include enough lines to make it unique.
        new_text: What replaces it; "" deletes it.
    """
    return replace_text(path, old_text, new_text, ctx.context).model_dump_json()


def replace_text(path: str, old_text: str, new_text: str, context: AuditContext) -> Edit:
    if not old_text:
        raise ToolError("old_text must not be empty")
    if len(old_text) > MAX_EDIT_CHARS or len(new_text) > MAX_EDIT_CHARS:
        raise ToolError(f"an edit replaces at most {MAX_EDIT_CHARS} characters")
    file = resolve_repo_file(path, context.repo_root)
    text = read_text(file)
    if text is None:
        raise ToolError(f"{path} is not a text file")
    count = text.count(old_text)
    if count != 1:
        found = "does not occur" if count == 0 else f"occurs {count} times"
        raise ToolError(f"old_text {found} in {path}; copy it exactly and make it unique")
    start = text.index(old_text)
    file.write_text(text[:start] + new_text + text[start + len(old_text) :], encoding="utf-8")
    return Edit(path=path, line=text.count("\n", 0, start) + 1)
