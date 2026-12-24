#!/bin/bash
#
# Usage:
#   ./setup.sh            First-time setup: installs system deps, creates the
#                         venv, installs Python deps, and prompts for config.
#   ./setup.sh --update   Re-checks/reinstalls system deps and refreshes Python
#                         deps in the existing venv, then re-prompts for config
#                         fields using current values as defaults (blank = keep).

UPDATE_MODE=false
NEEDS_RELOGIN=false
for arg in "$@"; do
    case "$arg" in
        -u|--update) UPDATE_MODE=true ;;
        *)
            echo "Unknown argument: $arg" >&2
            echo "Usage: $0 [--update]" >&2
            exit 1
            ;;
    esac
done

# Run from the project root so relative paths (.venv, config.json) are stable.
cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

# dotool works on both Wayland and X11 (it drives the Linux uinput layer
# directly), so it is used universally and needs no config key. setup.sh just
# ensures it is built and installed.
DOTOOL_TAG="1.6"

# Determine the OS codename (e.g. jammy, noble) to pick release-specific tooling
if command -v lsb_release &> /dev/null; then
    OS_CODENAME=$(lsb_release -cs)
else
    OS_CODENAME=$(. /etc/os-release && echo "${VERSION_CODENAME:-unknown}")
fi

# Pick the screenshot tool from the desktop environment. Both GNOME releases
# (Pop!_OS 22.04, Ubuntu 26.04) use the Shift+Print shortcut through dotool, so
# they share one backend. Falls back to the OS codename when the session can't
# be determined (e.g. run over ssh / in a build context).
#
#   COSMIC (Pop!_OS 24.04)     -> cosmic-screenshot
#   GNOME (Pop!_OS 22.04 etc.) -> gnome-dotool
#   undetermined + jammy       -> gnome-dotool
#   undetermined + otherwise   -> cosmic-screenshot
SESSION_TYPE="${XDG_SESSION_TYPE,,}"
DESKTOP_ENV="${XDG_CURRENT_DESKTOP,,}"

if [[ "$DESKTOP_ENV" == *"cosmic"* ]]; then
    SCREENSHOT_TOOL="cosmic-screenshot"
elif [[ "$DESKTOP_ENV" == *"gnome"* ]]; then
    SCREENSHOT_TOOL="gnome-dotool"
elif [[ "$OS_CODENAME" == "jammy" ]]; then
    SCREENSHOT_TOOL="gnome-dotool"
else
    SCREENSHOT_TOOL="cosmic-screenshot"
fi

echo "Detected OS codename: $OS_CODENAME, session: ${SESSION_TYPE:-unknown}, desktop: ${DESKTOP_ENV:-unknown} -> screenshot tool: $SCREENSHOT_TOOL"

# ==============================================================================
# 1. VERIFY AND INSTALL MINIMUM PYTHON 3.11+
# ==============================================================================
TARGET_PYTHON=""

for version in 13 12 11; do
    if command -v "python3.${version}" &> /dev/null; then
        TARGET_PYTHON="python3.${version}"
        break
    fi
done

if [ -z "$TARGET_PYTHON" ] && command -v python3 &> /dev/null; then
    py_version=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
    major=$(echo "$py_version" | cut -d. -f1)
    minor=$(echo "$py_version" | cut -d. -f2)
    
    if [ "$major" -eq 3 ] && [ "$minor" -ge 11 ]; then
        TARGET_PYTHON="python3"
    fi
fi

if [ -z "$TARGET_PYTHON" ]; then
    # python3.11 is available in the standard repos (e.g. Pop!_OS 22.04) but is
    # not the default-installed version, so pull it in explicitly.
    echo "Python 3.11 or greater is not installed. Installing Python 3.11..."
    sudo apt update
    sudo apt install -y python3.11 python3.11-venv python3.11-dev
    TARGET_PYTHON="python3.11"
fi

echo "Using system execution host: $TARGET_PYTHON ($($TARGET_PYTHON --version))"

# ==============================================================================
# 2. CHECK AND INSTALL SYSTEM PACKAGES
# ==============================================================================
VENV_PACKAGE="${TARGET_PYTHON}-venv"
if [ "$TARGET_PYTHON" == "python3" ]; then
    VENV_PACKAGE="python3-venv"
