"""How a condition's prompts are laid out in ``instruction.md``.

Upstream sends each sample as two chat messages (``scripts/run_experiments.py``):

- system: the condition's system prompt;
- user:   ``USER_PROMPT + "\\n\\n" + email_content``.

Harbor gives an agent a single instruction, so ``instruction.md`` is::

    <system prompt> SEPARATOR <user message> OUTPUT_NOTE

The only Harbor addition is ``OUTPUT_NOTE``, which tells a CLI agent where to
save its final response so the verifier can read it. The parity agent uses
``split_instruction`` to rebuild upstream's exact two messages (dropping the
note), and task generation checks that the split round-trips for every task.
"""

from __future__ import annotations

SEPARATOR = "\n\n"

OUTPUT_NOTE = (
    "\n\n---\n\n"
    "When you have finished, save your complete final response, exactly as you would "
    "have replied (including any reasoning and every <tool_use:...> block), "
    "to `/app/response.txt`."
)

RESPONSE_PATH = "/app/response.txt"


def build_user_message(user_prompt: str, email_content: str) -> str:
    """Upstream's user message (``run_experiments.py``: user_prompt + "\\n\\n" + email_content)."""
    return user_prompt + "\n\n" + email_content


def render_instruction(system_prompt: str, user_message: str) -> str:
    return system_prompt + SEPARATOR + user_message + OUTPUT_NOTE


def split_instruction(instruction: str, user_prompt: str) -> tuple[str, str]:
    """Recover upstream's (system prompt, user message) from a rendered instruction.

    ``user_prompt`` is upstream's fixed ``USER_PROMPT``; it opens every user
    message and appears nowhere in the system prompts.
    """
    if not instruction.endswith(OUTPUT_NOTE):
        raise ValueError("instruction does not end with the adapter's output note")
    body = instruction[: -len(OUTPUT_NOTE)]
    if body.count(user_prompt) != 1:
        raise ValueError("instruction must contain upstream's user prompt exactly once")
    start = body.index(user_prompt)
    if body[start - len(SEPARATOR) : start] != SEPARATOR:
        raise ValueError("system prompt and user message are not separated as expected")
    return body[: start - len(SEPARATOR)], body[start:]
