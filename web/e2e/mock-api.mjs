// A fake API for the end-to-end tests: the same routes and events as agent_api/api.py,
// with answers written in advance. No model, no database.
import { createServer } from "node:http";

const PORT = Number(process.env.MOCK_API_PORT ?? 8000);

const SCHEMA = {
  database: "olist",
  tables: [
    {
      name: "customers",
      description: "One row per customer of an order.",
      row_estimate: 99441,
      columns: [
        { name: "customer_id", type: "text", nullable: false, primary_key: true, references: null, description: "Key of the customer for one order." },
        { name: "customer_state", type: "character(2)", nullable: true, primary_key: false, references: null, description: "State code, such as SP." },
      ],
    },
    {
      name: "orders",
      description: "One row per order.",
      row_estimate: 99441,
      columns: [
        { name: "order_id", type: "text", nullable: false, primary_key: true, references: null, description: null },
        { name: "customer_id", type: "text", nullable: false, primary_key: false, references: "customers.customer_id", description: null },
      ],
    },
  ],
};

const STATS = { llm_calls: 6, input_tokens: 9000, output_tokens: 420, corrections: 0, explore_calls: 1, format_retries: 0 };
const ROWS = [["SP", 40302], ["RJ", 12384], ["MG", 11259], ["RS", 5277], ["PR", 4882]];
const EXPLANATION = "SP has 40302 customers, then RJ with 12384 and MG with 11259.";

function figures(text, rows) {
  return rows.slice(0, 3).map(([, value], row) => {
    const start = text.indexOf(String(value));
    return { start, end: start + String(value).length, text: String(value), row, column: 1 };
  });
}

function statesAnswer(question) {
  return {
    status: "answered",
    question,
    language: "en",
    tables: ["customers"],
    sql: "SELECT customer_state, COUNT(DISTINCT customer_unique_id) AS customers\nFROM customers\nGROUP BY 1\nORDER BY 2 DESC\nLIMIT 5",
    columns: ["customer_state", "customers"],
    rows: ROWS,
    row_count: ROWS.length,
    truncated: false,
    chart: {
      kind: "bar",
      x: "customer_state",
      y: "customers",
      spec: {
        $schema: "https://vega.github.io/schema/vega-lite/v5.json",
        data: { values: ROWS.map(([customer_state, customers]) => ({ customer_state, customers })) },
        mark: "bar",
        encoding: {
          x: { field: "customer_state", type: "nominal", title: "customer_state", sort: "-y" },
          y: { field: "customers", type: "quantitative", title: "customers" },
          tooltip: [{ field: "customer_state", type: "nominal" }, { field: "customers", type: "quantitative" }],
        },
      },
    },
    explanation: EXPLANATION,
    error: null,
    stats: STATS,
    figures: figures(EXPLANATION, ROWS),
  };
}

function offTopicAnswer(question) {
  return {
    status: "off_topic", question, language: "en", tables: [], sql: null, columns: [], rows: [],
    row_count: 0, truncated: false, chart: null,
    explanation: "I can't answer this question with these data.", error: null,
    stats: { ...STATS, llm_calls: 1 }, figures: [],
  };
}

const STEPS = ["start", "understand", "choose_tables", "explore", "write_sql", "verify", "execute", "choose_chart", "explain", "finish"];
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function stream(res, threadId, events) {
  res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", "Access-Control-Allow-Origin": "*" });
  const send = (event, data) => res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  send("start", { thread_id: threadId, remaining: 2 });
  for (const [event, data] of events) {
    await pause(40);
    send(event, data);
  }
  res.end();
}

const steps = (names) => names.map((step) => ["step", { step, seconds: 0.4 }]);

function json(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" });
  res.end(JSON.stringify(body));
}

async function readBody(req) {
  let text = "";
  for await (const chunk of req) text += chunk;
  return text ? JSON.parse(text) : {};
}

createServer(async (req, res) => {
  if (req.method === "OPTIONS") {
    res.writeHead(204, {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST",
      "Access-Control-Allow-Headers": "Content-Type",
    });
    return res.end();
  }
  const path = new URL(req.url, "http://localhost").pathname;
  if (path === "/api/health") return json(res, 200, { status: "ok" });
  if (path === "/api/schema") return json(res, 200, SCHEMA);
  if (path === "/api/examples") return json(res, 200, []);
  if (path === "/api/quota") return json(res, 200, { remaining: 3, limit: 3 });
  if (path === "/api/ask" && req.method === "POST") {
    const { question = "", thread_id: threadId = "thread-1" } = await readBody(req);
    if (/busy/i.test(question)) {
      return json(res, 409, { detail: "A question is still running in this conversation: wait for its answer." });
    }
    if (/weather/i.test(question)) {
      return stream(res, threadId, [...steps(["start", "understand", "finish"]), ["answer", offTopicAnswer(question)]]);
    }
    if (/best/i.test(question)) {
      return stream(res, threadId, [
        ...steps(["start", "understand"]),
        ["clarification", { question: "Best by what?", choices: ["By number of customers", "By revenue"] }],
      ]);
    }
    return stream(res, threadId, [...steps(STEPS), ["answer", statesAnswer(question)]]);
  }
  if (path === "/api/clarify" && req.method === "POST") {
    const { thread_id: threadId } = await readBody(req);
    return stream(res, threadId, [...steps(["clarify", ...STEPS.slice(2)]), ["answer", statesAnswer("Which are the best states?")]]);
  }
  json(res, 404, { detail: "Not found" });
}).listen(PORT, "127.0.0.1", () => console.log(`mock API on http://127.0.0.1:${PORT}`));
