"""Plugins: a folder in plugins/ adds instant commands, tools for the AI and background jobs.

Each plugin has a plugin.toml (what it is and what it may touch) and a plugin.py with
`register(api)`. A plugin is off until switched on in Settings, and it only gets the small
`PluginApi` below: no shell, no files outside its own folder, web only to the hosts it lists.

Honest limit: plugins are Python running inside Dhruv. The checks here stop mistakes and
careless plugins, not a determined attacker. Only switch on plugins you have read.
"""

from __future__ import annotations

import ast
import importlib.util
import logging
import re
import sys
import time
import tomllib
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dhruv.config import REPO_ROOT

PLUGINS_DIR = REPO_ROOT / "plugins"
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
MAX_TEXT = 120  # longer sentences go to the AI, as with the built-in instant commands
HTTP_TIMEOUT = 10
HTTP_MAX_BYTES = 1_000_000
MIN_EVERY = 1  # minutes
log = logging.getLogger(__name__)

# What a plugin may not import. Its web access goes through api.get_json, which checks the host.
FORBIDDEN = {
    "subprocess", "os", "shutil", "socket", "ctypes", "multiprocessing", "signal", "pty", "importlib", "runpy",
    "urllib", "http", "requests", "httpx", "aiohttp", "ftplib", "smtplib", "telnetlib", "webbrowser", "pickle",
    "marshal", "sqlite3", "dhruv", "apps", "openjarvis", "builtins", "sys", "inspect", "gc",
}  # fmt: skip
FORBIDDEN_CALLS = {"open", "exec", "eval", "compile", "__import__", "globals", "breakpoint", "getattr", "setattr", "delattr"}


class PluginError(Exception):
    pass


@dataclass(frozen=True)
class Manifest:
    name: str
    version: str
    description: str
    network: tuple[str, ...] = ()  # allowed hosts, e.g. ("api.example.org",)
    writes: bool = False  # adds or changes data somewhere
    per_person: bool = True  # sees who is asking


@dataclass(frozen=True)
class Asking:
    """Who is asking, as far as the plugin needs to know."""

    person: str | None  # profile id, None if unknown or if the plugin is not per_person
    hindi: bool


@dataclass
class Plugin:
    folder: Path
    manifest: Manifest | None = None
    error: str = ""
    loaded: bool = False
    commands: list[tuple[re.Pattern, Callable]] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    jobs: list[dict] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.manifest.name if self.manifest else self.folder.name


