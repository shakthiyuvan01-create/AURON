# AURON plugins

Drop a `.py` file in this folder and AURON loads it at start-up as a new tool the
model can call. `core/plugin_loader.py` does the loading; each plugin can be
turned on or off in Settings without a restart.

## What a plugin file needs

```python
PLUGIN = {
    "name": "say_hello",                      # letters, digits, underscores
    "description": "Greets someone by name.",  # what the model reads
    "parameters": {
        "type": "OBJECT",
        "properties": {"name": {"type": "STRING", "description": "Who to greet"}},
        "required": ["name"],
    },
}


def run(parameters, player=None, session_memory=None):
    return f"Hello, {parameters.get('name', 'there')}!"
```

- `PLUGIN` is required, with a `name`, a non-empty `description`, and
  `parameters` whose `type` is `"OBJECT"`.
- `run` is required. It may accept only `parameters`; AURON passes the other
  arguments when the function takes them. Return the text AURON should say or show.
- A name already used by another plugin is rejected, and the log says why.
- Optional `PLUGIN_SETTINGS` describes settings fields shown on the plugin's
  page in Settings.

A plugin that raises an error doesn't stop AURON; the error is reported as the
tool's result.
