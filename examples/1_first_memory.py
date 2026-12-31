"""Example 1: teach two places, ask about a third reading, correct a mistake.

    python examples/1_first_memory.py

The memory lives in a temporary folder, so you can run this as often as you like.
"""

from tempfile import TemporaryDirectory

from location_agent import Agent

with TemporaryDirectory() as folder:
    agent = Agent(runtime_dir=folder)

    # Brightness runs from 0 (dark) to 1 (bright).
    agent.learn_scalar(0.25, "kitchen")
    agent.learn_scalar(0.32, "hallway")

    guess = agent.recognize_scalar(0.28)
    print(f"0.28 looks like: {guess.label} ({guess.confidence:.0%} sure)")

    # That was the hallway, so correct it. The kitchen keeps what it learned.
    assert guess.location_id is not None
    agent.correct_scalar(0.28, guess.location_id, "hallway")

    guess = agent.recognize_scalar(0.28)
    print(f"after correcting: {guess.label} ({guess.confidence:.0%} sure)")
    print(f"why: {agent.explain_scalar(0.28)['reason']}")

    print(f"0.90 is known: {agent.recognize_scalar(0.9).is_known}")
