# Train of Thought Agent

Teach a small agent to recognize places. It guesses, you correct it, and you can look inside everything it remembers.

**[Try it in your browser](https://zsturman.github.io/Train-of-Thought-Agent/)**. There is nothing to install and no account, and what you teach it stays in your browser.

Use **Download** in the browser demo to keep a copy of your memory. See the [memory guide](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/SETUP.md#restore-a-browser-memory) for how to restore a copy in development builds.

![The agent guesses that a dim room is the hallway, says how sure it is and why, and shows its memory as a row of examples from dark to bright](https://raw.githubusercontent.com/ZSturman/Train-of-Thought-Agent/main/docs/images/page.png)

## What it does

The agent has one sense: how bright a place is, as a number from 0 (dark) to 1 (bright).

1. **You teach it.** "0.25 is the kitchen."
2. **It guesses.** Show it 0.26 and it says kitchen, how sure it is, and why.
3. **You correct it.** Say "no, that's the hallway" and it files that brightness under the hallway. The kitchen keeps its name and its other examples.
4. **You check its memory.** Every place, example and correction is visible, and you can rename or remove any of it.

There is no neural network and no connection to an AI service. The same lessons always give the same answers.

## What you can use it for

- **See how learning from correction works.** It is small enough to understand completely, which makes it useful in a class or for your own curiosity.
- **Give names to sensor readings.** Any single reading scaled to 0–1 works: a light sensor that tells "lamp on" from "daylight", for example. [Example 2](https://github.com/ZSturman/Train-of-Thought-Agent/tree/main/examples#2-a-light-sensor-log) does this with a sensor log.
- **Build on a memory you can inspect.** Developers can use it as a Python library or a web service.

## What it can't do

- It does not understand pictures. A photo becomes one number, its average brightness. In the terminal, `sense photo.jpg` recognizes only that exact file.
- It can't tell apart two places that are equally bright.
- The page is tested in the Chromium, Firefox and WebKit desktop engines, and by touch in Safari on an iPhone and iPad. Physical Android devices have not been tested.
- It is an early research project, not a navigation or security product. The names and formats may still change before version 1.0.

## Run it on your computer

You need a terminal and [uv](https://docs.astral.sh/uv/getting-started/installation/), a free tool that also takes care of Python. Then:

```bash
uvx tot-agent demo
```

shows a one-minute tour, and

```bash
uvx tot-agent ui
```

opens the visual version in your browser. It runs on your computer only. Press Ctrl+C in the terminal to stop it.

To install it for good, use `uv tool install tot-agent` or `pipx install tot-agent`. You then have the shorter command `tot`: `tot demo`, `tot ui`, or just `tot` to talk to it in the terminal. An installed copy also works without an internet connection. The [setup guide](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/SETUP.md) covers other ways to install, updating, removing it, and where the memory is kept.

## A first conversation

This is `tot` in the terminal. You type what follows each colon.

```text
Brightness (0 to 1), or a command: 0.25
I don't know this place yet.
What is this place called? kitchen
Learned: 0.25 is kitchen. Try a nearby number to see me guess.

Brightness (0 to 1), or a command: 0.32
I don't know this place yet.
What is this place called? hallway
Learned: 0.32 is hallway. Try a nearby number to see me guess.

Brightness (0 to 1), or a command: 0.28
I think this is kitchen (70% sure).
Is that right? (yes/no): no
Thanks for telling me. Where are we, then?
What is this place called? hallway
Got it: 0.28 is hallway, not kitchen. I still know kitchen.

Brightness (0 to 1), or a command: why
For 0.28 I compared every place I know. I only accept a match within 0.05; closer means more sure.
  hallway: 0 away (closest example 0.28), 100% sure
  kitchen: 0.03 away (closest example 0.25), 70% sure
```

Type `help` for everything else it can do and `quit` to leave. It remembers what you taught it for next time.

## Use it from Python

```bash
pip install tot-agent
```

```python
from location_agent import Agent

agent = Agent(runtime_dir="my-agent")  # the memory is a file in this folder
agent.learn_scalar(0.25, "kitchen")

guess = agent.recognize_scalar(0.253)
print(guess.label, guess.confidence)
print(agent.explain_scalar(0.253)["reason"])
```

```text
kitchen 0.97
0.253 is 0.003 away from kitchen (closest example 0.25); I accept matches within 0.05.
```

The library needs Python 3.10 or newer and has no other dependencies.

## Examples

| Example | What it shows |
| --- | --- |
| [1. A first memory](https://github.com/ZSturman/Train-of-Thought-Agent/tree/main/examples#1-a-first-memory) | Teach, guess, correct and explain in a few lines |
| [2. A light-sensor log](https://github.com/ZSturman/Train-of-Thought-Agent/tree/main/examples#2-a-light-sensor-log) | Learn rooms from a CSV file and measure how often it is right |
| [3. A photo tool](https://github.com/ZSturman/Train-of-Thought-Agent/tree/main/examples#3-a-photo-tool-with-a-lasting-memory) | A small program with its own sense and a memory that lasts |

Each comes with the exact output to expect.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| `uvx: command not found` | Close and reopen the terminal after installing uv. |
| `tot: command not found` | Run `pipx ensurepath` (or `uv tool update-shell`) and reopen the terminal. |
| It says it can't use the memory file | It has changed nothing. `tot --reset` sets the file aside and starts fresh. |
| It forgot everything | It may be using another folder. The first screen of `tot` shows which one. |

More in [troubleshooting](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/TROUBLESHOOTING.md). If you are still stuck, [open an issue](https://github.com/ZSturman/Train-of-Thought-Agent/issues).

## Going deeper

- [Setup and commands](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/SETUP.md)
- [How it works inside](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/TECHNICAL.md)
- [Python library and web service](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/api.md), and [writing a sensor plugin](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/plugins.md)
- [What changed](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/CHANGELOG.md), [what is next](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/TODO.md) and the [long-range research plan](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/PROJECT_ROADMAP.md)
- [Contributing](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/docs/CONTRIBUTING.md) and [reporting a security problem](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/SECURITY.md)

The long-range aim is an agent whose memory grows from what people and sensors tell it, and stays open to inspection and repair. Recognizing places by brightness is the first step.

Free and open source under the [Apache 2.0 license](https://github.com/ZSturman/Train-of-Thought-Agent/blob/main/LICENSE).
