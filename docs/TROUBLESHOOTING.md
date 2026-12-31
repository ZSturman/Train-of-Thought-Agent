# Troubleshooting

## Installing and starting

| What you see | Why | What to do |
| --- | --- | --- |
| `uvx: command not found` | The terminal was open while uv was installed | Close it and open a new one |
| `tot: command not found` | The folder with installed tools is not on your path | Run `uv tool update-shell` or `pipx ensurepath`, then open a new terminal |
| `No matching distribution found for tot-agent` | Python is older than 3.10 | Use `uvx tot-agent`, which brings its own Python, or update Python |
| `externally-managed-environment` | Your system protects its own Python | Use uv or pipx instead of `pip install` |
| `No module named location_agent` in a copy of the repository | The package is not installed yet | Run `pip install -e .` in a virtual environment first |

## The visual version

| What you see | What to do |
| --- | --- |
| No browser window opens | Copy the address that `tot ui` prints into your browser |
| "Port 8765 is not available" | Nothing is wrong: another program uses it, and `tot ui` picked a free one |
| "The agent has stopped" | Run `tot ui` again, then reload the page |
| The online demo says it could not start | It needs an internet connection and a recent browser. Reload, or run `uvx tot-agent ui` |
| The online demo forgot everything | It keeps its memory in the browser. Private windows and clearing site data remove it |

## The memory file

If the agent can't read its memory, it stops and leaves the file untouched.

| Message | What to do |
| --- | --- |
| the memory file is damaged | `tot --reset` sets it aside under a dated name and starts fresh. Your data is still in that file |
| this memory was saved by a newer version | Update: `uv tool upgrade tot-agent` or `pipx upgrade tot-agent` |
| Permission denied | Choose a folder you can write to: `tot --memory my-agent` |

**It forgot everything:** the agent is probably using another folder. The first screen of `tot` shows which file it uses, and [setup](SETUP.md#where-the-memory-is-kept) explains how it chooses.

**To undo a reset:** find the newest `location_memory.backup-….json` in the memory folder and rename it to `location_memory.json`.

## Its guesses

| What happens | Why |
| --- | --- |
| It confuses two rooms | They are about equally bright, and brightness is its only sense |
| It doesn't know a room you taught it | The light is more than 0.05 away from every example. Teach it that brightness too |
| It guesses one place for nearly everything | One example was far from the others, so the place covers everything in between. `forget` the place and teach it again |
| It doesn't recognize an edited copy of a photo | `sense` recognizes only the exact same file. The visual version compares average brightness instead |

`why` in the terminal, or the line under a guess in the visual version, gives the reason for each guess.

## Still stuck?

[Open an issue](https://github.com/ZSturman/Train-of-Thought-Agent/issues) with the command you ran, what it printed, and the output of `tot --version`. Leave out place names or file paths you want to keep private.
