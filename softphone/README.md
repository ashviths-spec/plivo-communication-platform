# Browser Softphone

A softphone that runs entirely in the browser using the **Plivo Browser SDK**.
No desk phone, no dialer app, no phone number on the client — just a web page
that registers a Plivo Endpoint over WebRTC and places calls.

## Endpoints

| Method | Path | Purpose |
| ------ | ---- | ------- |
| GET | `/` | Serves the softphone page (Register / Call / Hang Up + status) |
| GET | `/endpoint` | Mints a Plivo Endpoint and returns `{username, password}` for the browser to log in with |

## What the Plivo Browser SDK is

The [Plivo Browser SDK](https://cdn.plivo.com/sdk/browser/v2/plivo.min.js)
is a JavaScript library that turns a web page into a **WebRTC softphone**. It logs
in as a Plivo **Endpoint** (a SIP-registerable identity — username/password) and
then sends and receives real voice calls directly from the browser's audio
devices. The browser is the phone.

The flow in this app:

```
Browser "Register" ─▶ GET /endpoint ─▶ plivo_client.endpoints.create(...)
        ▲                                        │
        └──────── {username, password} ──────────┘
        │
plivoWebSdk.client.login(username, password)   ← WebRTC registration
        │
plivoWebSdk.client.call("+1415…")              ← outbound call
plivoWebSdk.client.hangup()                    ← end call
```

The page wires the SDK's events (`onLogin`, `onCalling`, `onCallAnswered`,
`onCallTerminated`, `onCallFailed`, …) to a live status display so you can watch
the endpoint and call state change.

## What a WebRTC softphone is

**WebRTC** is the browser's built-in real-time audio/video stack. A **softphone**
is a phone implemented in software. Put together: a phone that lives in a browser
tab, using the computer's mic and speakers, with the media carried over IP via
WebRTC. Plivo bridges that WebRTC leg to the PSTN, so a browser can call any
regular phone number (and be called back).

## Setup

Reads from the repo-root `.env`:

- `PLIVO_AUTH_ID`
- `PLIVO_AUTH_TOKEN`
- `PLIVO_FROM_NUMBER`

```bash
pip install -r requirements.txt
python app.py            # listens on :5016
```

Then open <http://localhost:5016/>, click **Register**, enter an E.164 number,
and click **Call**. The browser will ask for microphone permission.

> Note: each **Register** mints a fresh throwaway endpoint. In production you'd
> map endpoints to real users, reuse them, and mint the short-lived credentials
> server-side per authenticated user (never hardcode them in the page).

## Use cases

- **Support agents dialing from the browser** — agents take and place calls from
  a helpdesk web app; no hardware, no separate softphone install.
- **Sales dialer widgets** — embed click-to-dial in a CRM so reps call leads
  straight from the record they're looking at.
- **Remote / distributed agents** — anyone with a laptop and a headset becomes a
  full phone agent, no VPN to an on-prem PBX required.
- **Kiosks & in-app calling** — "call us" buttons in web apps that connect the
  user without leaving the page or dialing manually.

## FDE sell notes

1. **Zero hardware, instant onboarding** — an agent is call-ready in a browser
   tab; no desk phones, PBX, or client install to provision.
2. **Endpoints = programmable identities** — mint per-user SIP credentials from
   the API, so provisioning and de-provisioning agents is a backend call.
3. **Embeds into the app they already use** — the SDK drops into a CRM/helpdesk,
   so calling happens where the work happens (higher adoption, better data).
4. **WebRTC ↔ PSTN bridge included** — browsers call real phone numbers and
   receive calls; Plivo handles the media and telco side.
5. **Remote-work ready** — location-independent agents scale up or down instantly,
   turning contact-center capacity into a software dial.
