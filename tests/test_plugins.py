"""Plugins: found, off until switched on, refused when they reach past their api."""

import shutil
from pathlib import Path

import pytest

from dhruv.config import REPO_ROOT
from dhruv.plugins import PLUGINS_DIR, Asking, Plugin, PluginApi, PluginError, Plugins, check_source, read_manifest
from tests.test_api import connect  # noqa: F401  (fixture)


def make(folder: Path, name: str, code: str, toml: str = "") -> Path:
    plugin = folder / name
    plugin.mkdir(parents=True)
    (plugin / "plugin.toml").write_text(f'name = "{name}"\nversion = "1"\ndescription = "test"\n{toml}', encoding="utf-8")
    (plugin / "plugin.py").write_text(code, encoding="utf-8")
    return plugin


HELLO = """
def register(api):
    api.instant(r"say hello", lambda m, asking: "नमस्ते" if asking.hindi else f"hello {asking.person}")
    api.tool("echo", "Echo text", {"text": {"type": "string"}}, ["text"], lambda asking, text: text.upper())
"""


def test_found_but_off_until_switched_on(tmp_path):
    make(tmp_path, "hello", HELLO)
    off = Plugins(tmp_path)
    assert [p.name for p in off.all] == ["hello"] and not off.loaded()
    assert off.answer("say hello", "p1", False) is None
    on = Plugins(tmp_path, ["hello"])
    assert on.answer("Say hello?", "p1", False) == "hello p1"
    assert on.answer("say hello", None, True) == "नमस्ते"
    assert on.answer("say hello to everyone", "p1", False) is None  # the whole sentence must match
    assert on.describe(["hello"])[0].items() >= {"name": "hello", "on": True, "loaded": True, "commands": 1}.items()


def test_tools_get_a_prefixed_name_and_the_speaker():
    pytest.importorskip("openjarvis")
    plugins = Plugins(Path("/nonexistent"))
    plugin = Plugin(Path("x"), read_manifest_from({"name": "x"}), loaded=True)
    PluginApi(plugin).tool("echo", "Echo", {}, [], lambda asking, text="": f"{asking.person}:{text}")
    plugins.all = [plugin]
    [tool] = plugins.tools()
    tool.owner = "p1"
    assert tool.spec.name == "x_echo" and tool.execute(text="hi").content == "p1:hi"


def read_manifest_from(values: dict):
    from dhruv.plugins import Manifest

    return Manifest(name=values["name"], version="1", description="")


@pytest.mark.parametrize(
    "code",
    [
        "import subprocess",
        "import os.path",
        "from urllib import request",
        "import requests",
        "from dhruv import config",
        "open('/etc/passwd')",
        "eval('1')",
        "x = ().__class__.__bases__",
        "getattr(api, '_plugin')",
    ],
)
def test_code_that_reaches_past_the_api_is_refused(code):
    with pytest.raises(PluginError):
        check_source(code)


def test_a_refused_or_broken_plugin_does_not_stop_the_others(tmp_path):
    make(tmp_path, "bad", "import subprocess\ndef register(api): pass\n")
    make(tmp_path, "crash", "def register(api):\n    raise ValueError('boom')\n")
    make(tmp_path, "hello", HELLO)
    plugins = Plugins(tmp_path, ["bad", "crash", "hello"])
    errors = {p.name: p.error for p in plugins.all}
    assert "subprocess" in errors["bad"] and "boom" in errors["crash"] and not errors["hello"]
    assert [p.name for p in plugins.loaded()] == ["hello"]


def test_manifest_rules(tmp_path):
    with pytest.raises(PluginError, match="match the folder"):
        read_manifest(make(tmp_path, "Wrong_Name", ""))
    with pytest.raises(PluginError, match="https"):
        read_manifest(make(tmp_path, "plain-http", "", 'network = ["http://example.org"]'))
    ok = read_manifest(make(tmp_path, "web", "", 'network = ["api.example.org"]'))
    assert ok.network == ("api.example.org",) and ok.per_person and not ok.writes


def test_web_only_to_listed_hosts_and_files_only_in_its_folder(tmp_path):
    folder = make(tmp_path, "web", "", 'network = ["api.example.org"]')
    (folder / "data.txt").write_text("ok", encoding="utf-8")
    api = PluginApi(Plugin(folder, read_manifest(folder)))
    with pytest.raises(PluginError, match="may not contact"):
        api.get_json("https://evil.example/x")
    with pytest.raises(PluginError, match="may not contact"):
        api.get_json("http://api.example.org/x")  # not https
    assert api.read_file("data.txt") == "ok"
    with pytest.raises(PluginError):
        api.read_file("../../etc/passwd")


def test_jobs_run_when_due(tmp_path):
    make(tmp_path, "tick", "def register(api):\n    api.every(1, lambda: 'tick')\n")
    plugins = Plugins(tmp_path, ["tick"])
    assert plugins.due_jobs(now=0) == []
    [(plugin, job)] = plugins.due_jobs(now=10**9)
    assert plugin.name == "tick" and job() == "tick" and plugins.due_jobs(now=10**9) == []


def test_the_shipped_example_passes_its_own_rules():
    plugins = Plugins(PLUGINS_DIR, ["coin-and-dice"])
    [plugin] = [p for p in plugins.all if p.name == "coin-and-dice"]
    assert plugin.loaded and not plugin.error and not plugin.manifest.network
    assert plugins.answer("flip a coin", None, False) in {"Heads.", "Tails."}
    assert plugins.answer("सिक्का उछालो", None, True) in {"चित आया।", "पट आया।"}
    assert plugins.answer("roll two dice", None, False).startswith("You rolled ")
    assert "कुल" in plugins.answer("दो पासा फेंको", None, True)
    assert plugins.answer("what is a coin", None, False) is None


def test_switched_on_in_settings_and_answered_in_chat(connect, tmp_path, monkeypatch):  # noqa: F811
    shutil.copytree(REPO_ROOT / "plugins" / "coin-and-dice", tmp_path / "plugins" / "coin-and-dice")
    monkeypatch.setattr("dhruv.plugins.PLUGINS_DIR", tmp_path / "plugins")
    client = connect()
    ask = lambda text: client.post("/api/chat", json={"text": text}).json()
    assert ask("flip a coin")["provider"] == "echo"
    listed = client.get("/api/settings").json()["plugins"]
    assert [(p["name"], p["on"]) for p in listed] == [("coin-and-dice", False)]
    assert client.put("/api/settings", json={"plugins": ["coin-and-dice"]}).status_code == 200
    done = ask("flip a coin")
    assert done["provider"] == "plugin" and done["reply"] in {"चित आया।", "पट आया।"}  # Dhruv speaks Hindi
    assert ask("hello")["provider"] == "echo"
    assert client.put("/api/settings", json={"plugins": ["Not Valid"]}).status_code == 422
    assert client.put("/api/settings", json={"plugins": []}).status_code == 200
    assert ask("flip a coin")["provider"] == "echo"


def test_asking_is_all_a_plugin_learns():
    assert set(Asking.__dataclass_fields__) == {"person", "hindi"}
