from __future__ import annotations

import shutil
import textwrap
from typing import Callable

from prompt_toolkit import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, Window, FormattedTextControl
from prompt_toolkit.layout.containers import HSplit
from prompt_toolkit.shortcuts import PromptSession
from prompt_toolkit.styles import Style
from rich.console import Console

from .models import Conversation, Message, ConversationType

console = Console()


def select_conversation(
    title: str,
    conversations: list[Conversation],
    render_item: Callable[[Conversation, bool], list[tuple[str, str, str]]] | None = None,
) -> Conversation | None:
    if not conversations:
        console.print("[yellow]No conversations found.[/]")
        return None

    width = shutil.get_terminal_size().columns
    term_height = shutil.get_terminal_size().lines

    ITEM_HEIGHT = 3  # name + preview + blank lines per conversation
    HEADER_HEIGHT = 4  # title + blank + separator + blank
    FOOTER_HEIGHT = 2  # blank + instructions
    max_visible = max(3, (term_height - HEADER_HEIGHT - FOOTER_HEIGHT) // ITEM_HEIGHT)

    selected_index = [0]
    scroll_offset = [0]

    def make_fragments(selected: int, offset: int):
        end = min(offset + max_visible, len(conversations))
        lines: list[tuple[str, str]] = [
            ("", f"\n  {title}\n"),
            ("", "─" * min(width, 60) + "\n"),
        ]
        for i in range(offset, end):
            conv = conversations[i]
            prefix = " ▸" if i == selected else "  "
            style = "class:selected bold" if i == selected else ""
            lines.append((style, f"{prefix} {conv.name}\n"))
            if conv.last_message:
                preview = f"{conv.last_message.sender_name}: {conv.last_message.body[:width - 10]}"
                lines.append((style or "", f"     {preview}\n"))
            lines.append(("", "\n"))
        lines.append(("", "\n"))
        lines.append(("italic", f"  \u2191\u2193/j/k navigate \xb7 Enter select \xb7 q quit\n"))
        return lines

    kb = KeyBindings()

    def _adjust_scroll() -> None:
        idx = selected_index[0]
        if idx < scroll_offset[0]:
            scroll_offset[0] = idx
        elif idx >= scroll_offset[0] + max_visible:
            scroll_offset[0] = idx - max_visible + 1

    @kb.add("up")
    @kb.add("k")
    def _(event):
        selected_index[0] = (selected_index[0] - 1) % len(conversations)
        _adjust_scroll()

    @kb.add("down")
    @kb.add("j")
    def _(event):
        selected_index[0] = (selected_index[0] + 1) % len(conversations)
        _adjust_scroll()

    @kb.add("enter")
    def _(event):
        event.app.exit(result=conversations[selected_index[0]])

    @kb.add("q")
    @kb.add("escape")
    def _(event):
        event.app.exit(result=None)

    def get_formatted_text():
        return make_fragments(selected_index[0], scroll_offset[0])

    app = Application(
        layout=Layout(
            HSplit([
                Window(FormattedTextControl(get_formatted_text), dont_extend_height=True),
            ])
        ),
        key_bindings=kb,
        full_screen=False,
        mouse_support=True,
    )

    return app.run()


def _message_lines(messages: list[Message], width: int) -> list[tuple[str, str]]:
    """Flatten messages into a list of (style, text) lines with wrapping."""
    lines: list[tuple[str, str]] = []
    wrap_width = max(20, width - 6)

    for msg in messages:
        sender_style = "class:from-user" if msg.is_from_user else ""
        lines.append((sender_style, f"  {msg.sender_name}"))
        for line in msg.body.splitlines():
            if not line:
                lines.append(("", ""))
            else:
                for subline in textwrap.wrap(line, width=wrap_width) or [""]:
                    lines.append(("", f"    {subline}"))
        lines.append(("", ""))
    return lines


def view_messages(
    conversation: Conversation,
    messages: list[Message],
    prompt_reply: bool = False,
) -> str | None:
    """Scrollable message view. Returns reply text or None."""
    width = shutil.get_terminal_size().columns
    term_height = shutil.get_terminal_size().lines
    header_lines = 3
    footer_lines = 2
    max_visible = max(5, term_height - header_lines - footer_lines)

    def get_lines():
        return _message_lines(messages, width) or [("", "  No messages yet.")]

    raw_lines = get_lines()

    if not prompt_reply:
        console.print()
        for _, text in raw_lines:
            console.print(text)
        return None

    scroll_offset = [0]

    def make_fragments(offset: int):
        end = min(offset + max_visible, len(raw_lines))
        fragments: list[tuple[str, str]] = [
            ("", f"\n  {conversation.name}\n"),
            ("", "─" * min(width, 60) + "\n"),
        ]
        for i in range(offset, end):
            style, text = raw_lines[i]
            fragments.append((style, text + "\n"))
        fragments.append(("", "\n"))
        fragments.append(("italic", "  \u2191\u2193/j/k scroll \xb7 r reply \xb7 q quit\n"))
        return fragments

    kb = KeyBindings()

    @kb.add("up")
    @kb.add("k")
    def _(event):
        scroll_offset[0] = max(0, scroll_offset[0] - 1)

    @kb.add("down")
    @kb.add("j")
    def _(event):
        scroll_offset[0] = min(len(raw_lines) - 1, scroll_offset[0] + 1)

    @kb.add("r")
    def _(event):
        event.app.exit(result="__reply__")

    @kb.add("q")
    @kb.add("escape")
    def _(event):
        event.app.exit(result=None)

    def get_formatted_text():
        return make_fragments(scroll_offset[0])

    app = Application(
        layout=Layout(
            HSplit([
                Window(FormattedTextControl(get_formatted_text), dont_extend_height=True),
            ])
        ),
        key_bindings=kb,
        full_screen=False,
        mouse_support=True,
        style=Style([("from-user", "bold cyan")]),
    )

    result = app.run()
    if result != "__reply__":
        return None

    session = PromptSession()
    try:
        text = session.prompt("> ")
        return text.strip() or None
    except (EOFError, KeyboardInterrupt):
        return None


def write_to_conversation(
    conversation: Conversation,
    messages: list[Message],
) -> str | None:
    width = shutil.get_terminal_size().columns
    raw_lines = _message_lines(messages, width)

    console.print()
    console.print(f"  [bold]{conversation.name}[/]")
    console.print("  " + "─" * min(width - 2, 60))
    console.print()
    for _, text in raw_lines:
        console.print(text)

    session = PromptSession()
    try:
        text = session.prompt("> ")
        return text.strip() or None
    except (EOFError, KeyboardInterrupt):
        return None
