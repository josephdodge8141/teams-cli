# teams

A minimal Teams CLI for reading, writing, and searching messages.

## Setup

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
ln -sf "$PWD/.venv/bin/teams" ~/.local/bin/teams
```

## Auth

Get a token from [Graph Explorer](https://developer.microsoft.com/en-us/graph/graph-explorer) (scopes: Chat.ReadWrite, ChannelMessage.Read.All, ChannelMessage.Send). Paste it by running any command and pressing `p`.

## Usage

| command | what it does |
|---|---|
| `teams r` | interactive unreads list, pick one to view and optionally reply |
| `teams r -c "Name"` | view a specific conversation's messages |
| `teams w -c "Name"` | write a message |
| `teams f <text>` | search all conversations |
| `teams f <text> -c "Name"` | search within one conversation |
| `teams l` | interactive list of all conversations |

## Architecture

| file | role |
|---|---|
| `cli.py` | click commands |
| `graph.py` | Graph API client, message parsing, conversation resolution |
| `tui.py` | prompt_toolkit interactive list, rich message rendering |
| `store.py` | SQLite state (read cursors, kv cache) |
| `auth.py` | clipboard token paste + JWT expiry |
| `models.py` | dataclasses |
