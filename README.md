# Plivo Communication Platform

A hands-on collection of **Plivo** voice & messaging demos — each a small, focused
Flask app — plus a **unified dashboard** that combines them all behind one server
and one ngrok tunnel, grouped by customer use case.

Every demo is self-contained (its own `app.py`, `requirements.txt`, and README),
reads shared credentials from a single repo-root `.env`, and is written to be
copyable reference code for field engineering and customer POCs.

## Start here → the dashboard

The [`dashboard/`](dashboard/) app is the fastest way to see everything: one Flask
server on port **5000**, one ngrok tunnel, and a polished single-page UI that
mounts every feature as a Blueprint under a URL prefix and groups them into six
use cases. See [dashboard/README.md](dashboard/README.md).

```bash
cd dashboard
pip install -r requirements.txt
python app.py            # http://localhost:5000
ngrok http 5000          # one tunnel covers every feature
```

## Features by use case

| Use case | Feature | Folder | Port | What it does |
| -------- | ------- | ------ | ---- | ------------ |
| **Authentication** | Voice OTP | [`voice-otp/`](voice-otp/) | 5001 | Calls a number, reads a code, verifies the DTMF reply |
| | Verify | [`verify/`](verify/) | 5013 | Plivo-managed OTP over SMS / Voice / WhatsApp |
| **Privacy** | Number Masking | [`number-masking/`](number-masking/) | 5005 | Bridge two parties through a Plivo number; neither sees the other |
| | PIN Masking | [`number-masking-pin/`](number-masking-pin/) | 5006 | Masked bridging gated by a 4-digit PIN |
| **Multi-party** | Conference | [`conference-calling/`](conference-calling/) | 5008 | Dial-in room with mute / kick / end controls |
| | PIN Conference | [`conference-calling-pin/`](conference-calling-pin/) | 5009 | Conference gated by a PIN |
| | Multiparty (coach) | [`multiparty-calling/`](multiparty-calling/) | 5007 | Outbound MPC with agent / customer / supervisor roles |
| **Engagement** | Voice Alert | [`voice-alert/`](voice-alert/) | 5002 | One-off spoken alert call |
| | Voice Notification | [`voice-notification/`](voice-notification/) | 5003 | Templated voice calls to many numbers |
| | Click2Call | [`click2call/`](click2call/) | 5011 | Browser button that places a call |
| | SMS | [`sms/`](sms/) | 5012 | Single & bulk SMS (India / US / international) |
| **Recording & Intelligence** | Call Recording | [`call-recording/`](call-recording/) | 5010 | Voicemail record + automatic transcription |
| **Infrastructure** | Call Status | [`call-status/`](call-status/) | 5004 | Live calls, CDRs, single-call detail |
| | Softphone | [`softphone/`](softphone/) | 5016 | WebRTC browser softphone (Plivo Browser SDK) |
| **Real-time / AI** | Audio Streaming | [`audio-stream-outbound/`](audio-stream-outbound/) | 5014 | Stream live call audio to a WebSocket |
| | SIP Outbound | [`sip-outbound/`](sip-outbound/) | 5015 | Dial SIP URIs / bridge to a LiveKit room |

The last two are the transport layer for the flagship **AI Voice Receptionist**
(Plivo → SIP → LiveKit room → real-time AI agent).

## Setup

All apps read credentials from a **single `.env` at the repo root** (git-ignored —
never commit it):

```dotenv
PLIVO_AUTH_ID=...            # India org
PLIVO_AUTH_TOKEN=...
PLIVO_FROM_NUMBER=+91...

PLIVO_US_AUTH_ID=...         # US org (SMS to India without DLT)
PLIVO_US_AUTH_TOKEN=...
PLIVO_US_FROM_NUMBER=+1...

PLIVO_VERIFY_APP_UUID=...    # Verify app
NGROK_HOST=xxxx.ngrok-free.app   # public host for Answer/callback URLs
```

Each app:

```bash
cd <feature>
pip install -r requirements.txt
python app.py            # runs on the port in the table above
ngrok http <port>        # for inbound / callback-driven features
```

Inbound features (masking, conference, recording) need Plivo to reach an **Answer
URL** — set the shown `https://<NGROK_HOST>/...` URL on your Plivo number or
Application, or use the dashboard's single **IVR router** entry point to reach
them all through one number.

## Notes

- **In-memory state.** Demos store OTPs, alerts, recordings, etc. in memory —
  fine for a POC; use a datastore in production.
- **Two Plivo orgs.** SMS sends via the US org (`us_client`) to reach India
  without DLT registration; voice uses the India org.
- **Standalone vs. dashboard.** The per-feature folders are focused reference
  implementations; the dashboard re-implements their core endpoints as Blueprints
  so it can run everything on one port without touching the originals.