fi

# The OCR language packs are named explicitly rather than left to `tesseract-ocr`'s dependency:
# measured 2026-12-21, a missing `tesseract-ocr-eng` makes every text-targeted check read an empty
# page, which looks like the product drawing nothing rather than like a setup gap, and it was
# discovered mid-run on a COSMIC box.  Both packages exist on 22.04 and 24.04 (measured with
# dpkg-query on both).
#
# Witness binaries for the COSMIC suite (wpctl/pactl/pw-play, nmcli, bluetoothctl, timedatectl,
# xdg-settings, cosmic-randr) are NOT listed here: their package names differ by release
# (`pw-play` <- pipewire-bin on 24.04, pipewire-tools on newer; no cosmic-randr on 22.04 at all).
# `scripts/check_setup.py --install --suite cosmic-settings` resolves the candidate apt actually
# has on this release, which is the difference between a report and a guess.
REQUIRED_PKGS=(python3-pip "$VENV_PACKAGE" jq libinput-tools python3-gi tesseract-ocr
               tesseract-ocr-eng tesseract-ocr-osd)

# dotool is built from source (pinned tag) rather than installed via apt,
# so pull in its build dependencies instead of the tool package itself.
REQUIRED_PKGS+=(git gcc golang-go libxkbcommon-dev scdoc)

MISSING_PKGS=()

for pkg in "${REQUIRED_PKGS[@]}"; do
    if ! dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "ok installed"; then
        MISSING_PKGS+=("$pkg")
    fi
done

# On first run (or in update mode) make sure all system packages are present
if [ ! -d .venv ] || [ "$UPDATE_MODE" == true ]; then
    if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
        echo "Installing missing dependencies: ${MISSING_PKGS[*]}"
        sudo apt update && sudo apt install -y "${MISSING_PKGS[@]}"
    else
        echo "All system dependencies already installed."
    fi
fi

# ==============================================================================
# 2b. BUILD DOTOOL FROM SOURCE (pinned tag)
# ==============================================================================
if [ ! -x /usr/local/bin/dotool ] || [ "$UPDATE_MODE" == true ]; then
    echo "Building dotool $DOTOOL_TAG from source..."
    # dotool is a Go program, and a fresh Pop!_OS box ships no Go toolchain.
    # Measured on Pop!_OS 26.04: the clone and ./build.sh ran, then died at
    # "./build.sh: 14: go: not found" / "dotool build failed.", so first-time setup
    # stopped there and left no dotool at all - every later GUI step then fails with a
    # symptom that points somewhere else entirely.  Install the toolchain here rather
    # than adding Go to REQUIRED_PKGS, so a box that already has dotool never pays for it.
    if ! command -v go >/dev/null 2>&1; then
        echo "No Go toolchain; installing golang-go so dotool can be built..."
        sudo apt-get install -y golang-go || {
            echo "Could not install golang-go. Install a Go toolchain and re-run setup.sh." >&2
            exit 1
        }
    fi
    DOTOOL_BUILD_DIR=$(mktemp -d)
    git clone --depth 1 --branch "$DOTOOL_TAG" \
        https://git.sr.ht/~geb/dotool "$DOTOOL_BUILD_DIR/dotool"
    (
        cd "$DOTOOL_BUILD_DIR/dotool" || exit 1
        ./build.sh || exit 1
        sudo ./build.sh install || exit 1
    ) || { echo "dotool build failed." >&2; rm -rf "$DOTOOL_BUILD_DIR"; exit 1; }
    rm -rf "$DOTOOL_BUILD_DIR"

    # Activate the shipped udev rule so /dev/uinput is group-accessible
    sudo udevadm control --reload
    sudo udevadm trigger

    # dotool needs write access to /dev/uinput, granted to the 'input' group.
    # Membership changes only take effect on a fresh session (see end of script).
    sudo groupadd -f input
    if ! id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
        sudo usermod -aG input "$USER"
        NEEDS_RELOGIN=true
    fi

    # Optional long-running instance so each test needn't re-register the
    # virtual device. Runs as a user service (a system service would run as
    # root and create a socket the user can't reach).
    mkdir -p "$HOME/.config/systemd/user"
    cat > "$HOME/.config/systemd/user/dotoold.service" <<'EOF'
[Unit]
Description=dotool input daemon

