# Plivo Platform Dashboard

Every working feature in this repo, combined into **one Flask server on port 5000**
behind **one ngrok tunnel**, with a single-page UI that groups features by
**customer use case**. Each feature is a Flask **Blueprint** mounted under a URL
prefix; the standalone feature folders are untouched and still run on their own
ports.

This is the "one platform, grouped by customer use case" pitch made tangible: a
prospect sees Authentication, Privacy, Multi-party, Engagement, Recording &
Intelligence, and Infrastructure as one product, not fourteen demos.

## The 6 use-case groups

| Group | Features | Type |
| ----- | -------- | ---- |
| **Authentication** | Voice OTP, Verify (managed OTP: SMS/Voice/WhatsApp) | live |
| **Privacy** | Number Masking, PIN Masking | inbound |
| **Multi-party** | Conference, PIN Conference, Multiparty (coach mode) | inbound + control / live |
| **Engagement** | Voice Alert, Voice Notification, Click2Call, SMS | live |
| **Recording & Intelligence** | Call Recording + Transcription | inbound |
| **Infrastructure** | Call Status, Softphone (WebRTC) | live |

## URL prefix map

| Prefix | Feature | Prefix | Feature |
| ------ | ------- | ------ | ------- |
| `/otp/*` | voice-otp | `/alert/*` | voice-alert |
| `/verify/*` | verify | `/notification/*` | voice-notification |
| `/masking/*` | number-masking | `/click2call/*` | click2call |
| `/masking-pin/*` | number-masking-pin | `/sms/*` | sms |
| `/conference/*` | conference-calling | `/recording/*` | call-recording |
| `/conference-pin/*` | conference-calling-pin | `/status/*` | call-status |
| `/mpc/*` | multiparty-calling | `/softphone/*` | softphone |

## Live vs. inbound vs. flagship

- **Live (button → real response):** Voice OTP, Verify, Multiparty, Voice Alert,
  Voice Notification, Click2Call, SMS, Call Status, Softphone. The dashboard card
  calls the prefixed endpoint via `fetch()` and shows the real JSON inline — no
  page reload.
- **Inbound (needs Plivo to hit an Answer URL):** Number Masking, PIN Masking,
  Conference, PIN Conference, Call Recording. These are driven by an *incoming*
  call, so the card shows the **Answer URL to configure** on your Plivo number
  plus a short "how to test" note. Where there are control endpoints (conference
  participants/mute/unmute/kick/end, recording list/lookup, masking routing map),
  those are live buttons.
- **Flagship (not in this dashboard):** the **Audio Streaming** and **SIP
  Outbound** folders are the transport layer for the flagship **AI Voice
  Receptionist** (Plivo → SIP → LiveKit room → real-time AI agent). They're
  intentionally left as their own reference apps rather than folded in here — the
  dashboard covers the productized, self-serve features; the AI receptionist is
  the bespoke build those two demonstrate.

## How it works

- A single `Flask` app registers one **Blueprint per feature** under its prefix.
  Each blueprint **re-implements** its feature's core endpoints (the standalone
  apps aren't Blueprints, so importing them directly would be invasive and would
  clash on `app.run`/ports/module-level env reads). Logic and XML are reproduced
  faithfully; only the Answer/callback URLs are rebuilt to include the prefix
  (e.g. `…/otp/otp-answer` instead of `…/otp-answer`).
- **Two Plivo clients:** the India org (`plivo_client`) for voice + message
  history, and the US org (`us_client`, `PLIVO_US_FROM_NUMBER`) for outbound SMS
  (reaches India without DLT). `PLIVO_VERIFY_APP_UUID` drives Verify.
- **`NGROK_HOST`** builds absolute Answer/callback URLs, and the resolved public
  base is shown at the top of the dashboard and on each inbound card.
- **Softphone / WebSocket note:** the softphone uses the **Plivo Browser SDK**,
  whose WebSocket connects to *Plivo's* cloud (`wss://…plivo.com`), **not** to
  this Flask server — so there's no `flask-sock` dependency and no WSGI/WebSocket
  conflict. It's served as its own page at `/softphone/` (opens in a new tab; it
  needs mic permission) and its endpoint/answer routes are fully functional.

## Run it (one Flask + one ngrok)

```bash
pip install -r requirements.txt
python app.py            # listens on :5000
ngrok http 5000          # one tunnel covers every feature
```

Put the ngrok host in the repo-root `.env` as `NGROK_HOST`, then open
<http://localhost:5000/>. For inbound features, set the shown Answer URL on your
Plivo number (or Application) and place a call.

### Config (all from the repo-root `.env`)

`PLIVO_AUTH_ID`, `PLIVO_AUTH_TOKEN`, `PLIVO_FROM_NUMBER` (India) ·
`PLIVO_US_AUTH_ID`, `PLIVO_US_AUTH_TOKEN`, `PLIVO_US_FROM_NUMBER` (US, for SMS) ·
`PLIVO_VERIFY_APP_UUID` (Verify) · `NGROK_HOST` (absolute callback URLs).

## FDE pitch

**One platform, grouped by customer use case.** A customer rarely buys "an SMS
API" — they buy *authentication*, *privacy*, *engagement*. This dashboard maps
Plivo primitives onto those outcomes, so a single tunnel and a single page walk a
prospect from "verify a user" to "mask a number" to "run a conference" to "put a
softphone in the browser" without ever leaving the product. The standalone folders
stay as focused, copyable reference implementations; the dashboard is the
integrated story you demo.
