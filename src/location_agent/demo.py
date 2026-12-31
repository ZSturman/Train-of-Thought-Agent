"""``tot demo``: a one-minute tour using the real agent and a throwaway memory."""

from __future__ import annotations

import tempfile
from collections.abc import Callable

from location_agent.agent import Agent


def run_demo(output: Callable[[str], None] = print) -> None:
    """Teach, guess, correct, and explain, printing each step."""
    with tempfile.TemporaryDirectory() as folder:
        agent = Agent(runtime_dir=folder)

        output("Train of Thought Agent: a short tour\n")
        output("The agent has one sense: brightness, from 0 (dark) to 1 (bright).")
        output("It starts out knowing nothing.\n")

        output("1. Teach it two places")
        for value, name in ((0.25, "kitchen"), (0.32, "hallway")):
            agent.learn_scalar(value, name)
            output(f"   you:   {value} is the {name}")

        output("\n2. Show it a brightness it has never seen")
        _show_guess(agent, 0.26, output)

        output("\n3. Correct it when it is wrong")
        _show_guess(agent, 0.28, output)
        guess = agent.recognize_scalar(0.28)
        if guess.location_id is not None:
            agent.correct_scalar(0.28, guess.location_id, "hallway")
        output("   you:   no, that is the hallway")
        _show_guess(agent, 0.28, output)

        output("\n4. It says so when it does not know")
        _show_guess(agent, 0.9, output)

        output("\n5. Look inside its memory: nothing is hidden")
        for place in agent.inspect()["locations"]:
            low, high = place["span_min"], place["span_max"]
            brightness = f"{low:g}" if low == high else f"{low:g} to {high:g}"
            output(
                f"   {place['canonical_name']}: brightness {brightness}, "
                f"examples: {place['observation_count']}, "
                f"wrong guesses: {place['incorrect_count']}"
            )

    output("\nThat was the real agent; its memory has been thrown away.")
    output("Your turn:")
    output("   tot ui      in your browser, with pictures")
    output("   tot         here in the terminal")


def _show_guess(agent: Agent, value: float, output: Callable[[str], None]) -> None:
    result = agent.recognize_scalar(value)
    if result.is_known:
        output(f"   agent: {value} looks like the {result.label} ({result.confidence:.0%} sure)")
    else:
        output(f"   agent: I don't know {value}")
    output(f"          why? {agent.explain_scalar(value)['reason']}")
