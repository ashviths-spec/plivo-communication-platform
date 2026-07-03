# Voice Alert (Plivo)

A small Flask service that delivers an **alert message over a phone call** using
[Plivo](https://www.plivo.com/) Voice. You POST a phone number and a message,
and the recipient's phone rings and a synthesized voice reads the message aloud.

## What is a Voice Alert?

A Voice Alert is an automated outbound phone call that speaks a short message.
Unlike SMS or email — which sit in an inbox until someone happens to look — a
ringing phone demands immediate attention. That makes voice the right channel
for **urgent, must-not-miss notifications**.

### When to use it

- **On-call / incident alerts** — "Production database is down" at 3am when a
  Slack ping won't wake anyone.
- **Critical thresholds** — disk full, payment gateway failing, SLA breach.
- **Escalation** — call a human after an automated alert goes unacknowledged.
- **Accessibility / no-data situations** — reaching someone who can take a call
  but can't read a screen.

Use SMS/email instead for routine, non-urgent, or high-volume notifications.

## Flow

```
  Client                Flask app                 Plivo                 Phone
    │  POST /send_alert     │                        │                     │
    │──────────────────────>│                        │                     │
    │                       │ alert_id = uuid4()      │                     │
    │                       │ store {alert_id: msg}   │                     │
    │                       │ calls.create(answer_url │                     │
    │                       │   =/alert_answer?alert_id)                    │
    │                       │────────────────────────>│  place outbound call│
    │                       │                        │────────────────────>│
    │                       │  GET/POST /alert_answer │                     │
    │                       │<────────────────────────│  (call answered)    │
    │                       │ look up msg by alert_id │                     │
    │                       │ return <Speak> + <Hangup>                     │
    │                       │────────────────────────>│  read message aloud │
    │                       │                        │─────────────────────>│  hang up
```

### Endpoints

| Method     | Path            | Purpose                                                                       |
| ---------- | --------------- | ----------------------------------------------------------------------------- |
| `POST`     | `/send_alert`   | Store the message under a new `alert_id` and place the outbound call.         |
| `GET/POST` | `/alert_answer` | Plivo Answer webhook. Looks the message up by `alert_id` and speaks it, then hangs up. Speaks "Alert not found" if the id is unknown. |

The message is stored server-side and only the `alert_id` travels to Plivo in
the Answer URL.

## Configuration

The app reads these from the repo-root `.env` (one level up from this folder):

| Variable            | Example                    | Notes                                     |
| ------------------- | -------------------------- | ----------------------------------------- |
| `PLIVO_AUTH_ID`     | `MAXXXXXXXXXXXXXXXXXX`      | Already present in the shared `.env`.     |
| `PLIVO_AUTH_TOKEN`  | `YyyyyyyyyyyyyyyyyyyyYYYYy` | Already present in the shared `.env`.     |
| `PLIVO_FROM_NUMBER` | `+14155551234`             | A Plivo voice-enabled number you own.     |
| `NGROK_HOST`        | `abcd-1234.ngrok-free.app` | Your public ngrok host (scheme optional). |

> `PLIVO_FROM_NUMBER` and `NGROK_HOST` may not be in the shared `.env` yet — add
> them before running. `NGROK_HOST` may be given with or without `https://`.

## Test locally with ngrok

Plivo must reach `/alert_answer` from the public internet, so tunnel port
`5002` with [ngrok](https://ngrok.com/).

1. **Install deps** (a virtualenv is recommended):

   ```bash
   cd voice-alert
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Start the tunnel** (separate terminal):

   ```bash
   ngrok http 5002
   ```

   Copy the forwarding host, e.g. `abcd-1234.ngrok-free.app`.

3. **Set the extra env vars** in the repo-root `.env`:

   ```
   PLIVO_FROM_NUMBER=+14155551234
   NGROK_HOST=abcd-1234.ngrok-free.app
   ```

4. **Run the app** (listens on `http://localhost:5002`):

   ```bash
   python app.py
   ```

5. **Trigger an alert call:**

   ```bash
   curl -X POST http://localhost:5002/send_alert \
     -H "Content-Type: application/json" \
     -d '{"to_number":"+918185075097","message":"Warning your server is down"}'
   ```

   Answer the call and you'll hear the message read aloud, then the call hangs
   up.

### Tips

- This runs on port **5002** so it can run alongside `voice-otp` (port 5001).
- Watch the Flask console logs for the generated `alert_id` and `request_uuid`.
- If you restart ngrok you get a new host — update `NGROK_HOST` and restart the
  app so the Answer URLs point at the new tunnel.
- The store is in-memory: restarting the app clears any pending alerts.
