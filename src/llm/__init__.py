"""One module per model provider. Each has a Chat class with the same shape,
so the agent loop in src/agent.py does not care which provider runs:

    chat = Chat(model, system, tools, history, message)
    text, calls = chat.step(allow_tools)   # one model turn
    chat.add_results([(call, result), ...]) # tool results for the next turn
    chat.revise(answer, note)                # a note on the last answer, for another try

`tools` is a list of (name, description, properties); `history` is a list of
{"role": "user" | "assistant", "content": str}.
"""

from dataclasses import dataclass


@dataclass
class Call:
    """A tool call the model asked for."""
    id: str
    name: str
    args: dict
