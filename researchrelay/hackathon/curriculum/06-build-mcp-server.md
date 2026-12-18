---
id: build-mcp-server
title: Build your first MCP server
summary: Hands-on - write a small Python MCP server with a tool and a resource, test it with the Inspector, and connect it to an agent.
level: intermediate
minutes: 40
topics: [mcp, hands-on]
objectives:
  - Create an MCP server with the official Python SDK
  - Expose a tool and a resource with typed inputs and clear descriptions
  - Test the server with the MCP Inspector
  - Connect it to an MCP host and debug common failures
checkpoints:
  - id: schema-source
    section: 2
    kind: choice
    question: With FastMCP, where does a tool's input schema come from?
    choices:
      - You must write the JSON Schema by hand in a separate file
      - From the Python function's type hints, and its docstring becomes the description
      - The model guesses it from the function name
      - From the README
    answer: 1
    explanation: FastMCP reads the parameter names and type hints to build the schema, and uses the docstring as the description the model sees.
  - id: stdout
    section: 4
    kind: short
    question: Your stdio server works in a terminal but the host shows "connection closed" as soon as it starts. You added print() calls for debugging. What is wrong?
    reference: In the stdio transport, standard output carries the JSON-RPC protocol messages, so print() to stdout corrupts the stream; log to standard error (or a file) instead.
    key_points:
      - [stdout, standard output, print]
      - [stderr, standard error, logging, log file, file]
      - [protocol, json-rpc, json, corrupt, corrupts, messages, stream, breaks]
    min_points: 2
    explanation: Over stdio, stdout is the protocol channel. Anything else printed there breaks the JSON-RPC stream. Use logging to stderr.
---
## Set up

You need Python 3.10 or newer. In a new folder, create a virtual environment and install the official MCP Python SDK with its command-line extras:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install "mcp[cli]<2"
```

(If you use `uv`, `uv init` then `uv add "mcp[cli]<2"` does the same.)

The `<2` matters. This lesson uses version 1 of the SDK, where the server class is `FastMCP`. Version 2 renamed it to `MCPServer` and changed other APIs, so the code below fails with `No module named 'mcp.server.fastmcp'` if pip installs version 2.

```visual terminal
title: Set up the project
caption: Outputs are shortened; yours will differ a little. Hover a command to copy it.
steps:
  - command: python -m venv .venv
    note: Create an isolated Python environment for this project.
  - command: source .venv/bin/activate
    note: Activate it, so python and pip use the environment. On Windows, run .venv\Scripts\activate instead.
  - command: pip install "mcp[cli]<2"
    output: |
      Collecting mcp<2 (from mcp[cli]<2)
      ...
      Successfully installed mcp-1... (and its dependencies)
    note: Install version 1 of the official MCP Python SDK together with the mcp command-line tool. This lesson's code needs version 1.
  - command: mcp --help
    output: |
      Usage: mcp [OPTIONS] COMMAND [ARGS]...
      ...
    note: Check that the mcp command is available. You will use mcp dev in a moment.
```

There are official SDKs for other languages too, including TypeScript (`@modelcontextprotocol/sdk`), with the same concepts. This lesson uses Python because it is the shortest path to a working server.

## A server with one tool

Create `notes_server.py`:

```python
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("notes")
NOTES: dict[str, str] = {}


@mcp.tool()
def add_note(title: str, body: str) -> str:
    """Save a note under a short title. Overwrites a note with the same title."""
    NOTES[title] = body
    return f"Saved note '{title}' ({len(body)} characters)."


@mcp.tool()
def search_notes(query: str) -> list[str]:
    """Return the titles of notes whose title or body contains the query (case-insensitive)."""
    q = query.lower()
    return [t for t, b in NOTES.items() if q in t.lower() or q in b.lower()]


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
```

What FastMCP does for you:

- The decorator registers each function as a **tool**.
- Parameter names and **type hints** become the input JSON Schema.
- The **docstring** becomes the description, the text the model reads to decide when to call the tool. Write it carefully.
- It handles the protocol: initialization, `tools/list`, `tools/call` and errors.


```visual code-map
title: From Python function to tool definition
caption: Roughly what tools/list returns for add_note. FastMCP adds a little more, such as a title for each property.
left:
  title: notes_server.py
  code: |
    @mcp.tool()
    def add_note(title: str, body: str) -> str:
        """Save a note under a short title. Overwrites a note with the same title."""
        NOTES[title] = body
        return f"Saved note '{title}' ({len(body)} characters)."
right:
  title: What the client sees (tools/list)
  code: |
    {
      "name": "add_note",
      "description": "Save a note under a short title. Overwrites a note with the same title.",
      "inputSchema": {
        "type": "object",
        "properties": {
          "title": {"type": "string"},
          "body": {"type": "string"}
        },
        "required": ["title", "body"]
      }
    }
links:
  - left: '@mcp.tool()'
    label: The decorator registers the function as a tool
  - left: add_note
    right: '"name": "add_note"'
    label: Function name → tool name
  - left: '"""Save a note under a short title. Overwrites a note with the same title."""'
    right: '"description": "Save a note under a short title. Overwrites a note with the same title."'
    label: Docstring → the description the model reads
  - left: 'title: str'
    right: '"title": {"type": "string"}'
    label: Type hints → input schema
  - left: 'body: str'
    right: '"body": {"type": "string"}'
    label: Each parameter becomes a property
  - right: '"required": ["title", "body"]'
    label: Parameters without defaults are required
