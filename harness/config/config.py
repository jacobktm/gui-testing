import json
import os
from pathlib import Path

__all__ = [
    "llm_config",
    "llm_timeout",
    "ollama_config",
    "strata_config",
    "get_screenshot_tool",
    "debug_artifacts",
]


def _config_path():
    return Path(__file__).resolve().parents[2] / 'config.json'


def debug_artifacts() -> bool:
    """Keep every intermediate frame in the run bundle, not only the ones a verdict rests on.

    Default off, and off is the right default: one panel auto-hide item archived **54 files** when every
    capture was moved into the bundle, and all but a handful were redundant crops of the same strip.  An
    artifact that is not evidence for something costs archive size, the audit's time, and review time, and it
    buries the frames that do matter.

    So a producer says which frame is a witness (`_shoot(..., evidence=True)`), and frames that are only
    working images stay in scratch until a failure flushes them.  Two ways to turn everything on when a
    perception loop is being tuned:

        GUI_TESTING_DEBUG_ARTIFACTS=1 pytest ...        # per run, no file edited
        "artifacts": {"debug": true}                    # in config.json, per box

    Either one is recorded in the run's `code_digest`-adjacent metadata, so a bundle with 400 frames and a
    bundle with 12 are not compared as if they were the same kind of run.
    """
    flag = os.environ.get("GUI_TESTING_DEBUG_ARTIFACTS", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    config_path = _config_path()
    if not config_path.exists():
        return False
    try:
        with open(config_path, "r", encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, ValueError):
        return False
    return bool((config.get("artifacts") or {}).get("debug", False))

def llm_config() -> dict:
    """Provider-aware LLM settings: {'provider', 'timeout', 'ollama', 'strata'}.

    The "llm" section names the active provider, sets the shared request
    policy, and holds each provider's connection settings:

        "llm": {
          "provider": "ollama",
          "timeout": 300,
          "ollama": {"REMOTE_OLLAMA_IP": ..., "REMOTE_OLLAMA_PORT": ..., "model": ...},
          "strata": {"host": ..., "port": ..., "model": ..., "api_key": optional}
        }

    ``timeout`` is deliberately outside the provider sections: one run has one
    reply budget no matter which server answers it.
    """
    config_path = _config_path()
    if not config_path.exists():
        print("ERROR: config file not found. Please run setup.sh")
        return {'provider': 'ollama', 'timeout': None, 'ollama': {}, 'strata': {}}
    with open(config_path, 'r', encoding='utf-8') as config_file:
        config = json.load(config_file)
    llm = config.get('llm') or {}
    return {
        'provider': llm.get('provider', 'ollama'),
        'timeout': llm.get('timeout'),
        'ollama': llm.get('ollama') or {},
        'strata': llm.get('strata') or {},
    }

def llm_timeout() -> float | None:
    """Configured reply budget in seconds, or ``None`` if unset.

    ``llm.timeout`` is the single knob. A key inside the selected provider's
    section is still accepted, for configs written before it was hoisted, but it
    is read the same way for every provider - a provider class never gets to
    have its own default.
    """
    llm = llm_config()
    provider_section = llm.get(llm['provider']) or {}
    for raw in (llm.get('timeout'), provider_section.get('timeout')):
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None

def ollama_config() -> dict:
    return llm_config()['ollama']

def strata_config() -> dict:
    return llm_config()['strata']

def get_screenshot_tool() -> str | None:
    config_path = _config_path()
    if not config_path.exists():
        return None
    try:
        with open(config_path, 'r', encoding='utf-8') as config_file:
            config = json.load(config_file)
        tool = config.get('screenshot_tool')
        if isinstance(tool, str):
            tool = tool.strip()
            if tool:
                return tool
    except Exception:
        pass
    return None
