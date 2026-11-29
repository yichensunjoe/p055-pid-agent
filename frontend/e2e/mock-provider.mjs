import http from "node:http";

const SYMBOL_BY_PHRASE = [
  [["缓冲罐", "回流罐"], "buffer_tank"],
  [["离心泵", "进料泵", "回流泵"], "centrifugal_pump"],
  [["容积式泵"], "positive_displacement_pump"],
  [["精馏塔"], "fractionation_column"],
  [["冷凝器"], "condenser"],
  [["压力表"], "pressure_indicator"],
  [["温度计"], "temperature_indicator"],
  [["液位计"], "level_gauge"],
  [["控制阀"], "control_valve"],
  [["闸阀"], "gate_valve"],
  [["安全阀"], "safety_relief_valve"],
  [["温度变送器"], "temperature_transmitter"],
];

function chooseCriterion(question, definition, state) {
  const criteria = Object.keys(definition.criteria ?? {}).sort();
  const phrase = String(state[question]?.phrase ?? "");
  for (const [phrases, symbolKey] of SYMBOL_BY_PHRASE) {
    if (phrases.some((item) => phrase.includes(item)) && criteria.includes(symbolKey)) {
      return symbolKey;
    }
  }
  const tags = phrase.match(/[A-Z]+-?\d+[A-Z]?/g) ?? [];
  if (tags.length >= 2) {
    const pair = `${tags[0]} -> ${tags.at(-1)}`;
    if (criteria.includes(pair)) return pair;
  }
  return criteria.find((item) => item.includes("vessel")) ?? criteria[0] ?? "";
}

const server = http.createServer(async (request, response) => {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);

  response.setHeader("Content-Type", "application/json");
  if (request.url === "/health") {
    response.end(JSON.stringify({ status: "ok" }));
    return;
  }
  if (request.method === "GET" && request.url === "/v1/models") {
    response.end(JSON.stringify({ data: [{ id: "test-model", owned_by: "e2e" }] }));
    return;
  }
  if (request.method === "POST" && request.url === "/v1/chat/completions") {
    response.end(JSON.stringify({ choices: [{ message: { content: "OK" } }] }));
    return;
  }
  if (request.method === "POST" && request.url === "/v1/systemone") {
    // The governed NL write surface plans by judgment: code lists the candidates and the
    // mock only chooses among them. Match the declared phrase and written connection order
    // without inventing a symbol or a pair that the backend did not offer.
    const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    const answers = {};
    for (const [question, definition] of Object.entries(payload.questions ?? {})) {
      answers[question] = {
        choice: chooseCriterion(question, definition, payload.state ?? {}),
        confidence: 0.9,
      };
    }
    response.end(JSON.stringify({ model: "mock-systemone", answers }));
    return;
  }
  response.statusCode = 404;
  response.end(JSON.stringify({ error: "not_found" }));
});

server.listen(Number(process.env.PID_AGENT_MOCK_PROVIDER_PORT ?? 8999), "127.0.0.1");
