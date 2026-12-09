"""`mylatex mcp`: a stdio MCP server that agents start (spec 6.1). A thin client of the backend's agent routes.

It finds the running Studio through instance.json (starting it with no window when it isn't running), registers
a session for the MCP client's name and the current folder on the first tool call (or for the project use_project
names, when the folder holds several), pings it while connected and closes it on exit. It never imports the server (FastAPI) and never writes to stdout, which carries the protocol.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlencode

import anyio
import anyio.to_thread
import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

import studio
from studio.config import default_data_dir, instance_file
from studio.instance import probe, read_instance, start_backend

AGENT_TOKEN_HEADER = "X-Studio-Agent-Token"  # studio.agent.auth's; importing it would load FastAPI
AGENT_KEY_FILE = "agent.key"  # config.AppPaths.agent_key_file; default_paths would work out the build root
NOT_RUNNING = "MyLaTeX isn't running and couldn't be started. Run `mylatex` in your project folder."
SESSION_ENDED = "This agent session has ended"  # the backend's 404 for an expired or closed session
TIMED_OUT = "MyLaTeX didn't answer in time."
TIMED_OUT_CHANGE = "MyLaTeX didn't answer in time. Check the Changes tab before trying again."
BAD_REPLY = "MyLaTeX sent a reply the bridge couldn't read."
NO_FOLDER = "Give the project's folder."
START_WAIT_S = 15.0
START_POLL_S = 0.2
PING_S = 10.0
HTTP_TIMEOUT_S = 15.0
COMPILE_TIMEOUT_S = 1800.0  # the route waits for the build itself (its time limit plus a margin)
CLOSE_TIMEOUT_S = 1.5  # the MCP client kills the bridge 2 s after closing its input


class BridgeError(Exception):
    """Shown to the agent as the tool's error text."""


class Unreachable(BridgeError):
    """`refused`: no connection was made, so the request never reached Studio (else it may have: a reset)."""

    def __init__(self, refused: bool = True):
        super().__init__(NOT_RUNNING)
        self.refused = refused


class TimedOut(BridgeError):
    def __init__(self):
        super().__init__(TIMED_OUT)


class Studio:
    """The running backend: its port and the agent token."""

    def __init__(self):
        self._port: int | None = None
        self._key: str | None = None

    @property
    def found(self) -> bool:
        return self._port is not None

    def forget(self) -> None:
        self._port = self._key = None

    def find(self) -> None:
        data = default_data_dir()
        info = read_instance(instance_file(data))
        if info is None or not probe(info):
            try:
                start_backend(None, window=False)
            except OSError:
                raise Unreachable() from None
            deadline = time.monotonic() + START_WAIT_S
            while True:
                info = read_instance(instance_file(data))
                if info is not None and probe(info):
                    break
                if time.monotonic() > deadline:
                    raise Unreachable()
                time.sleep(START_POLL_S)
        try:
            key = (data / AGENT_KEY_FILE).read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            raise Unreachable() from None
        self._port, self._key = info.port, key

    def request(self, method: str, path: str, query: dict | None = None, body: dict | None = None,
                timeout_s: float | None = None) -> dict:
        """The reply's JSON object. Raises Unreachable when no connection can be made (refused, reset), TimedOut
        when a live backend didn't answer in time, BridgeError for an error reply or one that isn't JSON."""
        if not self.found:
            self.find()
        url = f"http://127.0.0.1:{self._port}{path}"
        if query:
            url += "?" + urlencode({k: v for k, v in query.items() if v is not None})
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={AGENT_TOKEN_HEADER: self._key, "Content-Type": "application/json"})
        # ProxyHandler({}): a system proxy must never see loopback traffic. No Origin header is ever sent.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=HTTP_TIMEOUT_S if timeout_s is None else timeout_s) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise BridgeError(_message(e)) from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise TimedOut() from None
            raise Unreachable(refused=isinstance(e.reason, ConnectionRefusedError)) from None
        except TimeoutError:  # the reply didn't come in time
            raise TimedOut() from None
        except (OSError, ValueError):  # reset while the reply was read
            raise Unreachable(refused=False) from None
        if not raw:
            return {}
        try:
            reply = json.loads(raw)
        except ValueError:
            reply = None
        if not isinstance(reply, dict):
            raise BridgeError(BAD_REPLY)
        return reply


def _message(e: urllib.error.HTTPError) -> str:
    """The backend's `message`, with the field problems of a 422; never the body as is."""
    try:
        reply = json.loads(e.read())
        message = str(reply["message"])
        errors = reply["detail"]["errors"] if e.code == 422 else []
        fields = "; ".join(f"{err['loc'][-1]}: {err['msg']}" for err in errors)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return f"MyLaTeX answered {e.code}."
    return f"{message}: {fields}" if fields else message


# ---------------------------------------------------------------- tools