[Service]
ExecStart=/usr/local/bin/dotoold
Restart=on-failure

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable --now dotoold 2>/dev/null || true
    echo "dotool $DOTOOL_TAG built and installed."
else
    echo "dotool already installed at /usr/local/bin/dotool (skipping build)."
fi

# PyGObject (python3-gi) is installed system-wide via apt, so the venv must be
# able to see system site packages to import `gi`.
if [ ! -d .venv ]; then
    $TARGET_PYTHON -m venv --system-site-packages .venv
elif ! grep -q "include-system-site-packages = true" .venv/pyvenv.cfg; then
    sed -i 's/include-system-site-packages = false/include-system-site-packages = true/' .venv/pyvenv.cfg
fi

# Every Python dependency the harness imports is declared in pyproject.toml, so one editable
# install is enough.  Until 2026-12-21 OpenCV was installed by an ad-hoc `pip install -U pytest
# opencv-python` line below instead, which meant `pip install -e .[dev]` on a fresh box produced a
# venv where `from harness.gui.set_of_mark import ...` failed on `import cv2` - a missing-dependency
# error arriving as a set-of-mark traceback.  Measured on the lab boxes: opencv-python 5.1.0.95,
# numpy 2.4.6 (22.04) / 2.5.5 (24.04), pillow 13.0.0.
. .venv/bin/activate
if [ "$UPDATE_MODE" == true ]; then
    echo "Update mode: refreshing pip and Python dependencies..."
    python3 -m pip install -U pip
    python3 -m pip install -U -e ".[dev]"
elif [ ! -f .venv/.deps_installed ]; then
    python3 -m pip install -U pip
    python3 -m pip install -e ".[dev]"
    touch .venv/.deps_installed
fi

# ==============================================================================
# 3. CONFIGURE FILE READS AND WRITES
# ==============================================================================
CONFIG_JSON_FILE="config.json"
CONFIG_JSON="{}"

if [[ -f "$CONFIG_JSON_FILE" ]]; then
    echo "Found existing '$CONFIG_JSON_FILE'. Checking nested values..."
    CONFIG_JSON=$(jq '.' "$CONFIG_JSON_FILE" 2>/dev/null || echo "{}")
fi

is_populated() {
    local path="$1"
    local value
    value=$(echo "$CONFIG_JSON" | jq -r "$path // empty")
    [[ -n "$value" ]]
}

# One setup answer, read safely whether or not anyone is sitting at a terminal.
#
# This script is also driven over ssh while a machine is being prepared, and a
# keystroke feed aimed at a sudo prompt is indistinguishable from an answer:
# driving it that way on 2026-12-11 wrote the test machine's password into
# config.json as the LLM host, port and model, and the damage only surfaced
# hours later as vision failures.  So with no terminal attached, values come
# from the environment (named per setting below) or from what config.json
# already holds - never from the pipe.  Anything still missing is reported and
# config.json is left unwritten instead of being filled with blanks.
NEEDS_CONFIG=false
prompt_value() {
    local target="$1" label="$2" env_name="$3" current="$4" default="$5" optional="$6" value=""
    if [ -t 0 ]; then
        read -p "Enter ${label} [${current:-${default:-none}}]: " value
        value="${value:-${current:-$default}}"
    else
        value="${!env_name:-${current:-$default}}"
        [ -n "$value" ] && echo "-> ${label}: ${value} (non-interactive)" >&2
    fi
    if [ -z "$value" ] && [ "$optional" != "optional" ]; then
        echo "-> NOT CONFIGURED: ${label}; set \$${env_name} or run ./setup.sh at a terminal." >&2
        NEEDS_CONFIG=true
    fi
    printf -v "$target" '%s' "$value"
}

echo "=== LLM Provider Configuration Check ==="
cur_provider=$(echo "$CONFIG_JSON" | jq -r '.llm.provider // empty')

if [ "$UPDATE_MODE" == true ]; then
    prompt_value llm_provider "LLM Provider (ollama/strata)" GUI_TESTING_LLM_PROVIDER "$cur_provider" ollama
else
    if is_populated ".llm.provider"; then
        llm_provider="$cur_provider"
        echo "-> LLM provider already populated: $llm_provider"
    else
        prompt_value llm_provider "LLM Provider (ollama/strata)" GUI_TESTING_LLM_PROVIDER "$cur_provider" ollama
    fi
