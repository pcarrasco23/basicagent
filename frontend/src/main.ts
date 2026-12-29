import type { AgentResult, DocumentAdded, JobCreated, JobEvent, Provider } from "./types";

const $ = <T extends HTMLElement>(sel: string): T => document.querySelector<T>(sel)!;

const askForm = $<HTMLFormElement>("#ask-form");
const questionInput = $<HTMLTextAreaElement>("#question");
const providerSelect = $<HTMLSelectElement>("#provider");
const askBtn = $<HTMLButtonElement>("#ask-btn");
const activity = $<HTMLOListElement>("#activity");
const answerEl = $<HTMLDivElement>("#answer");
const sourcesEl = $<HTMLUListElement>("#sources");
const metaEl = $<HTMLParagraphElement>("#meta");

const docForm = $<HTMLFormElement>("#doc-form");
const docSource = $<HTMLInputElement>("#doc-source");
const docText = $<HTMLTextAreaElement>("#doc-text");
const docBtn = $<HTMLButtonElement>("#doc-btn");
const docStatus = $<HTMLParagraphElement>("#doc-status");

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${url} failed: ${res.status} ${await res.text()}`);
  return (await res.json()) as T;
}

function logActivity(text: string, kind: "info" | "tool" | "error" = "info"): void {
  const li = document.createElement("li");
  li.textContent = text; // textContent, never innerHTML: model output is untrusted
  li.className = kind;
  activity.appendChild(li);
}

function describe(event: JobEvent): string | null {
  switch (event.type) {
    case "status":
      return event.state === "QUEUED" ? "Queued, waiting for a worker…" : "Worker picked up the job";
    case "step":
      return event.message;
    case "tool_call":
      return `🔎 Searching: “${event.input.query ?? ""}”`;
    case "tool_result":
      return `Found ${event.count} passage(s)${event.sources.length ? ` from ${event.sources.join(", ")}` : ""}`;
    default:
      return null;
  }
}

function showResult(r: AgentResult): void {
  answerEl.textContent = r.answer || "(no answer)";
  sourcesEl.replaceChildren(
    ...r.sources.map((s) => {
      const li = document.createElement("li");
      const name = document.createElement("strong");
      name.textContent = s.source;
      li.append(name, ` — ${s.snippet}…`);
      return li;
    }),
  );
  metaEl.textContent =
    `${r.model} · ${r.turns} turn(s) · ` +
    `${r.usage.input_tokens.toLocaleString()} in / ${r.usage.output_tokens.toLocaleString()} out tokens`;
}

/** Open the job's WebSocket and resolve with the agent's result. */
function streamJob(taskId: string): Promise<AgentResult> {
  return new Promise((resolve, reject) => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/jobs/${taskId}`);
    let done = false;

    ws.onmessage = (msg: MessageEvent<string>) => {
      const event = JSON.parse(msg.data) as JobEvent;
      if (event.type === "result") {
        done = true;
        resolve(event.data);
      } else if (event.type === "error") {
        done = true;
        reject(new Error(event.message));
      } else {
        const text = describe(event);
        if (text) logActivity(text, event.type === "tool_call" ? "tool" : "info");
      }
    };
    ws.onerror = () => reject(new Error("WebSocket error"));
    ws.onclose = () => {
      if (!done) reject(new Error("Connection closed before the agent finished"));
    };
  });
}

askForm.addEventListener("submit", async (e: SubmitEvent) => {
  e.preventDefault();
  askBtn.disabled = true;
  activity.replaceChildren();
  answerEl.textContent = "";
  sourcesEl.replaceChildren();
  metaEl.textContent = "";

  try {
    const { task_id } = await postJson<JobCreated>("/jobs", {
      question: questionInput.value,
      provider: providerSelect.value as Provider,
    });
    logActivity(`Job ${task_id.slice(0, 8)} created`);
    showResult(await streamJob(task_id));
    logActivity("Done ✓");
  } catch (err) {
    logActivity(`Error: ${(err as Error).message}`, "error");
  } finally {
    askBtn.disabled = false;
  }
});

docForm.addEventListener("submit", async (e: SubmitEvent) => {
  e.preventDefault();
  docBtn.disabled = true;
  docStatus.textContent = "Embedding…";
  try {
    const r = await postJson<DocumentAdded>("/documents", { source: docSource.value, text: docText.value });
    docStatus.textContent = `Added “${r.source}” as ${r.chunks} chunk(s).`;
    docText.value = "";
  } catch (err) {
    docStatus.textContent = `Error: ${(err as Error).message}`;
  } finally {
    docBtn.disabled = false;
  }
});