def _text(reply: dict, args: dict) -> tuple[str, bool]:
    if not isinstance(reply.get("text"), str):
        raise BridgeError(BAD_REPLY)
    return reply["text"], False


def _applied(done: Callable[[dict], str]) -> Callable[[dict, dict], tuple[str, bool]]:
    """`done(args)` when the change was applied, else the backend's reason as an error."""
    def reply_text(reply: dict, args: dict) -> tuple[str, bool]:
        if reply.get("applied") is True:
            return done(args), False
        if not isinstance(reply.get("message"), str):
            raise BridgeError(BAD_REPLY)
        return reply["message"], True
    return reply_text


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    method: str
    route: str
    properties: dict = field(default_factory=dict)
    required: tuple[str, ...] = ()
    as_body: bool = False  # the arguments go in a JSON body, else in the query
    reply: Callable[[dict, dict], tuple[str, bool]] = _text
    timeout_s: float | None = None  # None: HTTP_TIMEOUT_S
    retry_on_timeout: bool = False  # only for reads that change nothing on Studio (changes_since moves its snapshots)


_STR = {"type": "string"}
_PATH = {"type": "string", "description": "Path relative to the project folder, e.g. chapters/intro.tex"}
_REASON = {"type": "string", "description": "One line on why, shown to the user"}

TOOLS = (
    ToolSpec("project_info", "The project's name, main file, engine and its files with sizes.", "GET", "project",
             retry_on_timeout=True),
    ToolSpec("read_file", "Read a file's live text (unsaved typing included) with line numbers, at most 400 lines "
             "per call. Use start and end for a range.", "GET", "read",
             {"path": _PATH, "start": {"type": "integer", "minimum": 1}, "end": {"type": "integer", "minimum": 1}},
             ("path",), retry_on_timeout=True),
    ToolSpec("search", "Find a phrase in the project's text files. Returns file:line and the line.", "GET", "search",
             {"q": {"type": "string", "description": "The text to find"}}, ("q",), retry_on_timeout=True),
    ToolSpec("changes_since", "What changed in the project, by the user or anyone, since you last looked. "
             "Changed lines only.", "GET", "changes"),
    ToolSpec("propose_edit", "Replace an exact piece of text, which must occur exactly once, with new text. "
             "The user keeps or undoes it.", "POST", "edit",
             {"path": _PATH, "old": _STR, "new": _STR, "reason": _REASON}, ("path", "old", "new", "reason"),
             as_body=True, reply=_applied(lambda a: "Applied. It waits for the user's Keep or Undo.")),
    ToolSpec("create_file", "Create a new text file, such as a .bib file or a chapter.", "POST", "create",
             {"path": _PATH, "text": _STR, "reason": _REASON}, ("path", "text", "reason"),
             as_body=True, reply=_applied(lambda a: f"Created {a['path']}. It waits for the user's Keep or Undo.")),
    ToolSpec("compile", "Save the open files and build the project, waiting for the result. Returns the status, "
             "time and top problems.", "POST", "compile", timeout_s=COMPILE_TIMEOUT_S),
    ToolSpec("problems", "Problems of the latest build as file:line severity message.", "GET", "problems",
             retry_on_timeout=True),
    ToolSpec("build_log", "The end of the latest build log, or the part around a line number.", "GET", "log",
             {"around": {"type": "integer", "minimum": 1, "description": "A log line number; leave out for the end"}},
             retry_on_timeout=True),
    ToolSpec("pending_changes", "Your changes still waiting for the user's Keep or Undo.", "GET", "pending",
             retry_on_timeout=True),
    ToolSpec("use_project", "Work on one of the MyLaTeX projects inside the folder you started in, when it holds "
             "several. The other tools then act on that project.", "POST", "sessions",
             {"folder": {"type": "string", "description": "The project's folder, relative to where you started "
                                                          "or absolute"}}, ("folder",), as_body=True),
)
_BY_NAME = {t.name: t for t in TOOLS}


def tool_list() -> list[types.Tool]:
    return [types.Tool(name=t.name, description=t.description,
                       input_schema={"type": "object", "properties": t.properties, "required": list(t.required),
                                     "additionalProperties": False})
            for t in TOOLS]


# ---------------------------------------------------------------- session

