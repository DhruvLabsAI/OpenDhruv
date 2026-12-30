# Write a plugin

A plugin is one folder in `plugins/`. It is off until switched on under **Settings → Plugins**, which shows what it may do.

```
plugins/my-plugin/
  plugin.toml   # what it is and what it may touch
  plugin.py     # register(api)
  README.md
```

`plugin.toml`:

```toml
name = "my-plugin"          # lowercase, digits, dashes; same as the folder
version = "0.1.0"
description = "One line for the Settings screen"
network = ["api.example.org"]  # https hosts it may contact; [] = offline
writes = false              # does it add or change data somewhere?
per_person = true           # may it know which profile is asking?
```

`plugin.py`:

```python
def register(api):
    api.instant(r"what'?s the score", lambda match, asking: "2 to 1")   # whole sentence, no AI
    api.tool("score", "Live score", {}, [], lambda asking: "2 to 1")    # the AI may call it (named my_plugin_score)
    api.every(5, lambda: None)  # every 5 minutes; return text to have it said aloud
```

- `asking.person` is the profile id (None if unknown, or if `per_person` is false); `asking.hindi` says which language to answer in.
- `api.get_json(url, params)` fetches JSON, only from hosts in `network`, https only, no redirects.
- `api.read_file("data.txt")` reads a file in the plugin's own folder.

Refused when the plugin loads: importing `os`, `subprocess`, `socket`, `urllib`, `requests`, `dhruv` and similar; `open`,
`eval`, `exec`, `getattr`; double-underscore attributes. A plugin that fails is shown with its error and the rest keep working.

These checks stop mistakes and careless plugins, not a determined attacker: a plugin is Python running inside the assistant.
Only switch on plugins you have read. See `plugins/coin-and-dice` for a complete example.
