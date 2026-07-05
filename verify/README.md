# Verify (OTP)

A Flask app that runs one-time-password flows on Plivo's **Verify API**. Verify
is Plivo's managed OTP product: you ask it to verify a number, it generates the
code, delivers it over the channel you pick, enforces expiry and retry limits,
and validates the code for you. You never see, store, or rate-limit the OTP
yourself.

## Endpoints

| Method | Path | Purpose |
| ------ | ---- | ------- |
| POST | `/send_otp` | Start a session: `{"to_number":"+91...","channel":"sms"}` → returns `session_uuid` |
| POST | `/verify_otp` | Validate: `{"session_uuid":"...","otp":"123456"}` → success/failure |
| GET | `/sessions` | List recent Verify sessions |
| GET | `/session/<uuid>` | Get one session's details |

## Setup

Reads from the repo-root `.env`:

- `PLIVO_AUTH_ID`
- `PLIVO_AUTH_TOKEN`

(No `PLIVO_FROM_NUMBER` or `NGROK_HOST` needed — Verify manages delivery and has
no inbound webhook in this flow.)

```bash
pip install -r requirements.txt
python app.py            # listens on :5013
```

## curl examples

```bash
# Send OTP over SMS
curl -X POST http://localhost:5013/send_otp \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+918185075097","channel":"sms"}'

# Send OTP over a Voice call
curl -X POST http://localhost:5013/send_otp \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+918185075097","channel":"voice"}'

# Send OTP over WhatsApp
curl -X POST http://localhost:5013/send_otp \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+918185075097","channel":"whatsapp"}'

# Validate the code the user received
curl -X POST http://localhost:5013/verify_otp \
  -H "Content-Type: application/json" \
  -d '{"session_uuid":"<session_uuid>","otp":"123456"}'

# List recent sessions
curl http://localhost:5013/sessions

# Get one session
curl http://localhost:5013/session/<session_uuid>
```

## What Verify is (vs raw Voice/SMS)

With the raw **SMS** or **Voice** APIs you'd have to build the whole OTP engine
yourself: generate a random code, store it (with a TTL), template the message,
send it, handle "resend", count failed attempts, expire codes, rate-limit per
number, and defend against abuse. **Verify** is the higher-level product that
does all of that behind two calls — `create` (send) and `validate` (check). You
send a phone number and get back a `session_uuid`; you send the user's code and
get back pass/fail. Plivo owns the code lifecycle and the anti-fraud logic.

## Three channels

- **SMS** — the default; the code arrives as a text message.
- **Voice** — Plivo calls the number and reads the code aloud (great as a
  fallback when SMS doesn't land, or for accessibility / landlines).
- **WhatsApp** — the code is delivered in a WhatsApp message, ideal where
  WhatsApp is the primary messaging channel and for better deliverability/UX.

The same `session_uuid` / `validate` flow works identically across all three, so
you can offer channel fallback ("didn't get the text? try a call") with no extra
integration.

## Fraud detection features

- **Automatic rate limiting** per number/session so an attacker can't hammer a
  target with OTP requests (SMS-pumping / toll-fraud protection).
- **Attempt limits + expiry** — codes expire quickly and only allow a bounded
  number of guesses before the session locks.
- **Geo / traffic controls** — restrict which countries or number ranges can be
  verified to block premium-rate and pumping fraud.
- **Managed code generation** — codes are generated server-side with proper
  entropy; nothing sensitive lives in your app or logs.

## Why use Verify instead of building OTP yourself

1. **Less code, fewer bugs** — no code store, TTLs, retry counters, or templating
   to write and maintain.
2. **Security by default** — rate limiting, expiry, and pumping-fraud protection
   are built in, not something you have to remember to add.
3. **Multi-channel for free** — SMS, Voice, and WhatsApp fallback with one API.
4. **Global deliverability + compliance** — Plivo handles routing, sender
   requirements, and regional rules so codes actually arrive.
5. **Lower fraud/telecom cost** — abuse controls cut the SMS-pumping bills that
   sink naive home-grown OTP systems.

## FDE sell notes

1. **Two calls, done** — `create` to send, `validate` to check; a full OTP flow
   ships in an afternoon instead of a sprint.
2. **Channel fallback out of the box** — SMS → Voice → WhatsApp on the same
   session lifts verification success rates in low-connectivity markets.
3. **Anti-fraud is the real value** — built-in rate limiting and geo controls
   directly cut SMS-pumping losses, an easy ROI story for the buyer.
4. **No sensitive state in the customer's app** — codes never touch their DB or
   logs, shrinking their compliance and breach surface.
5. **Consolidates the stack** — same Plivo account/credentials as their Voice and
   SMS usage; one vendor, one bill, one integration surface.