def read_manifest(folder: Path) -> Manifest:
    try:
        raw = tomllib.loads((folder / "plugin.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise PluginError(f"plugin.toml can't be read: {e}") from e
    name = str(raw.get("name", ""))
    if not NAME.match(name) or name != folder.name:
        raise PluginError("name must be lowercase letters, digits and dashes, and match the folder name")
    network = raw.get("network", [])
    if not isinstance(network, list) or not all(isinstance(h, str) for h in network):
        raise PluginError("network must be a list of host names")
    hosts = []
    for entry in network:
        parts = urlsplit(entry if "://" in entry else f"https://{entry}")
        if parts.scheme != "https" or not parts.hostname:
            raise PluginError(f"network entries must be https hosts, not {entry!r}")
        hosts.append(parts.hostname)
    return Manifest(
        name=name,
        version=str(raw.get("version", "0")),
        description=str(raw.get("description", ""))[:200],
        network=tuple(hosts),
        writes=bool(raw.get("writes", False)),
        per_person=bool(raw.get("per_person", True)),
    )


def check_source(source: str) -> None:
    """Refuse code that reaches past the PluginApi. Raises PluginError naming the first problem."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        raise PluginError(f"plugin.py has a syntax error on line {e.lineno}") from e
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                raise PluginError(f"line {node.lineno}: relative imports are not allowed")
            names = [node.module or ""]
        else:
            names = []
        for name in names:
            if name.split(".")[0] in FORBIDDEN:
                raise PluginError(f"line {node.lineno}: importing {name} is not allowed; use the api instead")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
            raise PluginError(f"line {node.lineno}: {node.func.id}() is not allowed")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr != "__init__":
            raise PluginError(f"line {node.lineno}: {node.attr} is not allowed")


class PluginApi:
    """All a plugin gets. Passed to register(api)."""

    def __init__(self, plugin: Plugin):
        self._plugin = plugin

    @property
    def name(self) -> str:
        return self._plugin.name

    def instant(self, pattern: str, run: Callable[[re.Match, Asking], str | None]) -> None:
        """A command answered without the AI. The whole sentence must match (case is ignored).
        `run` returns the reply, or None to let the AI answer after all."""
        self._plugin.commands.append((re.compile(pattern, re.IGNORECASE), run))

    def tool(self, name: str, description: str, properties: dict, required: list[str], run: Callable) -> None:
        """A tool the AI may call: run(asking, **arguments) returns the text the AI reads."""
        if not re.match(r"^[a-z][a-z0-9_]{0,40}$", name):
            raise PluginError(f"tool name {name!r}: use lowercase letters, digits and _")
        full = f"{self.name.replace('-', '_')}_{name}"
        self._plugin.tools.append(
            {"name": full, "description": description[:500], "properties": properties, "required": required, "run": run}
        )

    def every(self, minutes: float, job: Callable[[], str | None]) -> None:
        """A background job. If it returns text, that is said aloud to everyone, like a reminder."""
        if minutes < MIN_EVERY:
            raise PluginError(f"jobs can run at most every {MIN_EVERY} minute")
        self._plugin.jobs.append({"every": minutes * 60, "job": job, "next": time.monotonic() + minutes * 60})

    def get_json(self, url: str, params: dict | None = None):
        """GET a JSON document from a host listed in plugin.toml."""
        import json
        from urllib.parse import urlencode

        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in self._plugin.manifest.network:
            raise PluginError(f"{self.name} may not contact {parts.hostname or url}; add it to network in plugin.toml")
        if params:
            url = f"{url}{'&' if parts.query else '?'}{urlencode(params)}"
        request = urllib.request.Request(url, headers={"user-agent": "dhruv-plugin", "accept": "application/json"})
        with _no_redirects.open(request, timeout=HTTP_TIMEOUT) as response:
            return json.loads(response.read(HTTP_MAX_BYTES + 1)[:HTTP_MAX_BYTES])

    def read_file(self, relative: str) -> str:
        """Read a text file from the plugin's own folder."""
        folder = self._plugin.folder.resolve()
        path = (folder / relative).resolve()
        if not path.is_relative_to(folder):
            raise PluginError("plugins can only read files in their own folder")
        return path.read_text(encoding="utf-8")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect could lead to a host the plugin may not contact


_no_redirects = urllib.request.build_opener(_NoRedirect)


class Plugins:
    """The plugins found in a folder; only those switched on are loaded."""

    def __init__(self, folder: Path = PLUGINS_DIR, on: list[str] | tuple[str, ...] = ()):
        self.folder = folder
        self.all: list[Plugin] = []
        self.load(on)

    def load(self, on) -> None:
        on = set(on)
        found = []
        for sub in sorted(self.folder.iterdir()) if self.folder.is_dir() else []:
            if not (sub / "plugin.toml").is_file():
                continue
            plugin = Plugin(sub)
            try:
                plugin.manifest = read_manifest(sub)
                if plugin.name in on:
                    self._load_one(plugin)
            except PluginError as e:
                plugin.error = str(e)
            except Exception as e:  # a broken plugin must not stop Dhruv
                plugin.error = f"{type(e).__name__}: {e}"
                log.exception("Plugin %s failed to load", sub.name)
            found.append(plugin)
        self.all = found

    def _load_one(self, plugin: Plugin) -> None:
        source = (plugin.folder / "plugin.py").read_text(encoding="utf-8")
        check_source(source)
        module_name = f"dhruv_plugin_{plugin.name.replace('-', '_')}"
        spec = importlib.util.spec_from_file_location(module_name, plugin.folder / "plugin.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules.pop(module_name, None)
        spec.loader.exec_module(module)
        if not callable(getattr(module, "register", None)):
            raise PluginError("plugin.py has no register(api) function")
        module.register(PluginApi(plugin))
        plugin.loaded = True

    def loaded(self) -> list[Plugin]:
        return [p for p in self.all if p.loaded and not p.error]

    def describe(self, on) -> list[dict]:
        """For the Settings screen."""
        return [
            {
                "name": p.name,
                "on": p.name in set(on),
                "loaded": p.loaded and not p.error,
                "error": p.error,
                **(
                    {
                        "version": p.manifest.version,
                        "description": p.manifest.description,
                        "network": list(p.manifest.network),
                        "writes": p.manifest.writes,
                        "per_person": p.manifest.per_person,
                    }
                    if p.manifest
                    else {}
                ),
                "commands": len(p.commands),
                "tools": [t["name"] for t in p.tools],
                "jobs": len(p.jobs),
            }
            for p in self.all
        ]

    def answer(self, text: str, person: str | None, hindi: bool) -> str | None:
        """A plugin's instant reply, or None."""
        if len(text) > MAX_TEXT:
            return None
        plain = re.sub(r"[\s]+", " ", text.strip().rstrip("?.!।")).strip()
        for plugin in self.loaded():
            asking = Asking(person if plugin.manifest.per_person else None, hindi)
            for pattern, run in plugin.commands:
                if m := pattern.fullmatch(plain):
                    try:
                        reply = run(m, asking)
                    except Exception as e:  # noqa: BLE001 - a plugin's mistake must not reach Dhruv
                        log.warning("Plugin %s command failed: %s", plugin.name, e)
                        plugin.error = f"{type(e).__name__}: {e}"
                        return None
                    if reply:
                        return str(reply)[:1000]
        return None

    def tools(self) -> list:
        """OpenJarvis tools for the AI. Empty if OpenJarvis is not installed."""
        try:
            from openjarvis.core.types import ToolResult
            from openjarvis.tools._stubs import BaseTool, ToolSpec
        except ImportError:
            return []

        def wrap(plugin: Plugin, t: dict) -> BaseTool:
            class PluginTool(BaseTool):
                tool_id = t["name"]
                owner: str | None = None  # the profile, set for each question by the provider

                @property
                def spec(self) -> ToolSpec:
                    parameters = {"type": "object", "properties": t["properties"], "required": t["required"]}
                    return ToolSpec(name=t["name"], description=t["description"], parameters=parameters, category="plugin")

                def execute(self, **params) -> ToolResult:
                    asking = Asking(self.owner if plugin.manifest.per_person else None, False)
                    try:
                        content = str(t["run"](asking, **params))[:4000]
                        return ToolResult(tool_name=t["name"], content=content, success=True)
                    except Exception as e:  # noqa: BLE001 - a plugin's mistake must not reach Dhruv
                        return ToolResult(tool_name=t["name"], content=f"Failed: {e}", success=False)

            return PluginTool()

        return [wrap(p, t) for p in self.loaded() for t in p.tools]

    def due_jobs(self, now: float | None = None) -> list[tuple[Plugin, Callable]]:
        now = time.monotonic() if now is None else now
        due = []
        for plugin in self.loaded():
            for job in plugin.jobs:
                if now >= job["next"]:
                    job["next"] = now + job["every"]
                    due.append((plugin, job["job"]))
        return due
