// Connects the page to the agent: the local `tot ui` server, or the same Python
// package running inside this browser (the public demo).

const SAVED = "tot-agent-memory";

export async function connect(onProgress) {
  const config = await (await fetch("config.json")).json();
  return config.engine === "browser" ? browserEngine(config, onProgress) : localEngine(config);
}

function localEngine(config) {
  const post = (action, payload) =>
    fetch(`api/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-ToT-Request": "1" },
      body: JSON.stringify(payload),
    }).catch(() => {
      throw new Error("The agent has stopped. Start it again with tot ui, then reload this page.");
    });
  return {
    local: true,
    savedIn: `Saved on this computer in ${config.saved_in}`,
    call: async (action, payload = {}) => unwrap(await (await post(action, payload)).json()),
    exportMemory: async () => (await post("export", {})).text(),
  };
}

async function browserEngine(config, onProgress) {
  onProgress("Waking the agent up. The first visit downloads about 6 MB and can take a few seconds.");
  const { loadPyodide } = await import(`${config.pyodide}pyodide.mjs`);
  const [python, wheel] = await Promise.all([
    loadPyodide({ indexURL: config.pyodide }),
    fetch(config.wheel).then((response) => {
      if (!response.ok) throw new Error(`could not load ${config.wheel}`);
      return response.arrayBuffer();
    }),
  ]);
  python.unpackArchive(wheel, "wheel");
  const service = python.pyimport("location_agent.ui.service");
  // Prepare replacements in the inactive folder while the current agent stays usable.
  const folders = ["/home/pyodide/tot", "/home/pyodide/tot-import"];
  let active = 0;
  const [initialAgent, restored] = service.open_browser_agent(folders[active], storage("get") ?? undefined);
  let agent = initialAgent;
  const readMemory = (slot = active) =>
    python.FS.readFile(`${folders[slot]}/location_memory.json`, { encoding: "utf8" });
  let lastSaved = readMemory();
  let canSave = true;
  return {
    local: false,
    savedIn: "Saved only in this browser. Nothing you do here is sent anywhere.",
    notice: restored ? "" : "The memory saved in this browser was unreadable, so the agent started fresh.",
    call: async (action, payload = {}) => {
      const [, answer] = service.respond(agent, action, JSON.stringify(payload));
      const memory = readMemory();
      if (memory !== lastSaved) {
        lastSaved = memory;
        canSave = storage("set", memory);
      }
      const reply = unwrap(JSON.parse(answer));
      return canSave ? reply : { ...reply, unsaved: true };
    },
    exportMemory: async () => readMemory(),
    importMemory: (contents) => {
      const next = 1 - active;
      const [candidate, answer] = service.prepare_browser_import(folders[next], contents);
      if (!candidate) throw new Error(answer);
      let imported;
      let view;
      try {
        view = JSON.parse(answer);
        imported = readMemory(next);
        if (!storage("set", imported)) {
          throw new Error("This browser could not save the imported memory. Your current memory is unchanged.");
        }
      } catch (error) {
        candidate.destroy();
        throw error;
      }
      agent.destroy();
      agent = candidate;
      active = next;
      lastSaved = imported;
      canSave = true;
      return view;
    },
  };
}

function storage(action, value) {
  try {
    if (action === "get") return localStorage.getItem(SAVED);
    localStorage.setItem(SAVED, value);
    return true;
  } catch {
    return action === "get" ? null : false; // private browsing, or storage is full
  }
}

function unwrap(reply) {
  if (reply.error) throw new Error(reply.error);
  return reply;
}
