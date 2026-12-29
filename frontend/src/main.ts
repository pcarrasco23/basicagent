import type { AgentResult, ChatTurn, DocumentAdded, JobCreated, JobEvent, Provider } from "./types";

const $ = <T extends HTMLElement>(sel: string): T => document.querySelector<T>(sel)!;

const askForm = $<HTMLFormElement>("#ask-form");
const questionInput = $<HTMLTextAreaElement>("#question");
const providerSelect = $<HTMLSelectElement>("#provider");
const askBtn = $<HTMLButtonElement>("#ask-btn");
const chat = $<HTMLDivElement>("#chat");
const newChatBtn = $<HTMLButtonElement>("#new-chat");

const docDialog = $<HTMLDialogElement>("#doc-dialog");
const docForm = $<HTMLFormElement>("#doc-form");
const docSource = $<HTMLInputElement>("#doc-source");
const docText = $<HTMLTextAreaElement>("#doc-text");
const docBtn = $<HTMLButtonElement>("#doc-btn");
const docStatus = $<HTMLParagraphElement>("#doc-status");

const MAX_HISTORY = 20; // earlier turns sent with a question (the backend also trims by length)
let history: ChatTurn[] = []; // answered questions in this chat, so follow-ups make sense

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${url} failed: ${res.status} ${await res.text()}`);
  return (await res.json()) as T;
}

/** Create an element. Text is set with textContent, never innerHTML: model output is untrusted. */
function el<K extends keyof HTMLElementTagNameMap>(tag: K, className = "", text = ""): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

/** Keep the newest output in view. */
function scrollToBottom(): void {
  chat.scrollTop = chat.scrollHeight;
}

/** One question in the transcript, with its progress bullets and answer. */
class TurnView {
  private readonly root = el("div", "turn");
  private readonly progress = el("ul", "progress running");

  constructor(question: string) {
    this.root.append(el("div", "question", question), this.progress);
    chat.append(this.root);
    scrollToBottom();
  }

  log(text: string, kind: "info" | "tool" | "error" = "info"): void {
    this.progress.append(el("li", kind, text));
    scrollToBottom();
  }

  showResult(r: AgentResult): void {
    this.root.append(el("div", "answer", r.answer || "(no answer)"));
    if (r.sources.length) {
      const details = el("details", "sources");
      const list = el("ul");
      for (const s of r.sources) {
        const li = el("li");
        li.append(el("strong", "", s.source), ` — ${s.snippet}…`);
        list.append(li);
      }
      details.append(el("summary", "", `Sources (${r.sources.length})`), list);
      this.root.append(details);
    }
    this.root.append(
      el(
        "div",
        "meta",
        `${r.model} · ${r.turns} turn(s) · ` +
          `${r.usage.input_tokens.toLocaleString()} in / ${r.usage.output_tokens.toLocaleString()} out tokens`,
      ),
    );
    scrollToBottom();
  }

  finish(): void {
    this.progress.classList.remove("running");
  }
}

function describe(event: JobEvent): string | null {
  switch (event.type) {
    case "status":
      return event.state === "QUEUED" ? "Queued, waiting for a worker…" : "Worker picked up the job";
    case "step":
      return event.message;
    case "tool_call":
      return `Searching: “${event.input.query ?? ""}”`;
    case "tool_result":
      return `Found ${event.count} passage(s)${event.sources.length ? ` from ${event.sources.join(", ")}` : ""}`;
    default:
      return null;
  }
}

/** Open the job's WebSocket and resolve with the agent's result. */
function streamJob(taskId: string, view: TurnView): Promise<AgentResult> {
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
        if (text) view.log(text, event.type === "tool_call" ? "tool" : "info");
      }
    };
    ws.onerror = () => reject(new Error("WebSocket error"));
    ws.onclose = () => {
      if (!done) reject(new Error("Connection closed before the agent finished"));
    };
  });
}

/** Grow the input with its text, up to the CSS max-height. */
function fitInput(): void {
  questionInput.style.height = "auto";
  questionInput.style.height = `${questionInput.scrollHeight}px`;
  scrollToBottom();
}

function setBusy(busy: boolean): void {
  askBtn.disabled = busy;
  newChatBtn.disabled = busy;
}

askForm.addEventListener("submit", async (e: SubmitEvent) => {
  e.preventDefault();
  const question = questionInput.value.trim();
  if (!question || askBtn.disabled) return;

  setBusy(true);
  questionInput.value = "";
  fitInput();
  const view = new TurnView(question);

  try {
    const { task_id } = await postJson<JobCreated>("/jobs", {
      question,
      provider: providerSelect.value as Provider,
      history: history.slice(-MAX_HISTORY),
    });
    const result = await streamJob(task_id, view);
    view.showResult(result);
    if (result.answer) history.push({ question, answer: result.answer });
  } catch (err) {
    view.log(`Error: ${(err as Error).message}`, "error");
    if (!questionInput.value) questionInput.value = question; // so it's easy to try again
    fitInput();
  } finally {
    view.finish();
    setBusy(false);
    questionInput.focus();
  }
});

questionInput.addEventListener("input", fitInput);
questionInput.addEventListener("keydown", (e: KeyboardEvent) => {
  // isComposing: Enter is confirming a character in an input method (e.g. Japanese)
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    askForm.requestSubmit(); // ignored while a question is running
  }
});

newChatBtn.addEventListener("click", () => {
  history = [];
  chat.replaceChildren();
  questionInput.focus();
});

window.addEventListener("resize", scrollToBottom);

$<HTMLButtonElement>("#doc-open").addEventListener("click", () => docDialog.showModal());
$<HTMLButtonElement>("#doc-close").addEventListener("click", () => docDialog.close());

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