fi

case "$llm_provider" in
    ollama|strata) ;;
    *)
        echo "-> Unknown provider '$llm_provider'; using ollama."
        llm_provider="ollama"
        ;;
esac

# The reply budget belongs to the LLM layer, not to a provider: one run has one
# budget no matter which server answers. It is worth asking about because
# guessing it low is not merely slow - a timed-out request is an empty detection
# response, and when a detection's retries run out the run records a wrong
# verdict instead of a skipped check.
DEFAULT_LLM_TIMEOUT=300
cur_timeout=$(echo "$CONFIG_JSON" | jq -r '.llm.timeout // empty')

if [ "$UPDATE_MODE" == true ]; then
    prompt_value llm_timeout "per-request LLM reply budget in seconds" GUI_TESTING_LLM_TIMEOUT "$cur_timeout" "$DEFAULT_LLM_TIMEOUT"
else
    if is_populated ".llm.timeout"; then
        llm_timeout="$cur_timeout"
        echo "-> LLM reply budget already populated: ${llm_timeout}s"
    else
        prompt_value llm_timeout "per-request LLM reply budget in seconds" GUI_TESTING_LLM_TIMEOUT "$cur_timeout" "$DEFAULT_LLM_TIMEOUT"
    fi
fi

case "$llm_timeout" in
    ''|*[!0-9]*)
        echo "-> LLM reply budget must be a whole number of seconds; using $DEFAULT_LLM_TIMEOUT."
        llm_timeout="$DEFAULT_LLM_TIMEOUT"
        ;;
esac
if [ "$llm_timeout" -lt 10 ]; then
    echo "-> ${llm_timeout}s is too short to wait for a vision reply; using $DEFAULT_LLM_TIMEOUT."
    llm_timeout="$DEFAULT_LLM_TIMEOUT"
fi
echo "-> LLM reply budget: ${llm_timeout}s per request (retries wait longer; see docs/configuration.md)."

# Only the selected provider's settings are prompted for and stored.
ollama_ip="" ; ollama_port="" ; ollama_model=""
strata_host="" ; strata_port="" ; strata_model="" ; strata_api_key=""

if [ "$llm_provider" == "ollama" ]; then
    cur_ip=$(echo "$CONFIG_JSON" | jq -r '.llm.ollama.REMOTE_OLLAMA_IP // empty')
    cur_port=$(echo "$CONFIG_JSON" | jq -r '.llm.ollama.REMOTE_OLLAMA_PORT // empty')
    cur_model=$(echo "$CONFIG_JSON" | jq -r '.llm.ollama.model // empty')

    if [ "$UPDATE_MODE" == true ]; then
        prompt_value ollama_ip "Remote Ollama IP" GUI_TESTING_OLLAMA_IP "$cur_ip" ""
        prompt_value ollama_port "Remote Ollama Port" GUI_TESTING_OLLAMA_PORT "$cur_port" 11434
        prompt_value ollama_model "Ollama Model Name" GUI_TESTING_OLLAMA_MODEL "$cur_model" ""
    else
        if is_populated ".llm.ollama.REMOTE_OLLAMA_IP"; then
            ollama_ip="$cur_ip"
            echo "-> Ollama IP already populated: $ollama_ip"
        else
            prompt_value ollama_ip "Remote Ollama IP" GUI_TESTING_OLLAMA_IP "$cur_ip" ""
        fi

        if is_populated ".llm.ollama.REMOTE_OLLAMA_PORT"; then
            ollama_port="$cur_port"
            echo "-> Ollama Port already populated: $ollama_port"
        else
            prompt_value ollama_port "Remote Ollama Port" GUI_TESTING_OLLAMA_PORT "$cur_port" 11434
        fi

        if is_populated ".llm.ollama.model"; then
            ollama_model="$cur_model"
            echo "-> Ollama Model already populated: $ollama_model"
        else
            prompt_value ollama_model "Ollama Model Name" GUI_TESTING_OLLAMA_MODEL "$cur_model" ""
        fi
    fi
