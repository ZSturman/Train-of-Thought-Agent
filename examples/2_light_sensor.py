"""Example 2: learn rooms from a light-sensor log, then see how often it is right.

    python examples/2_light_sensor.py
    python examples/2_light_sensor.py my_log.csv

The log needs the columns ``day``, ``time``, ``place`` and ``lux``. The agent is
taught with the first day. On every later day it guesses first and is corrected
when it is wrong. ``data/light_log.csv`` is made-up data for trying this out.
"""

import csv
import math
import sys
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from location_agent import Agent

SAMPLE = Path(__file__).parent / "data" / "light_log.csv"


def brightness(lux: float) -> float:
    """Squeeze lux (moonlight is below 1, full sun about 100,000) into 0 to 1.

    Eyes and cameras respond to ratios rather than differences, hence the logarithm.
    """
    return round(min(1.0, math.log10(1 + max(0.0, lux)) / 5), 3)


def main(path: Path) -> None:
    with path.open(newline="", encoding="utf-8") as log:
        rows = list(csv.DictReader(log))
    days = [(day, list(readings)) for day, readings in groupby(rows, key=lambda row: row["day"])]

    with TemporaryDirectory() as folder:
        agent = Agent(runtime_dir=folder)

        first_day, lessons = days[0]
        with agent.batch():  # write the memory file once instead of after every lesson
            for row in lessons:
                agent.learn_scalar(brightness(float(row["lux"])), row["place"])
        print(f"{first_day}: taught {len(lessons)} readings")

        for day, readings in days[1:]:
            right = 0
            print(f"\n{day}: guess first, then correct")
            for row in readings:
                value, place = brightness(float(row["lux"])), row["place"]
                guess = agent.recognize_scalar(value)
                if guess.label == place:
                    right += 1
                    continue
                print(
                    f"  {row['time']}  {row['lux']:>6} lux  {place}, not {guess.label or 'known'}"
                )
                if guess.location_id is None:
                    agent.learn_scalar(value, place)
                else:
                    agent.correct_scalar(value, guess.location_id, place)
            print(f"  right {right} times out of {len(readings)}")

        print("\nwhat it learned (brightness 0 to 1)")
        for place in sorted(agent.inspect()["locations"], key=lambda place: place["span_min"]):
            print(
                f"  {place['canonical_name']:<8} {place['span_min']:.3f} to {place['span_max']:.3f}"
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SAMPLE)
