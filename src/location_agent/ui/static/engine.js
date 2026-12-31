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
  const folder = "/home/pyodide/tot";
  const [agent, restored] = service.open_browser_agent(folder, storage("get") ?? undefined);
  const readMemory = () =>
    python.FS.readFile(`${folder}/location_memory.json`, { encoding: "utf8" });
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
