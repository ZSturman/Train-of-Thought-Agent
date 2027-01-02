# Setup and commands

You can [try the agent in your browser](https://zsturman.github.io/Train-of-Thought-Agent/) without any of this.

## Install

Pick one. All of them are free, and none needs an account.

| If you… | Run | Then use |
| --- | --- | --- |
| want to try it once | `uvx tot-agent demo` | `uvx tot-agent …` |
| want to keep it, with [uv](https://docs.astral.sh/uv/getting-started/installation/) | `uv tool install tot-agent` | `tot …` |
| want to keep it, with [pipx](https://pipx.pypa.io/stable/installation/) | `pipx install tot-agent` | `tot …` |
| are writing a Python program | `pip install tot-agent` in your virtual environment | `from location_agent import Agent` |

It works on macOS, Windows and Linux with Python 3.10 or newer. uv downloads a suitable Python by itself; for pipx and pip you need [Python](https://www.python.org/downloads/) first.

**Update:** `uv tool upgrade tot-agent` or `pipx upgrade tot-agent`. Memories from older versions are converted when you open them, and a dated copy of the old file is kept.

**Remove:** `uv tool uninstall tot-agent` or `pipx uninstall tot-agent`. Your memory folder stays until you delete it.

## Commands

| Command | What it does |
| --- | --- |
| `tot demo` | A one-minute tour. Saves nothing. |
| `tot ui` | Opens the visual version in your browser. Only your computer can reach it. |
| `tot` | A conversation in the terminal. |
| `tot --reset` | Forgets everything, keeps a dated backup, and exits. |
| `tot --help` | Lists every option. |

Useful options: `--memory FOLDER` keeps the memory somewhere else, `--port 9000` changes the address of `tot ui`, `--no-browser` stops it from opening a window, and `--quiet` gives short, stable prompts for scripts.

### Restore a browser memory

In the development build of the browser demo, **Download** saves a copy of your memory as a JSON file. To use a copy, choose **Restore memory**, select the file, and confirm **Restore**. This replaces the memory in that browser. Download the current memory first if you want to keep it.

The file stays on your device. Restore accepts memory exports in the current format up to 5 MiB, including exports from `tot ui`. If the file is damaged, uses a different format, or exceeds the browser's available storage, the current memory stays in place.

### In the conversation

| Type | To |
| --- | --- |
| `0.25` | show it a brightness from 0 (dark) to 1 (bright) |
| `sense photo.jpg` | show it a file; it recognizes that exact file next time |
| `why` | hear the reason for its last guess (`why 0.3` explains any value) |
| `inspect` | see every place it knows |
| `rename`, `alias`, `forget kitchen`, `reset` | fix what it remembers |
| `contain`, `overlap`, `unlink`, `context` | say how places fit together |
| `cancel` | go back from any question |
| `help`, `quit` | see all commands, or leave |

## Where the memory is kept

The `tot` command uses the first of these that applies:

1. the folder given with `--memory`
2. the folder in the `TOT_HOME` environment variable
3. a `runtime` folder in the current folder, if it already contains a memory (older versions put it there)
4. `.tot-agent` in your home folder

The folder holds two files. `location_memory.json` is what the agent knows. `agent_events.jsonl` is a diary with one line for everything that happened. Both can contain place names and file paths, so treat them as private. Forgetting a place removes it from the first file; the diary still mentions it. Deleting the folder makes the agent start over.

In Python, `Agent()` uses `./runtime`; give `Agent(runtime_dir="…")` to choose.

## Work on the code

```bash
git clone https://github.com/ZSturman/Train-of-Thought-Agent.git
cd Train-of-Thought-Agent
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

[Contributing](CONTRIBUTING.md) explains the other checks.
