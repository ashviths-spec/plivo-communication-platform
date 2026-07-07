# Outbound Audio Streaming

A Flask + WebSocket app that places an **outbound** call and has Plivo stream the
call's live audio to a WebSocket in real time. This demo doesn't transcribe or
play anything back — it observes the stream lifecycle (`start` → `media` →
`stop`) and records per-stream metadata. It's the transport layer that real-time
transcription, sentiment analysis, and AI voice agents are built on top of.

## What "audio streaming" is

Normally Plivo controls a call with XML (speak, record, gather, dial). **Audio
streaming** opens a live WebSocket and forwards the raw call audio to your server
as it happens — typically 8kHz μ-law (`audio/x-mulaw;rate=8000`) in small base64
frames arriving every ~20ms. Instead of getting a recording *after* the call, you
get the audio *during* the call, so you can react to what's being said in real
time.

Frames come as JSON events:

- **start** — stream/call identifiers and media format; fires once at the top.
- **media** — a base64 audio chunk; fires continuously for the whole call.
- **stop** — the stream is ending (call hung up or `<Stream>` completed).

This app logs the `start`/`stop` timestamps and a running `media` chunk count —
never the raw audio payload — and stores `{call_id, stream_id, chunk_count,
duration}` in memory.

## Inbound vs outbound streaming

- **Inbound streaming** — a caller dials *your* Plivo number; your Answer URL
  returns `<Stream>` and you receive their audio. This is the "someone calls us"
  direction (e.g. an AI receptionist answering the phone).
- **Outbound streaming** (this app) — *you* place the call via the API to some
  destination, and the Answer URL on connect returns `<Stream>` so you receive
  that call's audio. This is the "we call out and analyze" direction (e.g.
  outbound sales QA, reminder calls with live transcription, an AI agent that
  dials a customer).

The `<Stream>` XML and the WebSocket protocol are identical in both cases — only
the leg that originates the call differs. Here the flow is:

```
POST /start_stream_call  → Plivo places the outbound call
        ↓ (callee answers)
GET/POST /stream_answer   → returns <Speak/> + <Stream wss://…/ws>
        ↓
WS /ws                    → start / media… / stop events + metadata
        ↓
GET /streams              → JSON of everything observed
```

## Setup

Reads from the repo-root `.env`:

- `PLIVO_AUTH_ID`
- `PLIVO_AUTH_TOKEN`
- `PLIVO_FROM_NUMBER` — the number the outbound call originates from
- `NGROK_HOST` — public host; used for both the Answer URL and the `wss://` URL

```bash
pip install -r requirements.txt
python app.py            # listens on :5014
ngrok http 5014          # one tunnel serves both HTTP and the WebSocket
```

```bash
# Place a streamed outbound call
curl -X POST http://localhost:5014/start_stream_call \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+918185075097"}'

# See what was streamed
curl http://localhost:5014/streams
```

> One ngrok tunnel is enough: `flask-sock` serves `/ws` on the same Flask app and
> port as the HTTP routes, so `https://<host>/stream_answer` and
> `wss://<host>/ws` share the same tunnel.

## Use cases

- **Real-time AI voice agents** — pipe the audio into speech-to-text → an LLM →
  text-to-speech to hold a live conversation (bidirectional streaming plays audio
  back into the call).
- **Live transcription** — caption calls as they happen for agents, compliance,
  or accessibility.
- **Sentiment / intent analysis** — score tone and keywords mid-call to prompt or
  escalate a human agent before the call goes sideways.
- **Live monitoring & QA** — supervisors watch outbound campaign calls in real
  time instead of reviewing recordings hours later.

## Reference implementation

For a full, production-shaped build on this exact primitive, see the flagship
**AI Receptionist** — it takes an *inbound* streamed call and wires the WebSocket
audio through streaming STT, an LLM, and TTS to answer, understand, and respond
to callers live. This folder is the minimal outbound counterpart: same `<Stream>`
transport, stripped down to just observing the stream so the mechanics are clear.

## FDE sell notes

1. **Real-time, not after-the-fact** — audio arrives during the call, so products
   can transcribe, coach, or converse live instead of post-processing recordings.
2. **One primitive, every AI use case** — the same `<Stream>` WebSocket feeds
   transcription, sentiment, and full voice-agent stacks; build once, reuse.
3. **Inbound and outbound, identical API** — answer calls or place them; the audio
   transport doesn't change, so coverage is total.
4. **Bring-your-own AI** — Plivo hands you the audio; the customer keeps their
   choice of STT/LLM/TTS, avoiding lock-in and easing procurement.
5. **Proven at scale** — the AI Receptionist ships on this exact stack, so the
   path from demo to production is a known quantity, not a research project.
