from __future__ import annotations

import warnings

warnings.filterwarnings("ignore", message=".*OpenSSL.*", module="urllib3")

import click

from . import store
from .auth import get_token
from .graph import GraphClient, parse_messages, resolve_conversations
from .models import Conversation, ConversationType
from .tui import (
    console,
    select_conversation,
    view_messages,
    write_to_conversation,
)


def _get_client() -> tuple[GraphClient, dict, str, str]:
    token = get_token()
    client = GraphClient(token)
    with console.status("Loading profile..."):
        me = client.get_me()
    me_id = me.get("id", "")
    me_name = me.get("displayName", "")
    return client, me, me_id, me_name


def _resolve_by_name(client: GraphClient, me: dict, name: str) -> Conversation | None:
    cached = store.get_conversation_by_name(name)
    if cached:
        return Conversation(
            id=cached["id"],
            name=cached["name"],
            type=ConversationType(cached["type"]),
            team_name=cached.get("team_name"),
        )
    conversations = resolve_conversations(client, me)
    for c in conversations:
        if c.name.lower() == name.lower():
            return c
    return None


def _resolve_team_id(client: GraphClient, team_name: str) -> str | None:
    teams = client.get_joined_teams()
    for t in teams:
        if t.get("displayName", "").lower() == team_name.lower():
            return t["id"]
    return None


def _fetch_messages(client: GraphClient, conv: Conversation) -> list:
    if conv.type == ConversationType.CHANNEL:
        team_id = _resolve_team_id(client, conv.team_name or "")
        if team_id:
            return client.get_channel_messages(team_id, conv.id)
        return []
    return client.get_chat_messages(conv.id)


def _send_message(client: GraphClient, conv: Conversation, text: str) -> None:
    if conv.type == ConversationType.CHANNEL:
        team_id = _resolve_team_id(client, conv.team_name or "")
        if team_id:
            client.send_channel_message(team_id, conv.id, text)
        else:
            console.print("[red]Could not resolve team ID for channel.[/]")
    else:
        client.send_chat_message(conv.id, text)


def _view_and_reply(
    client: GraphClient,
    conv: Conversation,
    me_id: str,
    me_name: str,
    *,
    prompt_reply: bool = True,
) -> None:
    messages_raw = _fetch_messages(client, conv)
    messages = parse_messages(messages_raw, conv.id, me_id, me_name)
    text = view_messages(conv, messages, prompt_reply=prompt_reply)
    if text:
        _send_message(client, conv, text)
    if messages:
        store.set_cursor(conv.id, messages[-1].id)


@click.group(invoke_without_command=True)
@click.pass_context
def main(ctx: click.Context) -> None:
    if ctx.invoked_subcommand is not None:
        return
    click.echo(ctx.get_help())


@main.command()
@click.option("--chat", "-c", "chat_name", help="Conversation name")
def r(chat_name: str | None) -> None:
    """Read messages."""
    client, me, me_id, me_name = _get_client()

    if chat_name:
        with console.status("Looking up conversation..."):
            conv = _resolve_by_name(client, me, chat_name)
        if conv is None:
            console.print(f"[red]Conversation '{chat_name}' not found.[/]")
            console.print("[yellow]Run 'teams l' to see available conversations.[/]")
            return
        _view_and_reply(client, conv, me_id, me_name)
        return

    with console.status("Loading conversations..."):
        conversations = resolve_conversations(client, me)
    if not conversations:
        console.print("[yellow]No conversations found.[/]")
        return

    unreads: list[Conversation] = []
    for conv in conversations:
        cursor = store.get_cursor(conv.id)
        last_msg = conv.last_message
        if last_msg and (cursor is None or last_msg.id != cursor):
            unreads.append(conv)

    if not unreads:
        console.print("[green]No unread messages.[/]")
        return

    selected = select_conversation("Unread Conversations", unreads)
    if selected is None:
        return

    _view_and_reply(client, selected, me_id, me_name)


@main.command()
@click.option("--chat", "-c", "chat_name", required=True, help="Conversation name")
def w(chat_name: str) -> None:
    """Write a message to a conversation."""
    client, me, me_id, me_name = _get_client()

    with console.status("Looking up conversation..."):
        conv = _resolve_by_name(client, me, chat_name)
    if conv is None:
        console.print(f"[red]Conversation '{chat_name}' not found.[/]")
        console.print("[yellow]Run 'teams l' to see available conversations.[/]")
        return

    messages_raw = _fetch_messages(client, conv)
    messages = parse_messages(messages_raw, conv.id, me_id, me_name)
    text = write_to_conversation(conv, messages)
    if text:
        _send_message(client, conv, text)
        console.print("[dim]Message sent.[/]")


@main.command("f")
@click.argument("criteria")
@click.option("--chat", "-c", "chat_name", help="Search within a specific conversation")
def find_cmd(criteria: str, chat_name: str | None) -> None:
    """Search message history."""
    client, me, me_id, me_name = _get_client()

    if chat_name:
        with console.status("Looking up conversation..."):
            conv = _resolve_by_name(client, me, chat_name)
        if conv is None:
            console.print(f"[red]Conversation '{chat_name}' not found.[/]")
            return
        messages_raw = _fetch_messages(client, conv)
        messages = parse_messages(messages_raw, conv.id, me_id, me_name)
        matched = [m for m in messages if criteria.lower() in m.body.lower()]
        if not matched:
            console.print("[yellow]No matches found.[/]")
            return
        view_messages(conv, matched)
        return

    conversations = resolve_conversations(client, me)
    found_any = False
    for conv in conversations:
        try:
            messages_raw = _fetch_messages(client, conv)
        except RuntimeError:
            continue
        messages = parse_messages(messages_raw, conv.id, me_id, me_name)
        matched = [m for m in messages if criteria.lower() in m.body.lower()]
        if matched:
            found_any = True
            view_messages(conv, matched)

    if not found_any:
        console.print("[yellow]No matches found.[/]")


@main.command("l")
def list_cmd() -> None:
    """Show all conversations interactively."""
    client, me, me_id, me_name = _get_client()
    with console.status("Loading conversations..."):
        conversations = resolve_conversations(client, me)
    selected = select_conversation("All Conversations", conversations)
    if selected is None:
        return
    _view_and_reply(client, selected, me_id, me_name)
