# Plivo Call Status

A tiny read-only Flask service for inspecting the state of your Plivo voice
calls — both what's happening **right now** and the **historical record** of
calls that have already finished.

It exposes three endpoints and returns everything as clean JSON.

## What is "call status fetch"?

When you make voice calls through Plivo, you often want to answer questions
like:

- _Is this call still connected, or did it hang up?_
- _How long did that call last, and did it get answered?_
- _Show me the last N calls on my account._

"Call status fetch" is simply querying Plivo's API for this information rather
than waiting for webhook callbacks. This service wraps the relevant Plivo SDK
calls so you can hit them with a `curl`.

## Live calls vs. CDR — what's the difference?

There are two very different sources of truth, and they answer different
questions:

| | **Live calls** | **CDR (Call Detail Records)** |
|---|---|---|
| Endpoint | `plivo_client.live_calls` | `plivo_client.calls` |
| What it shows | Calls happening **this instant** — ringing or connected | Calls that have **completed** (and been billed) |
| Lifetime | Disappears the moment the call ends | Persists in your account history |
| Contains | Live status (`ringing`, `in-progress`), caller/callee, current duration | Final duration, direction, hangup cause, cost, timestamps, answer time |
| Use it to... | Monitor active traffic, hang up a stuck call, dashboards | Reporting, billing reconciliation, debugging past calls |

In short: **live calls** is a real-time snapshot that vanishes when the call
ends; **CDR** is the permanent history you look at afterwards. A given call
moves from "live" to "CDR" once it hangs up.

## Endpoints

### `GET /live_calls`
Returns every call currently in progress on your account.

```bash
curl http://localhost:5004/live_calls
```

```json
{ "live_calls": ["b3e6...uuid", "9f21...uuid"] }
```

### `GET /call/<call_uuid>`
Returns the full historical (CDR) detail for one call. Returns **404** with a
message if the UUID doesn't exist.

```bash
curl http://localhost:5004/call/b3e6f9a2-1234-5678-9abc-def012345678
```

### `GET /calls`
Returns a paginated list of recent completed calls. Supports optional
`limit` (default 10) and `offset` (default 0) query params.

```bash
curl "http://localhost:5004/calls?limit=5"
curl "http://localhost:5004/calls?limit=20&offset=20"
```

## Configuration

Credentials are read from the shared `.env` at the **repo root** (one level up
from this folder):

```
PLIVO_AUTH_ID=...
PLIVO_AUTH_TOKEN=...
```

## Running it

```bash
pip install -r requirements.txt
python app.py
```

The service listens on **port 5004**.

## Error handling

- A call UUID that doesn't exist → `404` with `{"error": "call not found", ...}`.
- Bad `limit`/`offset` (non-integer) → `400`.
- Any other Plivo API failure → `502` with the underlying message.
