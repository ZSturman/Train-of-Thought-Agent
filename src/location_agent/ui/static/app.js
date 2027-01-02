import { connect } from "./engine.js";

const $ = (id) => document.getElementById(id);
const SAMPLES = [
  { name: "cellar", value: 0.08 },
  { name: "bedroom", value: 0.24 },
  { name: "hallway", value: 0.36 },
  { name: "kitchen", value: 0.58 },
  { name: "garden", value: 0.9 },
];
const VISIT_CHANGES = [0, 0.02, -0.02, 0.03, -0.01]; // the same every time, so results repeat
const MAX_MEMORY_FILE_BYTES = 5 * 1024 * 1024;

let engine;
let memory = { places: [], tolerance: 0.05 };
let suggestion = "";
let openPlace = null;
const visits = new Map();

// -- small helpers -------------------------------------------------------

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key === "onclick" || key === "onsubmit") node[key] = value;
    else if (value === true) node.setAttribute(key, "");
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  node.append(...children.filter((child) => child != null));
  return node;
}

const show = (number) => String(Number(number.toFixed(3)));
const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;
const range = (place) =>
  place.low == null ? "" : place.low === place.high ? show(place.low) : `${show(place.low)} to ${show(place.high)}`;
const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();
const isKnown = (name) =>
  memory.places.some((place) => [place.name, ...place.aliases].some((known) => same(known, name)));

function describe(value) {
  if (value < 0.1) return "almost dark";
  if (value < 0.3) return "dim";
  if (value < 0.5) return "soft light";
  if (value < 0.75) return "bright";
  return "very bright";
}

async function call(action, payload) {
  const reply = await engine.call(action, payload);
  memory = reply.memory;
  if (reply.unsaved) setStatus("This browser is not letting the page save, so the agent will forget when you leave.");
  drawMemory();
  return reply.result;
}

function setStatus(message, isError = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", isError);
}

// -- showing it a place --------------------------------------------------

const currentValue = () => Number($("brightness").value);

function setBrightness(value) {
  $("brightness").value = value;
  drawBrightness();
}

function drawBrightness() {
  const value = currentValue();
  $("reading").textContent = `${show(value)}, ${describe(value)}`;
  $("brightness").setAttribute("aria-valuetext", $("reading").textContent);
  const shade = $("shade").style;
  shade.backgroundColor = value < 0.6 ? "#05070c" : "#fffdf4";
  shade.opacity = value < 0.6 ? 0.94 * (1 - value / 0.6) : 0.8 * ((value - 0.6) / 0.4);
  document.documentElement.style.setProperty("--now", `${value * 100}%`);
}

function clearPhoto() {
  $("photo").hidden = true;
  $("photo-file").value = "";
}

function drawSamples() {
  $("samples").append(
    ...SAMPLES.map((sample) =>
      el("button", {
        type: "button",
        onclick: () => {
          const visit = visits.get(sample.name) ?? 0;
          visits.set(sample.name, visit + 1);
          clearPhoto();
          suggestion = sample.name;
          setBrightness(sample.value + VISIT_CHANGES[visit % VISIT_CHANGES.length]);
          ask();
        },
      }, sample.name),
    ),
  );
}

async function measurePhoto(file) {
  const bitmap = await createImageBitmap(file);
  const canvas = el("canvas", { width: 64, height: 64 });
  const pen = canvas.getContext("2d", { willReadFrequently: true });
  pen.fillStyle = "#fff"; // transparent areas count as white paper
  pen.fillRect(0, 0, 64, 64);
  pen.drawImage(bitmap, 0, 0, 64, 64);
  const { data } = pen.getImageData(0, 0, 64, 64);
  let total = 0;
  for (let i = 0; i < data.length; i += 4) {
    total += 0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
  }
  return Math.round((total / (data.length / 4) / 255) * 100) / 100;
}

async function usePhoto(file) {
  if (!file) return;
  try {
    const value = await measurePhoto(file);
    URL.revokeObjectURL($("photo").src);
    $("photo").src = URL.createObjectURL(file);
    $("photo").hidden = false;
    suggestion = "";
    setBrightness(value);
    $("shade").style.opacity = 0;
    $("photo-hint").textContent = `Average brightness of this photo: ${show(value)}.`;
    await ask();
  } catch {
    clearPhoto();
    $("photo-hint").textContent = "That file could not be read as a picture. Try a JPEG or PNG.";
  }
}

