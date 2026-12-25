# GUI Testing Framework

A general-purpose, vision-driven GUI/CLI test automation framework for Linux desktops. Originally built to test `system76-power`, the framework is designed to be extensible to other applications.

## Features

- **Vision-based UI automation** - Set-of-Mark (SoM) detection using OpenCV + a multimodal LLM (Ollama or Strata) to identify and click UI elements without brittle selectors.
- **Cross-desktop support** - Works on GNOME (Pop!_OS 22.04, Ubuntu) and COSMIC (Pop!_OS 24.04) with desktop-specific screenshot/input backends.
- **Input injection** - Uses `dotool` for mouse/keyboard input on both X11 and Wayland.
- **Artifact collection** - Per-run artifacts with manifests, retention policies, and automatic reporting.
- **Reboot/resume** - Handles tests that require rebooting (e.g., graphics mode changes) with autologin/resume state persistence.
- **CLI + GUI testing** - Test both command-line interfaces and GUI interactions through the same framework.
- **App-agnostic core** - Reusable harness primitives; app-specific orchestration lives in `workflows/`.

## Architecture

```
gui-testing/
├── harness/           # Framework core (generic, reusable)
│   ├── screenshots/   # Screenshot capture (cosmic-screenshot, gnome-dotool)
│   ├── gui/           # GuiDriver, Set-of-Mark, coordinates
│   ├── llm_client/    # LLM integration (Ollama/Strata providers)
│   ├── dotool/        # Input injection
│   ├── detection/     # Response parsing
│   ├── artifacts/     # Run artifacts, manifests, retention
│   ├── reboot/        # Reboot/resume/autologin management
│   ├── report/        # Report generation
│   ├── workflows/     # Generic workflow base classes + UIWorkflow
│   └── power_state.py # Power/graphics state persistence
├── handlers/          # App control interfaces
│   └── system76_power/# system76-power CLI wrapper
├── workflows/         # App-specific test orchestration (moved out of harness)
│   └── system76_power/# CLI/GUI/profile/graphics transition workflows
├── tests/             # Pytest tests organized by app
│   └── system76-power/
└── docs/              # Detailed documentation
```

### Separation of Concerns

- **`harness/`** - Generic primitives that any app can use (screenshots, vision detection, input, artifacts, reboot handling). Includes `Workflow` base class and `UIWorkflow` for common UI patterns.
- **`handlers/`** - Low-level control of applications (e.g., wrapping `system76-power` CLI).
- **`workflows/`** - High-level test orchestration specific to an application (how to test profiles, graphics modes, etc.).
- **`tests/`** - Pytest test cases organized by application.

## Requirements

- Linux (Wayland or X11)
- Python 3.11+
- `dotool` (built/installed by setup)
- Ollama server with a multimodal model (e.g., `qwen3-vl:8b`) **or** a Strata (OpenAI-compatible) server serving a multimodal GGUF with mmproj
- Desktop environment: GNOME or COSMIC
- For reboot tests: sudo access (the run arms a narrow sudoers grant for its own
  privileged helper, and removes it again on exit; see
  [Reboot Handling](docs/reboot-handling.md))

## Setup

### 1. Initial Setup

```bash
./setup.sh
```

This will:
1. Detect OS/desktop environment and choose appropriate screenshot backend
2. Install system dependencies (including building `dotool`)
3. Create a Python virtual environment
4. Install Python dependencies
5. Prompt for configuration (LLM provider: Ollama or Strata, plus host/port/model)

### 2. Configure

Copy and edit the config file:
```bash
cp config.example.json config.json
```

```json
{
  "llm": {
    "provider": "ollama",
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
  }
}
```

`screenshot_tool` is left out on purpose: the screenshot backend is chosen from
`XDG_CURRENT_DESKTOP` (`cosmic-screenshot` on COSMIC, `gnome-dotool` on GNOME).
Set it to either name to override.

### 3. Run Tests

```bash
# Run all tests
./pytest.sh

# Run tests for a specific app
./pytest.sh system76-power

# Run a specific test file
./pytest.sh system76-power/test_cli_full.py

# Run with pytest filters
./pytest.sh -k "brightness"

# Clean old artifacts and run
./pytest.sh --clean

# Undo machine state left by an aborted run (passwordless sudo rule, autologin,
# resume units, idle/lock policy, run marker) and exit
./pytest.sh --cleanup

# Skip destructive/reboot tests
RUN_DESTRUCTIVE_TESTS=0 ./pytest.sh
```

### 4. Validation (local only — no hosted CI)

This project uses no GitHub Actions and no hosted CI of any kind.  Static validation of the tree runs on
your machine, twice over:

```bash
# once per clone: git starts validating every commit
./scripts/install_hooks.sh
```

`hooks/pre-commit` then compiles every digest-covered `.py` in memory, parses every digest-covered `.sh`
with `bash -n`, resolves every local import (fatal), and prints the name/attribute checkers as WARNINGs
without blocking on them.  It executes nothing from the tree and needs no venv.  `pytest.sh` repeats the
same gates at run time, plus the suite's witness-tool requirements.  See
[`docs/testing.md`](docs/testing.md) — "Validation Policy".

## How It Works

### Vision-Based UI Detection (Set-of-Mark)

1. **Capture screenshot** using desktop-appropriate tool
2. **Crop to active display** 
3. **Detect UI elements** with OpenCV (buttons, dropdowns, etc.)
4. **Annotate with numeric IDs** (Set-of-Mark)
5. **Ask LLM** which ID corresponds to the target element
6. **Parse response** and convert to normalized coordinates
7. **Click via dotool**

This approach is resilient to UI changes and works across different desktop environments.

### Workflow Pattern

Workflows inherit from `harness.workflows.Workflow` and return `WorkflowResult` objects:

```python
from workflows.system76_power import System76PowerCLIWorkflow

wf = System76PowerCLIWorkflow(artifacts=artifacts)
result = wf.query_profile()
print(result.success, result.summary)
```

Generic UI workflows are available in `harness.workflows.UIWorkflow` for building app-agnostic UI interactions.

### Artifacts

Each test run creates a timestamped directory under `artifacts/` containing:
- Screenshots
- LLM prompts/responses
- Test logs
- Manifest with test status
- Summary reports

## Adding a New Application

See [docs/adding-applications.md](docs/adding-applications.md) for detailed instructions on extending the framework for a new app.

## Documentation

- [Architecture Overview](docs/architecture.md) - Deep dive into framework design
- [Adding Applications](docs/adding-applications.md) - Guide to extending for new apps
- [Workflows](docs/workflows.md) - Workflow patterns and API
- [GUI Automation](docs/gui-automation.md) - Vision detection, Set-of-Mark, coordinates
- [Reboot Handling](docs/reboot-handling.md) - Reboot/resume mechanism
- [Testing Discrete GPU Power](docs/graphics-power-off.md) - The most hazardous
  checklist item: what the toggle really does, the guards it needs, and what the
  bundle keeps when it goes wrong
- [Testing on COSMIC](docs/cosmic-platform.md) - Why 12 items skip by design there,
  and what driving a Wayland-only desktop requires: finding the compositor socket,
  the panel's scale factor, and a lock screen no query can see
- [Configuration](docs/configuration.md) - Config options and environment variables
- [Testing Guide](docs/testing.md) - Writing and running tests
- [Checklist Coverage](docs/checklist-coverage.md) - Every upstream checklist item
  and the test that proves it

## License

See repository for license information.
