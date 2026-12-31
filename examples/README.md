# Examples

Three small programs, from simplest to most useful. They need Python 3.10 or newer.

Get the files and install the package:

```bash
git clone https://github.com/ZSturman/Train-of-Thought-Agent.git
cd Train-of-Thought-Agent
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install tot-agent pillow
```

The outputs below are checked by the test suite, so yours should match.

## 1. A first memory

[`1_first_memory.py`](1_first_memory.py) teaches two places, asks about a brightness in between, and corrects the wrong guess.

```console
$ python examples/1_first_memory.py
0.28 looks like: kitchen (70% sure)
after correcting: hallway (100% sure)
why: 0.28 is inside the range you taught me for hallway (0.28 to 0.32).
0.90 is known: False
```

**What to notice:** at first 0.28 is closer to the kitchen (0.25) than to the hallway (0.32). One correction is enough to change its mind, and it can say why.

## 2. A light-sensor log

[`2_light_sensor.py`](2_light_sensor.py) reads three days of measurements from [`data/light_log.csv`](data/light_log.csv). Monday is the lesson. On Tuesday and Wednesday the agent guesses first and is told when it is wrong.

```console
$ python examples/2_light_sensor.py
monday: taught 10 readings

tuesday: guess first, then correct
  13:10   24000 lux  garden, not known
  19:10    1300 lux  garden, not known
  right 10 times out of 12

wednesday: guess first, then correct
  right 12 times out of 12

what it learned (brightness 0 to 1)
  cellar   0.169 to 0.169
  bedroom  0.318 to 0.350
  hallway  0.396 to 0.417
  kitchen  0.483 to 0.525
  garden   0.623 to 0.876
```

**What to notice:** the two mistakes are both the garden, at a brightness it had not been shown yet. It said "not known" instead of guessing, and Wednesday shows that the corrections helped.

The sample data is made up and tidy: each room has its own level of light. Real rooms overlap more, so expect more mistakes with your own log. To try it, save a CSV file with the columns `day`, `time`, `place` and `lux`, then add its name to the command.

## 3. A photo tool with a lasting memory

[`3_photo_places.py`](3_photo_places.py) is a small program you can keep using. It turns a photo into its average brightness, remembers it in a folder called `photo-memory`, and knows that one place can be inside another.

```console
$ python examples/3_photo_places.py teach hallway media/core_images/phase04_hallway_scene.png
learned hallway
$ python examples/3_photo_places.py teach house media/core_images/phase05_house_scene.png
learned house
$ python examples/3_photo_places.py inside hallway house
hallway is inside house
$ python examples/3_photo_places.py where media/core_images/phase04_hallway_scene.png
brightness 0.811
I think this is the hallway, inside house.
100% sure. You taught me exactly 0.811 for hallway.
```

Now a picture it has never seen, and one it gets wrong:

```console
$ python examples/3_photo_places.py where media/core_images/phase04_unknown_scene.png
brightness 0.573
I don't know this place yet.
$ python examples/3_photo_places.py where media/core_images/phase04_living_room_scene.png
brightness 0.701
I think this is the house.
75% sure. 0.701 is 0.025 away from house (closest example 0.676); I accept matches within 0.05.
$ python examples/3_photo_places.py wrong media/core_images/phase04_living_room_scene.png living-room
thank you: 0.701 is living-room
$ python examples/3_photo_places.py where media/core_images/phase04_living_room_scene.png
brightness 0.701
I think this is the living-room.
100% sure. You taught me exactly 0.701 for living-room.
```

**What to notice:** it took the living room for the house because the two pictures are almost equally bright. That is the limit of having one sense: it recognizes light, not furniture.

Use your own photos by changing the file names. To start over, delete the `photo-memory` folder.

## Going further

- To use the agent from another program or language, run it as a [web service](../docs/api.md#http-api).
- To add your own kind of sensor as an installable plugin, start from [`example-adapter`](example-adapter/README.md).