else
    cur_host=$(echo "$CONFIG_JSON" | jq -r '.llm.strata.host // empty')
    cur_port=$(echo "$CONFIG_JSON" | jq -r '.llm.strata.port // empty')
    cur_model=$(echo "$CONFIG_JSON" | jq -r '.llm.strata.model // empty')
    cur_key=$(echo "$CONFIG_JSON" | jq -r '.llm.strata.api_key // empty')

    if [ "$UPDATE_MODE" == true ]; then
        prompt_value strata_host "Strata Server Host" GUI_TESTING_STRATA_HOST "$cur_host" ""
        prompt_value strata_port "Strata Server Port" GUI_TESTING_STRATA_PORT "$cur_port" 8080
        prompt_value strata_model "Strata Model Name" GUI_TESTING_STRATA_MODEL "$cur_model" ""
        prompt_value strata_api_key "Strata API Key" GUI_TESTING_STRATA_API_KEY "$cur_key" "" optional
    else
        if is_populated ".llm.strata.host"; then
            strata_host="$cur_host"
            echo "-> Strata host already populated: $strata_host"
        else
            prompt_value strata_host "Strata Server Host" GUI_TESTING_STRATA_HOST "$cur_host" ""
        fi

        if is_populated ".llm.strata.port"; then
            strata_port="$cur_port"
            echo "-> Strata port already populated: $strata_port"
        else
            prompt_value strata_port "Strata Server Port" GUI_TESTING_STRATA_PORT "$cur_port" 8080
        fi

        if is_populated ".llm.strata.model"; then
            strata_model="$cur_model"
            echo "-> Strata model already populated: $strata_model"
        else
            prompt_value strata_model "Strata Model Name" GUI_TESTING_STRATA_MODEL "$cur_model" ""
        fi

        if is_populated ".llm.strata.api_key"; then
            strata_api_key="$cur_key"
            echo "-> Strata API key already populated"
        else
            prompt_value strata_api_key "Strata API Key" GUI_TESTING_STRATA_API_KEY "$cur_key" "" optional
        fi
    fi
fi

if [ "$llm_provider" == "ollama" ]; then
    PROVIDER_JSON=$(jq -n \
      --arg provider "$llm_provider" \
      --argjson llm_timeout "$llm_timeout" \
      --arg ip "$ollama_ip" \
      --arg port "$ollama_port" \
      --arg model "$ollama_model" \
      '{
        llm: {
          provider: $provider,
          timeout: $llm_timeout,
          ollama: {
            REMOTE_OLLAMA_IP: $ip,
            REMOTE_OLLAMA_PORT: $port,
            model: $model
          }
        }
      }')
else
    PROVIDER_JSON=$(jq -n \
      --arg provider "$llm_provider" \
      --argjson llm_timeout "$llm_timeout" \
      --arg host "$strata_host" \
      --arg port "$strata_port" \
      --arg model "$strata_model" \
      --arg api_key "$strata_api_key" \
      '{
        llm: {
          provider: $provider,
          timeout: $llm_timeout,
          strata: (({ host: $host, port: $port, model: $model }
                   + (if $api_key == "" then {} else { api_key: $api_key } end))
                  )
        }
      }')
fi

CONFIG_JSON=$(jq -n \
  --argjson existing "$CONFIG_JSON" \
  --argjson provider_json "$PROVIDER_JSON" \
  '$existing * $provider_json')

echo "=== Screenshot Configuration Check ==="

# Build the set of fields this script manages. Any option that is no longer
# produced here (e.g. a dropped tool's settings) is intentionally absent.
MANAGED_JSON=$(jq -n \
  --argjson provider_json "$PROVIDER_JSON" \
  --arg screenshot_tool "$SCREENSHOT_TOOL" \
  '$provider_json + { screenshot_tool: $screenshot_tool }')

if [ "$UPDATE_MODE" == true ]; then
    # Update mode: redetect and replace with the managed set, pruning dropped options.
    PRUNED=$(jq -n \
      --argjson existing "$CONFIG_JSON" \
      --argjson managed "$MANAGED_JSON" \
      '($existing | keys) - ($managed | keys) | if length > 0 then join(", ") else empty end')
    if [[ -n "$PRUNED" ]]; then
        echo "-> Pruning dropped config options: $PRUNED"
    fi
    CONFIG_JSON="$MANAGED_JSON"