// Safari on iPhone and iPad moves a slider only when the finger lands on its handle.
// Here a finger can start anywhere on it; an upward or downward swipe still scrolls.
function dragAnywhere(slider) {
  let start = null;
  const follow = (event) => {
    const box = slider.getBoundingClientRect();
    const handle = 14; // half of its width, see app.css
    const share = (event.clientX - box.left - handle) / (box.width - 2 * handle);
    const before = slider.value;
    slider.value = Math.min(1, Math.max(0, share));
    if (slider.value !== before) slider.oninput();
  };
  slider.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse" || !event.isPrimary || slider.disabled) return;
    start = { x: event.clientX, moving: false };
    slider.setPointerCapture(event.pointerId);
  });
  slider.addEventListener("pointermove", (event) => {
    if (!start || !event.isPrimary) return;
    start.moving ||= Math.abs(event.clientX - start.x) > 4;
    if (start.moving) follow(event);
  });
  slider.addEventListener("pointerup", (event) => {
    if (start && event.isPrimary) follow(event);
    start = null;
  });
  slider.addEventListener("pointercancel", () => { start = null; });
}

// -- the conversation ----------------------------------------------------

// On a phone or tablet, focusing a field opens a keyboard that covers the question itself.
const typesWithKeys = () => window.matchMedia("(pointer: fine)").matches;
const focusOn = (node) => { if (typesWithKeys()) node.focus({ preventScroll: true }); };

// `says` may mix plain text with named() places.
function reply(says, ...rest) {
  $("reply").replaceChildren(el("p", { class: "says" }, ...[says].flat()), ...rest.filter(Boolean));
  // On a phone the answer is below the controls: bring it into view.
  if (engine) $("reply").parentElement.scrollIntoView({ block: "nearest" });
}

const named = (name) => el("strong", {}, name);

const small = (text) => (text ? el("p", { class: "why" }, text) : null);
const button = (label, onclick, kind = "") => el("button", { type: "button", class: kind, onclick }, label);

function welcome() {
  if (memory.places.length) {
    reply(
      `I remember ${plural(memory.places.length, "place")}. Show me one and I'll tell you where I think we are.`,
    );
    return;
  }
  reply(
    "I don't know any places yet.",
    el("ol", { class: "steps" },
      el("li", {}, "Walk into the hallway, and tell me what it's called."),
      el("li", {}, "Walk in again. It will be a little brighter; see if I recognize it."),
      el("li", {}, "Try other rooms. When I'm wrong, say no and tell me where we are."),
    ),
  );
}

async function ask() {
  const value = currentValue();
  try {
    const seen = await call("look", { value });
    seen.guess ? offerGuess(seen) : askName(value, seen.reason);
  } catch (error) {
    fail(error);
  }
}

function offerGuess({ value, verdict, guess, reason, inside }) {
  const sure = `${Math.round(guess.confidence * 100)}% sure`;
  reply(
    verdict === "known"
      ? ["I think this is ", named(guess.name), "."]
      : ["I'm not certain. Could this be ", named(guess.name), "?"],
    el("p", { class: "sure" }, sure, inside.length ? `, inside ${inside.join(", ")}` : ""),
    small(reason),
    el("div", { class: "row" },
      button("Yes, that's right", () => run(async () => {
        const { name } = await call("confirm", { value, id: guess.id });
        done(["Good. I'll be more sure of ", named(name), " next time."]);
      }), "primary"),
      button("No, it isn't", () => askCorrection(value, guess)),
    ),
  );
}

function nameForm(label, value, submitLabel, onName) {
  const input = el("input", {
    id: "place-name", type: "text", required: true, maxlength: 80, autocomplete: "off",
    list: "places", value, placeholder: "for example, kitchen",
  });
  const error = el("p", { class: "error", role: "alert" });
  const form = el("form", {
    class: "name-form",
    onsubmit: (event) => {
      event.preventDefault();
      const name = input.value.trim();
      if (!name) {
        error.textContent = "Please type a name.";
        input.focus();
        return;
      }
      onName(name).catch((problem) => { error.textContent = problem.message; });
    },
  }, el("label", { for: "place-name" }, label), el("div", { class: "row" }, input, el("button", { class: "primary" }, submitLabel)), error);
  return { form, input };
}

function askName(value, reason) {
  const { form, input } = nameForm("What is this place called?", suggestion, "Teach it", async (name) => {
    const taught = await call("teach", { value, name });
    done(
      taught.created
        ? [`Thank you. ${show(value)} is `, named(taught.name), ". Show me something close to that and I'll recognize it."]
        : [`Got it. ${show(value)} is `, named(taught.name), " too."],
      taught.note,
    );
  });
  reply("I don't know this place yet.", small(memory.places.length ? reason : ""), form);
  focusOn(input);
}

