# Demo guide: one AI request, end to end, with Dynatrace and Arize

**Question this demo answers:** can you follow a single AI request from the user's click, through the app, the agent and
an **AI gateway**, to the LLM call as **one trace**, and does the trace survive the gateway?

**Audience:** platform / SRE teams and AI engineering teams. **Length:** about 45 minutes (shorter variants below).
**Presenters:** one person for the observability platform view, one for the AI evaluation view (or one person for both).

## What this demo does and does not claim
The app is instrumented once with OpenTelemetry and OpenInference and exports the **same spans to both products**.
- The observability platform answers: is the AI service up, fast and cost-controlled, and where is the problem?
- The AI evaluation platform answers: is the agent any good, and how do I improve it?

It does **not** claim a built-in integration between the two products. Say clearly that the shared trace comes from
standard instrumentation, not from a product feature.

## Run of show

| Min | Section |
|---|---|
| 0-5 | 1. Framing |
| 5-8 | 2. The live click |
| 8-20 | 3. Observability platform: the SRE view |
| 20-22 | 4. Handover with the trace ID |
| 22-37 | 5. Evaluation platform: the AI engineer view |
| 37-45 | 6. Wrap-up and next steps |

### 1. Framing (5 min)
**SAY:** "Two teams care about the same AI request. The SRE asks: is it up, fast, within budget, and where did it break?
The AI engineer asks: was the answer right, and how do I improve it? Can one trace serve both, even through a gateway?"
**ON SCREEN:** architecture: browser -> app -> agent -> **AI gateway** -> LLM, with both backends underneath.
**SAY:** "Gateways are where traces usually break, because the hop drops the trace headers. That's what we'll check."

### 2. The live click (3 min)
**ON SCREEN:** the claims assistant. Unlock it with the access code, click **Storm claim**, then ask about HOME-1001
(or type: "My policy is HOME-1001, hail damaged my fence, $3,000.").
Point at the trace ID under the answer; the **copy trace ID** button puts it on the clipboard.
**SAY:** "A customer asks an insurer about a claim. The browser starts the trace on the click, the agent looks up the
policy, the gateway calls the model, and the answer comes back. That ID under the answer is the whole request."

### 3. Observability platform: the SRE view (12 min)
1. **User session:** the click that started the trace (the `claims-browser` span, `ask.click`).
2. **Distributed trace:** open the trace; walk browser -> app -> agent -> AI gateway -> LLM. Same trace ID throughout.
   The browser span reaches Dynatrace through the app, so the token never reaches the page.
   **SAY:** "The gateway span sits in the middle and nothing broke."
   To find a trace by ID in a Notebook, use `contains(toString(trace.id), "<first 16 characters>")`; an exact `==`
   match on `trace.id` returned nothing during testing.
3. **AI observability:** tokens in and out, latency and cost per model; the gateway's daily budget cap.
   *Click path:* Dynatrace menu -> **AI Observability** -> **Overview** shows agents, LLMs, requests, tokens and cost.
   The cost tile is an estimate from Dynatrace's own price list. For the number to quote, open the Notebook
   `dynatrace/ai-cost.dql` (measured cost from the gateway).
4. **Break it live:** `scripts/chaos.sh latency` (or `errors`), then generate traffic for a minute
   (`uv run python -m loadgen.browser --sessions 3`).
5. **Problem and root cause:** open the detected problem; the root cause points at the gateway service, not the app or model.
6. `scripts/chaos.sh off`.

### 4. Handover (2 min)
Copy the trace ID (the page has a "copy trace ID" button). **SAY:** "That showed what happened and where. The AI
engineer's question is different: was the answer good? Same trace ID, other tool."

### 5. Evaluation platform: the AI engineer view (15 min)
*Click path:* open the project's **Traces** view, set the time range (the default 15 minutes can miss a live click; use
12 hours), open the trace whose root is `POST /api/ask`, then walk the span tree: agent, chat, LLM call and tool calls.
Search the trace ID in the project if the trace list is long. The filter on `trace_id` reported "not found" during
testing, so opening the trace from the list is the reliable path.
Then: inputs and outputs, eval labels (correctness, grounded), filter to `incorrect` / `hallucinated`, open a bad answer
(the unknown-policy and flood cases are designed to fail), and how you would change the prompt and re-test.
Run `uv run python -m evals.run_evals --hours 6` beforehand.

### 6. Wrap-up (8 min)
- Instrument once with OpenInference and OpenTelemetry; send to both.
- Use the observability platform for SRE, platform and operations; the evaluation platform for AI engineering.
- Next steps: point the app at the audience's own gateway (LiteLLM, Kong, Azure APIM, ...). The trace survives any gateway
  that is traced and forwards the W3C `traceparent` header.

## Likely questions
- **Is this one product?** No: two products sharing one trace through standard instrumentation.
- **Does it survive other gateways?** Yes, if the gateway is traced and passes `traceparent` on.
- **What does it cost to run?** A few dollars a month; the gateway has a hard daily budget and the API has throttles.
- **Is it safe to expose publicly?** See `SECURITY.md` and `docs/THREAT_MODEL.md`: access code, rate limits, reserved concurrency, budget cap.

## Fallbacks
Run the local stack (`scripts/dev.sh up`) if the cloud deployment is down; keep screenshots of each step; keep a short recording.

## Notes on AI cost in Dynatrace
The AI Observability app's "Overall cost" tile estimates cost from its own model price list, which can be far off for
models it does not know. The AI gateway measures the real cost of every call and records it on the span
(`gen_ai.cost.original_cost`). For the demo, use `dynatrace/ai-cost.dql` in a Notebook: it shows calls, tokens and the
measured cost per model, and it is the number to quote.