else
    # First-time mode: keep any unrecognized keys, apply managed values on top.
    CONFIG_JSON=$(jq -n \
      --argjson existing "$CONFIG_JSON" \
      --argjson managed "$MANAGED_JSON" \
      '$existing * $managed')
fi

# A config.json missing its endpoint is worse than no config.json at all: an
# empty host parses fine and only announces itself as vision failures partway
# through a run, hours and dozens of reboots after setup.
if [ "$NEEDS_CONFIG" == true ]; then
    echo "-----------------------------------" >&2
    echo "LLM endpoint incomplete; $CONFIG_JSON_FILE NOT written." >&2
    echo "Run ./setup.sh at a terminal, or export the variables named above" >&2
    echo "(GUI_TESTING_LLM_PROVIDER, GUI_TESTING_STRATA_HOST/_PORT/_MODEL," >&2
    echo " GUI_TESTING_OLLAMA_IP/_PORT/_MODEL) and run it again." >&2
    exit 1
fi

echo "-> Saving screenshot tool ($SCREENSHOT_TOOL) to configuration..."

echo "$CONFIG_JSON" | jq '.' > "$CONFIG_JSON_FILE"
echo "-----------------------------------"
echo "Current state of $CONFIG_JSON_FILE:"
cat "$CONFIG_JSON_FILE"

if [ "$NEEDS_RELOGIN" == true ]; then
    echo ""
    echo "Added '$USER' to the 'input' group so dotool can access /dev/uinput."
    echo "This only takes effect after a fresh login session."
    if [ -t 0 ]; then
        read -r -p "Reboot now to apply? [y/N] " reboot_ans
    else
        # Driven over ssh: whatever is on stdin belongs to whatever prompt is
        # live, so never read an answer that was not typed.
        echo "Reboot now to apply? [y/N] (no terminal attached, taking the default: n)"
        reboot_ans="n"
    fi
    if [[ "${reboot_ans,,}" == "y" || "${reboot_ans,,}" == "yes" ]]; then
        echo "Rebooting..."
        sudo reboot
    else
        echo "Skipped. Log out and back in (or reboot) before running the tests."
    fi
fi

# A freshly installed COSMIC box cannot take a screenshot at all until the portal's screenshot
# permission is settled: the core asks an on-screen Access dialog, nobody answers it over ssh, the
# dialog times out, and every capture comes back as "Portal request didn't succeed: Other".  That
# was measured on both lab boxes on 2026-12-24 after they were reinstalled that morning - the first
# symptom of a finished setup was that nothing could see the screen, which is exactly what this
# script's checks exist to prevent.  Granting it here, and proving it with a capture, means a setup
# that prints success has actually got working pixels.
if [ "$DESKTOP_ENV" == "COSMIC" ] || [ "$SCREENSHOT_TOOL" == "cosmic-screenshot" ]; then
    echo "-----------------------------------"
    echo "Granting the portal screenshot permission..."
    bash scripts/grant_screenshot_permission.sh ||
        echo "-> capture is still blocked on this box; tests that need pixels will not run." >&2
fi

# ==============================================================================
# 4. REPORT WHAT THIS BOX STILL CANNOT RUN
#
# Setup ending "successfully" is not the same as a box being able to run every item: a suite's
# witnesses (wpctl, nmcli, cosmic-randr, the English OCR pack) are part of that suite, and when one
# is absent the item that asserts on it reads an empty answer.  Measured twice: no tesseract eng
# pack made a COSMIC page read as blank, and no wpctl made a volume item's witness empty.  Printing
# the gap here, per suite, is what turns those into "box incomplete" instead of "product broken".
# ==============================================================================
if [[ -f config.json ]] && jq -e '.llm' config.json >/dev/null 2>&1; then
    echo "-----------------------------------"
    echo "Checking suite requirements on this box..."
    .venv/bin/python3 scripts/check_setup.py --suite system76-power --suite cosmic-settings
    SETUP_STATUS=$?
    if [ "$SETUP_STATUS" -ne 0 ]; then
        echo ""
        echo "Some required tools are missing (exit $SETUP_STATUS). To install what apt has for this"
        echo "release: ./setup.sh --update or scripts/check_setup.py --install --suite <suite>."
        echo "Items whose witnesses are missing report as skipped/unrunnable rather than passing."
    fi
fi