function askCorrection(value, guess) {
  const suggested = suggestion && !same(suggestion, guess.name) ? suggestion : "";
  const { form, input } = nameForm("Where are we, then?", suggested, "Correct it", async (name) => {
    if (isKnown(name)) await correct(value, guess, name, false);
    else askNewOrRename(value, guess, name);
  });
  reply("Thanks for telling me.", form);
  focusOn(input);
}

function askNewOrRename(value, guess, name) {
  const newPlace = button(`${name} is a different place`, () => run(() => correct(value, guess, name, false)), "primary");
  reply(
    ["I haven't heard of ", named(name), ". Is it a different place, or a better name for ", named(guess.name), "?"],
    el("div", { class: "row" },
      newPlace,
      button(`Rename ${guess.name} to ${name}`, () => run(() => correct(value, guess, name, true))),
    ),
  );
  newPlace.focus({ preventScroll: true });
}

async function correct(value, guess, name, samePlace) {
  const fixed = await call("correct", { value, id: guess.id, name, same_place: samePlace });
  done(
    samePlace
      ? ["Understood. ", named(guess.name), " is now called ", named(fixed.name), ". The old name still works."]
      : [`Understood. ${show(value)} is `, named(fixed.name), ", not ", named(guess.name), "."],
    fixed.note,
  );
}

function done(message, note) {
  reply(message, small(note));
}

function fail(error) {
  reply("Something went wrong.", el("p", { class: "error" }, error.message));
}

const run = (work) => work().catch(fail);

// -- the memory ----------------------------------------------------------

