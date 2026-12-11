# Configuration

## Config File

Create `config.json` from the example:

```bash
cp config.example.json config.json
```

### Options

```json
{
  "llm": {
    "provider": "ollama",
    "timeout": 300,
    "ollama": {
      "REMOTE_OLLAMA_IP": "192.168.1.100",
      "REMOTE_OLLAMA_PORT": "11434",
      "model": "qwen3-vl:8b"
    },
    "strata": {
      "host": "192.168.1.100",
      "port": "8080",
      "model": "<multimodal-gguf-name>"
    }
  },
  "screenshot_tool": "gnome-dotool"
}
```

`screenshot_tool` is optional: omit it and the backend is chosen from
`XDG_CURRENT_DESKTOP` - `cosmic-screenshot` for COSMIC, `gnome-dotool` for
GNOME. The valid values are exactly those two.

The `llm.provider` key selects which server the framework talks to:
`ollama` uses the native Ollama API, `strata` uses a Strata
(llama.cpp-based) server over its OpenAI-compatible `/v1/chat/completions`
endpoint. Only the selected provider's section needs values; vision
requires a multimodal model on either side (for Strata, a GGUF with its
mmproj loaded server-side).

| Key | Description | Default |
|-----|-------------|---------|
| `llm.provider` | LLM backend: `ollama` or `strata` | `ollama` |
| `llm.timeout` | Reply budget for one LLM request (seconds) | `300` |
| `llm.ollama.REMOTE_OLLAMA_IP` | Ollama server IP | none — required for `ollama` |
| `llm.ollama.REMOTE_OLLAMA_PORT` | Ollama server port | none — required (convention `11434`) |
| `llm.ollama.model` | Ollama multimodal model | none — required for `ollama` |
| `llm.strata.host` | Strata server host | none — required for `strata` |
| `llm.strata.port` | Strata server port | none — required (llama.cpp convention `8080`) |
| `llm.strata.model` | Model name served by Strata | none — required for `strata` |
| `llm.strata.api_key` | Optional `Bearer` token | none |
| `screenshot_tool` | Screenshot backend | Auto-detected |

`llm.timeout` sits outside the provider sections on purpose: one run has one
reply budget no matter which server answers. A `timeout` key inside the
selected provider's section is still read, for configs written before it was
hoisted, but it cannot give a provider its own default.

The budget is deliberately generous: requests are queued globally, so a
full-desktop screenshot can sit behind other machines' requests and still be
healthy. A too-small budget is not a harmless choice — a timed-out request
returns no answer, detection retries on it, and once the retries run out the
run records a *wrong* verdict instead of a skipped check. On a slower vision
server raise the key (e.g. `600`); each retry after the first already doubles
the budget, capped at 900 s.

### Loading

Configuration is loaded by `harness.config.config`. It looks for `config.json` in the repo root.

## Environment Variables

### Test Execution

| Variable | Description | Default |
|----------|-------------|---------|
| `RUN_DESTRUCTIVE_TESTS` | Run destructive/reboot tests | `1` |
| `GUI_TESTING_ARTIFACTS` | Override artifacts directory | `./artifacts` |
| `GUI_TESTING_RESUME_RUN` | Resume from specific run directory | - |
| `GUI_TESTING_RESUMED` | Indicates resumed run | - |
| `GUI_TESTING_SETUP_DONE` | Privileged setup completed | - |
| `GUI_TESTING_KEEP_REBOOT_SETUP` | Don't clean up reboot setup | - |

### Display/Desktop

| Variable | Description |
|----------|-------------|
| `XDG_SESSION_TYPE` | `wayland` or `x11` |
| `XDG_CURRENT_DESKTOP` | Desktop environment name |
| `WAYLAND_DISPLAY` | Wayland display |
| `DISPLAY` | X11 display |

### OS Detection

| Variable | Description |
|----------|-------------|
| `TEST_OS_ID` | Override OS ID for tests |
| `OS_ID` | OS ID used by workflows |

## Screenshot Backends

Auto-detected by `setup.sh` based on desktop environment:

| Desktop | Backend | Notes |
|---------|---------|-------|
| COSMIC | `cosmic-screenshot` | Native COSMIC screenshot tool |
| GNOME | `gnome-dotool` | Uses Shift+Print via dotool |
| Pop!_OS 22.04 (jammy) | `gnome-dotool` | Treated as GNOME |
| Default | `cosmic-screenshot` | Fallback |

## Dotool

`dotool` is built and installed by `setup.sh`. It requires:
- uinput kernel module
- Appropriate permissions (usually added to input/uinput groups)

## Artifacts

### Location

Default: `./artifacts/` or `$GUI_TESTING_ARTIFACTS`

Each run creates: `artifacts/<run-id>/`, where the run id is
`YYYYMMDDTHHMMSSZ-<6 hex>` - for example
`artifacts/20261211T174442Z-4e40e2/`.

### Retention

Configured in `conftest.py`:
```python
plan = RetentionPlan((KeepLast(10), KeepFailures()))
```

- Keep last 10 runs
- Always keep runs with failures

## Pytest Configuration

See `pytest.ini`:
```ini
[pytest]
pythonpath = .
testpaths = tests
markers =
    system76_power: tests for the system76-power program
    cli: CLI tests
    gui: GUI tests
    gnome: GNOME/Shell tests
    cosmic: COSMIC desktop tests
    destructive: Destructive tests
    reboot: Tests requiring reboot
```

## Virtual Environment

Created at `./.venv/` by `setup.sh`. Use `pytest.sh` to run tests with venv activated.

## Dependencies

### Runtime
- `ollama>=0.6` - Ollama Python client
- `pillow>=11` - Image processing

### Development
- `pytest>=8` - Testing framework
- `hypothesis>=6` - Property-based testing

### System
- `dotool` - Input injection (built from source)
- Various X11/Wayland tools
- `python3.11+` with venv support