class Bridge:
    def __init__(self, cwd: str, studio_: Studio | None = None):
        self.cwd = cwd
        self.studio = studio_ or Studio()
        self.client_name: str | None = None
        self.folder: str | None = None  # the project use_project chose; None: the project of cwd
        self._sid: str | None = None
        self._lock = threading.Lock()  # tool calls run in worker threads

    def _register(self, folder: str | None) -> dict:
        body = {"client_name": self.client_name, "cwd": self.cwd}
        if folder is not None:
            body["folder"] = folder
        reply = self.studio.request("POST", "/api/v1/agent/sessions", body=body)
        if not isinstance(reply.get("session_id"), str):
            raise BridgeError(BAD_REPLY)
        return reply

    def _session(self) -> str:
        with self._lock:
            if self._sid is None:
                self._sid = self._register(self.folder)["session_id"]
            return self._sid

    def use_project(self, folder: object) -> tuple[str, bool]:
        """Move the session to the project of `folder`. A refused folder keeps the current session."""
        if not isinstance(folder, str) or not folder:
            raise BridgeError(NO_FOLDER)
        chosen = os.path.join(self.cwd, folder)  # a relative folder is taken from where the agent started
        try:
            reply = self._register(chosen)
        except Unreachable:  # Studio restarted (a new port) or stopped: find or start it again, once
            self.studio.forget()
            reply = self._register(chosen)
        with self._lock:
            old, self._sid, self.folder = self._sid, reply["session_id"], chosen
        if old is not None:
            try:
                self.studio.request("DELETE", f"/api/v1/agent/sessions/{old}", timeout_s=CLOSE_TIMEOUT_S)
            except BridgeError:
                pass  # the old session expires on its own
        name = reply.get("project_name")
        return (f"Connected to {name}." if isinstance(name, str) else "Connected."), False

    def _forget(self, sid: str | None, studio_too: bool = False) -> None:
        with self._lock:
            if self._sid == sid:
                self._sid = None
                if studio_too:
                    self.studio.forget()

    def call(self, name: str, args: dict) -> tuple[str, bool]:
        tool = _BY_NAME.get(name)
        if tool is None:
            raise BridgeError(f"Unknown tool: {name}")
        args = {k: v for k, v in args.items() if k in tool.properties}
        if tool.name == "use_project":
            return self.use_project(args.get("folder"))
        if tool.name == "build_log":
            args = {"around": str(args.get("around", "tail"))}
        for retry in (False, True):
            sid = None  # until registered: a failed registration forgets the port as well
            try:
                sid = self._session()
                reply = self.studio.request(tool.method, f"/api/v1/agent/{sid}/{tool.route}",
                                            query=None if tool.as_body else args,
                                            body=args if tool.as_body else None, timeout_s=tool.timeout_s)
                return tool.reply(reply, args)
            except Unreachable as e:  # no connection: Studio restarted (a new port) or stopped. Find or start it again
                if sid is not None and tool.method == "POST" and not e.refused:
                    # The change may have reached Studio before the connection dropped: it is never sent again.
                    raise BridgeError(TIMED_OUT_CHANGE) from None
                if retry:
                    raise
                self._forget(sid, studio_too=True)
            except TimedOut:
                if tool.retry_on_timeout and not retry:
                    continue  # a read is safe to repeat: once more
                # Live but slow: a change may already be applied, so it is never sent again.
                raise BridgeError(TIMED_OUT_CHANGE if tool.method == "POST" else TIMED_OUT) from None
            except BridgeError as e:
                if retry or sid is None or str(e) != SESSION_ENDED:
                    raise
                self._forget(sid)  # expired (a long sleep, say): register again

    def ping(self) -> None:
        sid = self._sid
        if sid is None:
            return
        try:
            self.studio.request("POST", f"/api/v1/agent/sessions/{sid}/ping")
        except Unreachable:
            self._forget(sid, studio_too=True)
        except TimedOut:
            pass  # busy: the session stays, the next ping tries again
        except BridgeError:
            self._forget(sid)  # ended: the next tool call registers again

    async def keep_alive(self) -> None:
        while True:
            await anyio.sleep(PING_S)
            await anyio.to_thread.run_sync(self.ping)

    def close(self) -> None:
        sid, self._sid = self._sid, None
        if sid is not None and self.studio.found:
            try:
                self.studio.request("DELETE", f"/api/v1/agent/sessions/{sid}", timeout_s=CLOSE_TIMEOUT_S)
            except BridgeError:
                pass  # the session expires on its own


def make_server(bridge: Bridge) -> Server:
    async def list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tool_list())

    async def call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        if bridge.client_name is None and ctx.session.client_params is not None:
            bridge.client_name = ctx.session.client_params.client_info.name
        try:
            text, is_error = await anyio.to_thread.run_sync(bridge.call, params.name, dict(params.arguments or {}))
        except BridgeError as e:
            text, is_error = str(e), True
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=is_error)

    return Server("mylatex", version=studio.__version__, on_list_tools=list_tools, on_call_tool=call_tool)


def main() -> int:
    bridge = Bridge(os.getcwd())
    server = make_server(bridge)

    async def serve() -> None:
        async with stdio_server() as (read, write):
            async with anyio.create_task_group() as tg:
                tg.start_soon(bridge.keep_alive)
                await server.run(read, write, server.create_initialization_options())
                tg.cancel_scope.cancel()

    try:
        anyio.run(serve)
    except KeyboardInterrupt:
        pass
    finally:
        bridge.close()
    return 0