function drawMemory() {
  document.querySelectorAll(".tolerance").forEach((node) => { node.textContent = show(memory.tolerance); });
  // Names to pick while typing. Not on a touch screen: on an iPad, Safari's list swallows the next tap.
  const names = typesWithKeys() ? memory.places.map((place) => place.name) : [];
  $("places").replaceChildren(...names.map((value) => el("option", { value })));
  $("reset").disabled = $("download").disabled = !memory.places.length;
  if (!memory.places.length) {
    $("memory").replaceChildren(el("p", { class: "empty" }, "Nothing yet. Every place you teach it will appear here, with each example you gave."));
    return;
  }
  const focused = document.activeElement?.dataset.place;
  $("memory").replaceChildren(
    el("div", { class: "axis", "aria-hidden": "true" },
      el("span", {}),
      el("div", { class: "scale" }, el("span", {}, "0 dark"), el("span", {}, "1 bright")),
    ),
    el("ul", { class: "places" }, ...memory.places.map(placeRow)),
    el("p", { class: "legend hint" }, ...[
      ["dot", "an example you gave"],
      ["span", "its learned range"],
      ["reach", "close enough to guess"],
      ["now", "the brightness being shown"],
    ].map(([key, text]) => el("span", {}, el("span", { class: `key ${key}` }), text))),
  );
  if (focused) document.querySelector(`[data-place="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
}

function mark(className, from, to = from) {
  const node = el("span", { class: className });
  node.style.left = `${from * 100}%`;
  if (to !== from) node.style.width = `${(to - from) * 100}%`;
  return node;
}

function placeRow(place) {
  const taught = place.examples.length > 0;
  let summary = `${range(place)}, ${plural(place.examples.length, "example")}`;
  if (!taught) summary = place.files ? `known from ${plural(place.files, "file")}` : "no examples yet";
  const isOpen = openPlace === place.id;
  const track = el("div", { class: "track", "aria-hidden": "true" });
  if (taught) {
    const reach = memory.tolerance;
    track.append(mark("reach", Math.max(0, place.low - reach), Math.min(1, place.high + reach)));
    if (place.low !== place.high) track.append(mark("span", place.low, place.high));
  }
  track.append(el("span", { class: "now" }), ...place.examples.map((example) => mark("dot", example)));
  const toggle = el("button", {
    type: "button", class: "place-name", "aria-expanded": String(isOpen), "data-place": place.id,
    onclick: () => { openPlace = isOpen ? null : place.id; drawMemory(); },
  }, el("strong", {}, place.name), el("span", { class: "hint" }, summary));
  return el("li", {}, toggle, track, isOpen ? placeDetails(place) : null);
}

function placeDetails(place) {
  const facts = [];
  if (place.examples.length) facts.push(["Examples", place.examples.map(show).join(", ")]);
  if (place.guesses) facts.push(["Guesses", `${place.right} of ${place.guesses} right`]);
  if (place.aliases.length) facts.push(["Also called", place.aliases.join(", ")]);
  if (place.inside.length) facts.push(["Inside", place.inside.join(", ")]);
  if (place.contains.length) facts.push(["Contains", place.contains.join(", ")]);
  if (place.overlaps.length) facts.push(["Overlaps", place.overlaps.join(", ")]);
  if (place.files) facts.push(["Files", plural(place.files, "exact file")]);
  const others = memory.places.filter((other) => other.id !== place.id);
  return el("div", { class: "details" },
    el("dl", {}, ...facts.flatMap(([term, text]) => [el("dt", {}, term), el("dd", {}, text)])),
    el("div", { class: "row" },
      button("Rename", () => openDialog({
        title: `Rename ${place.name}`, text: "The old name will keep working.", label: "New name", value: place.name, ok: "Rename",
        action: (name) => call("rename", { place: place.name, name }),
      }), "quiet"),
      others.length ? button("Put inside another place", () => openDialog({
        title: `What is ${place.name} inside?`, text: `Choose a place the agent already knows: ${others.map((other) => other.name).join(", ")}.`,
        label: "Bigger place", ok: "Put inside",
        action: (container) => call("put-inside", { place: place.name, container }),
      }), "quiet") : null,
      ...place.inside.map((container) => button(`Take out of ${container}`, () => call("put-inside", { place: place.name, container, remove: true }).catch(fail), "quiet")),
      button("Forget", () => openDialog({
        title: `Forget ${place.name}?`, text: `The agent will lose its name and ${plural(place.examples.length, "example")}.`, ok: "Forget it",
        action: () => call("forget", { place: place.name }),
      }), "quiet danger"),
    ),
  );
}

// -- dialog --------------------------------------------------------------

function openDialog({ title, text, label, value = "", ok, action, focusCancel = false }) {
  $("dialog-title").textContent = title;
  $("dialog-text").textContent = text;
  $("dialog-error").textContent = "";
  $("dialog-field").hidden = !label;
  $("dialog-label").textContent = label ?? "";
  $("dialog-input").value = value;
  $("dialog-ok").textContent = ok;
  $("dialog-form").onsubmit = async (event) => {
    event.preventDefault();
    try {
      await action($("dialog-input").value);
      $("dialog").close();
      welcome();
    } catch (error) {
      $("dialog-error").textContent = error.message;
    }
  };
  $("dialog").showModal();
  if (focusCancel) $("dialog-cancel").focus();
  else if (label) $("dialog-input").select();
}

async function restoreMemory(file) {
  if (file.size > MAX_MEMORY_FILE_BYTES) {
    throw new Error("This file is too large to restore here. Choose a memory file of 5 MB or less.");
  }
  const restore = $("restore");
  let contents;
  restore.disabled = true;
  try {
    contents = await file.text();
  } finally {
    restore.disabled = false;
    restore.focus();
  }
  openDialog({
    title: "Restore memory?",
    text: memory.places.length
      ? `Restore "${file.name}" and replace what this browser remembers? Cancel and download the current memory if you want to keep a copy.`
      : `Restore "${file.name}" in this browser?`,
    ok: "Restore",
    focusCancel: true,
    action: () => {
      memory = engine.importMemory(contents);
      openPlace = null;
      suggestion = "";
      drawMemory();
      setStatus("Memory restored and saved in this browser.");
    },
  });
}

// -- start ---------------------------------------------------------------

$("dialog-cancel").onclick = () => $("dialog").close();
$("brightness").oninput = () => { suggestion = ""; clearPhoto(); drawBrightness(); };
dragAnywhere($("brightness"));
$("ask").onclick = ask;
$("photo-file").onchange = (event) => usePhoto(event.target.files[0]);
$("restore").onclick = () => $("memory-file").click();
$("memory-file").onchange = (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (file) run(() => restoreMemory(file));
};
$("reset").onclick = () => openDialog({
  title: "Forget everything?",
  text: engine.local ? "A dated backup is kept next to the memory file." : "This clears the memory saved in this browser. Download it first to keep a copy.",
  ok: "Forget everything",
  action: () => call("reset"),
});
$("download").onclick = async () => {
  try {
    const url = URL.createObjectURL(new Blob([await engine.exportMemory()], { type: "application/json" }));
    el("a", { href: url, download: "location_memory.json" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    fail(error);
  }
};

drawSamples();
drawBrightness();
drawMemory();
const controls = document.querySelectorAll(".stage button:not(#download, #reset), .stage input");
controls.forEach((control) => { control.disabled = true; });
try {
  setStatus("Starting the agent.");
  engine = await connect(setStatus);
  await call("state", {});
  setStatus(engine.notice ?? "");
  $("version").textContent = memory.version;
  $("saved-in").textContent = engine.savedIn;
  $("install").hidden = engine.local;
  $("restore").hidden = engine.local;
  controls.forEach((control) => { control.disabled = false; });
  welcome();
} catch (error) {
  console.error(error);
  setStatus("The agent could not start here. Check your connection and reload, or run it on your computer with: uvx tot-agent ui", true);
}