```

## Add a resource

Resources expose data by URI for the application to read. Add this above the `if __name__` line:

```python
@mcp.resource("notes://{title}")
def read_note(title: str) -> str:
    """The full text of one note."""
    return NOTES.get(title, f"No note titled '{title}'.")
```

Now the server offers two tools and a resource template. Tools are for actions the model decides to take; the resource lets the application attach a note's text as context.

```visual sequence
title: How an application reads a resource
actors: [You, Host app, Notes server]
steps:
  - from: Host app
    to: Notes server
    label: resources/templates/list
    note: The host asks which resources exist. Your template notes://{title} is in the list.
    detail: '{"resourceTemplates": [{"uriTemplate": "notes://{title}", "name": "read_note", "description": "The full text of one note."}]}'
  - from: You
    to: Host app
    label: attach notes://groceries
    note: You choose the resource, for example from an attachment menu. The model did not decide this.
  - from: Host app
    to: Notes server
    label: resources/read notes://groceries
    note: The client asks for that URI. FastMCP fills in title = "groceries" and calls read_note.
    detail: '{"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "notes://groceries"}}'
  - from: Notes server
    to: Host app
    label: the note's text
    note: The server returns the contents.
    detail: '{"jsonrpc": "2.0", "id": 4, "result": {"contents": [{"uri": "notes://groceries", "mimeType": "text/plain", "text": "eggs and milk"}]}}'
  - from: Host app
    to: Host app
    label: adds it to the model's context
    note: The note becomes context for your next message, with no tool call involved.
```

## Test it with the Inspector

The **MCP Inspector** is a small web app that connects to your server so you can call tools by hand before involving a model:

```bash
mcp dev notes_server.py
```

(Or, with Node.js installed: `npx @modelcontextprotocol/inspector python notes_server.py`.)

In the Inspector, connect, open **Tools**, run `add_note`, then `search_notes`. Check that the descriptions read well and the schemas look right.

Common problems:

- **Connection closes immediately**: something is writing to **stdout**. In stdio mode, stdout carries the protocol. Use `logging` (which writes to stderr) instead of `print()`.
- **Import errors**: the Inspector or host is using a different Python. Point it at the interpreter inside `.venv`.
- **Tool never gets chosen by the model**: improve the name and docstring; say when to use it.

```visual sequence
title: Why one print() breaks a stdio server
actors: [Host, Your server]
steps:
  - from: Host
    to: Your server
    label: starts python notes_server.py
    note: In stdio mode the host launches your server as a subprocess and talks to it over standard input and output.
  - from: Host
    to: Your server
    label: 'stdin: initialize'
    note: The host sends the first JSON-RPC message.
    detail: '{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {...}}'
  - from: Your server
    to: Host
    label: 'stdout: Server starting...'
    note: A debugging print() writes plain text to stdout, the same pipe that carries the protocol.
  - from: Host
    to: Host
    label: not JSON-RPC, connection closed
    note: The host expected a protocol message, got plain text, and gives up. This is the "connection closes immediately" problem.
  - from: Your server
    to: Your server
    label: 'logging.info(...) goes to stderr'
    note: The fix is to log with the logging module, which writes to standard error. stderr never touches the protocol, and hosts usually save it to a log file.
  - from: Your server
    to: Host
    label: 'stdout: initialize result'
    note: Now stdout carries only protocol messages, and the handshake completes.
    detail: '{"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "notes"}}}'
```

## Connect it to an agent

Register the server with an MCP host. For Claude Code, from your project folder:

```bash
claude mcp add notes -- /full/path/to/.venv/bin/python /full/path/to/notes_server.py
```

Then start Claude Code, run `/mcp` to see that `notes` is connected, and ask: *"Save a note called groceries with eggs and milk, then find notes mentioning milk."*

```visual terminal
title: Connect it and try it
caption: Outputs are shortened and will look a little different on your machine.
steps:
  - command: claude mcp add notes -- /full/path/to/.venv/bin/python /full/path/to/notes_server.py
    output: Added stdio MCP server notes to local config
    note: Register the server. Everything after -- is the command the host runs to start it, so use full paths.
  - command: claude
    note: Start Claude Code in your project folder.
  - command: /mcp
    prompt: '>'
    output: 'notes: connected'
    note: Inside Claude Code, /mcp lists your servers and whether each one connected.
  - command: Save a note called groceries with eggs and milk, then find notes mentioning milk.
    prompt: '>'
    output: |
      notes · add_note(title: "groceries", body: "eggs and milk")
        Saved note 'groceries' (13 characters).
      notes · search_notes(query: "milk")
        ["groceries"]
      Saved it. "groceries" is the one note that mentions milk.
    note: The model picks your tools from their names and docstrings. Many hosts ask you to approve each call first.
```

Other hosts (Claude Desktop, IDEs) take a similar JSON configuration with the command and arguments to start the server.

**Ideas to extend it for the hackathon:**

- Persist notes to a SQLite file instead of a dictionary.
- Wrap a real API you use (weather, GitHub issues, a course timetable) with two or three well-described tools.
- Run it over HTTP with `mcp.run(transport="streamable-http")` so teammates can share one server.
- Add input validation and actionable error messages, and keep anything destructive behind a clearly named separate tool.
