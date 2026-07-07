# SIP Outbound Calling

A Flask app that places outbound calls which terminate to a **SIP endpoint** (a
SIP URI) instead of a regular phone number. Plivo dials out and, on answer,
returns XML that `<Dial>`s a `<User>` SIP URI — bridging the call to a SIP
provider on the other end (LiveKit, a PBX, or a WebRTC softphone).

## Endpoints

| Method | Path | Purpose |
| ------ | ---- | ------- |
| POST | `/call_sip_user` | Dial a raw SIP URI: `{"sip_uri":"sip:user@phone.plivo.com"}` |
| POST | `/call_livekit_room` | Dial a LiveKit room by name: `{"room_name":"support-42"}` → builds `sip:room-support-42@sip.livekit.cloud` |
| GET/POST | `/sip_answer` | Answer XML: `<Response><Dial><User>{sip_uri}</User></Dial></Response>` |

## What SIP outbound trunking is

A **SIP trunk** is a virtual line that carries calls over IP using the SIP
protocol instead of the physical phone network. An **outbound (termination)
trunk** lets Plivo *send* calls out to a SIP address you control. Rather than
dialing `+1415…` on the PSTN, you dial `sip:user@domain`, and the audio is routed
to whatever SIP system answers at that domain.

## SIP vs PSTN calling

- **PSTN calling** — the destination is an E.164 phone number (`+14155552671`).
  The call rides the public telephone network; you pay per-minute telco rates and
  you're bound by numbering/regulatory rules.
- **SIP calling** — the destination is a SIP URI (`sip:user@host`). The call is
  delivered over IP to your own or a partner's SIP infrastructure. It's typically
  cheaper (no PSTN termination), lower-latency, and lets you bridge directly into
  software endpoints (PBXs, softphones, media servers, AI agents) that never
  touch a phone number.

You can also mix the two: take an *inbound PSTN* call and bridge it *out over SIP*
to an AI agent — which is exactly the receptionist pattern below.

## LiveKit integration

[LiveKit](https://livekit.io) is a real-time media (WebRTC/SIP) platform. Its SIP
ingress accepts calls addressed to `sip:room-<name>@sip.livekit.cloud` and joins
them into a named LiveKit **room**. Once the call is in the room, anything else in
that room — a human on a WebRTC client, or a real-time **AI agent** — can talk to
the caller.

`/call_livekit_room` is the convenience wrapper: give it `room_name`, it builds
the LiveKit SIP URI and dials it via Plivo.

### Working reference — AI Voice Receptionist

The flagship **AI Voice Receptionist** runs on this exact path:

```
caller ──PSTN──▶ Plivo number ──SIP outbound (trunk)──▶ sip:room-<x>@sip.livekit.cloud
                                                              │
                                                     LiveKit room
                                                              │
                                                   real-time AI agent (STT → LLM → TTS)
```

Plivo handles the telephony leg; LiveKit hosts the room; the AI agent joins the
room and holds a live conversation. This folder is the minimal "Plivo → SIP →
LiveKit" dialer that the receptionist builds on.

## What end-to-end SIP outbound requires

This Flask app only produces the outbound call + the answer XML. For the SIP leg
to actually terminate, you also need:

1. **A Plivo outbound (termination) trunk** configured in the Plivo console,
   authorized to route to your SIP domain. Without it, Plivo places the call but
   the SIP leg has nowhere to go.
2. **A SIP provider on the far end** (here, LiveKit's SIP ingress) that accepts
   the INVITE and joins the call to a room / agent / softphone.

Both are configured out-of-band, in the Plivo and LiveKit consoles.

## Setup

Reads from the repo-root `.env`:

- `PLIVO_AUTH_ID`
- `PLIVO_AUTH_TOKEN`
- `PLIVO_FROM_NUMBER` — the number outbound calls originate from
- `NGROK_HOST` — public host for the `/sip_answer` Answer URL

```bash
pip install -r requirements.txt
python app.py            # listens on :5015
ngrok http 5015
```

```bash
# Dial a raw SIP URI
curl -X POST http://localhost:5015/call_sip_user \
  -H "Content-Type: application/json" \
  -d '{"sip_uri":"sip:user@phone.plivo.com"}'

# Dial a LiveKit room by name
curl -X POST http://localhost:5015/call_livekit_room \
  -H "Content-Type: application/json" \
  -d '{"room_name":"support-42"}'
```

## Use cases

- **Call center → PBX bridging** — route outbound campaign or transfer calls into
  an on-prem/cloud PBX over SIP instead of buying PSTN minutes.
- **WebRTC softphones** — ring an agent's browser/desktop softphone (a SIP
  endpoint) directly, no desk phone or phone number required.
- **AI voice agents** — bridge calls into a LiveKit room where a real-time AI
  agent answers (the receptionist pattern above).
- **Carrier / provider interconnect** — hand calls to another SIP platform for
  specialized routing, recording, or compliance handling.

## FDE sell notes

1. **Cheaper, faster media path** — SIP termination skips PSTN per-minute rates
   and cuts latency by keeping calls on IP end-to-end.
2. **Bridges telephony to software** — a SIP URI reaches PBXs, softphones, and AI
   agents that no phone number can, so Plivo becomes the glue for any endpoint.
3. **The AI-agent on-ramp** — Plivo SIP → LiveKit room is the proven route to put
   a real-time AI voice agent on a phone call (see the AI Voice Receptionist).
4. **Mix PSTN and SIP freely** — take inbound calls on a number and fan them out
   over SIP, or vice versa; one platform covers both worlds.
5. **Trunk-based control** — outbound trunks give ops centralized routing, auth,
   and rate control, so scaling to new SIP destinations is config, not code.
