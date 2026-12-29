// Events the server sends over the WebSocket, in order.
export type JobEvent =
  | { type: "status"; state: "QUEUED" | "STARTED" | string }
  | { type: "step"; message: string }
  | { type: "tool_call"; tool: string; input: { query?: string; n_results?: number } }
  | { type: "tool_result"; tool: string; count: number; sources: string[] }
  | { type: "result"; data: AgentResult }
  | { type: "error"; message: string };

// Who answers the question. Matches Provider in backend/app/config.py.
export type Provider = "anthropic" | "vllm";

// An answered question from earlier in the chat.
export interface ChatTurn {
  question: string;
  answer: string;
}

export interface AgentResult {
  answer: string;
  sources: { source: string; snippet: string }[];
  turns: number;
  stop_reason: string;
  usage: { input_tokens: number; output_tokens: number };
  model: string;
}

export interface JobCreated {
  task_id: string;
}

export interface DocumentAdded {
  source: string;
  chunks: number;
}
