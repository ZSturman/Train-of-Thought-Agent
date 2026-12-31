# /// script
# requires-python = ">=3.10"
# dependencies = ["tot-agent>=0.8", "pillow"]
# ///
"""Example 3: a small photo tool with a memory that lasts between runs.

    pip install pillow
    python examples/3_photo_places.py teach hallway media/core_images/phase04_hallway_scene.png
    python examples/3_photo_places.py inside hallway house
    python examples/3_photo_places.py where media/core_images/phase04_hallway_scene.png
    python examples/3_photo_places.py wrong media/core_images/phase04_hallway_scene.png porch

It shows how to connect your own kind of input: turn it into a number from 0 to 1
and let the agent do the remembering. A photo becomes its average brightness, so
the agent recognizes lighting, not objects.
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError

from location_agent import Agent


def brightness(photo: Path) -> float:
    with Image.open(photo) as image:
        grey = ImageOps.grayscale(image.convert("RGB"))
        return round(ImageStat.Stat(grey).mean[0] / 255, 3)


def where(agent: Agent, photo: Path) -> None:
    value = brightness(photo)
    guess = agent.recognize_scalar(value)
    print(f"brightness {value}")
    if not guess.is_known:
        print("I don't know this place yet.")
    else:
        inside = f", inside {' and '.join(guess.context)}" if guess.context else ""
        print(f"I think this is the {guess.label}{inside}.")
        print(f"{guess.confidence:.0%} sure. {agent.explain_scalar(value)['reason']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Remember places by how bright their photos are.")
    parser.add_argument("--memory", default="photo-memory", help="folder for the memory file")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, needs in {
        "teach": ("place", "photo"),
        "where": ("photo",),
        "wrong": ("photo", "place"),
        "inside": ("place", "container"),
    }.items():
        command = commands.add_parser(name)
        for argument in needs:
            command.add_argument(argument)
    args = parser.parse_args()
    agent = Agent(runtime_dir=args.memory)

    try:
        if args.command == "teach":
            learned = agent.learn_scalar(brightness(Path(args.photo)), args.place)
            print(f"learned {learned.label}")
        elif args.command == "where":
            where(agent, Path(args.photo))
        elif args.command == "inside":
            agent.relate(args.container, args.place, "contains")
            print(f"{args.place} is inside {args.container}")
        else:
            value = brightness(Path(args.photo))
            guess = agent.recognize_scalar(value)
            if guess.location_id is None:
                agent.learn_scalar(value, args.place)
            else:
                agent.correct_scalar(value, guess.location_id, args.place)
            print(f"thank you: {value} is {args.place}")
    except UnidentifiedImageError:
        print(f"{args.photo} is not a picture I can read", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as problem:
        print(f"that did not work: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
