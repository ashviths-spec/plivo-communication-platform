# Voice OTP (Plivo)

A small Flask service that delivers a **one-time password over a phone call**
using [Plivo](https://www.plivo.com/) Voice, and then verifies the code the
caller keys back in on the same call.

## What is Voice OTP?

An OTP (one-time password) is a short, single-use code used to prove someone
controls a phone number or account. Instead of sending it by SMS, **Voice OTP**
places an automated phone call and reads the code aloud. It's useful when SMS is
unreliable/blocked, for accessibility, or as a fallback channel.

This demo goes one step further: after reading the code out loud, it asks the
caller to **type the 6 digits back on the keypad** and confirms whether they
match — a full challenge/response over voice.

## Flow

```
  Client                Flask app                 Plivo                 Phone
    │  POST /dispatch_otp   │                        │                     │
    │──────────────────────>│                        │                     │
    │                       │ generate 6-digit OTP    │                     │
    │                       │ store {call_uuid: OTP}  │                     │
    │                       │ calls.create(answer_url │                     │
    │                       │   =/otp-answer?call_uuid)                     │
    │                       │────────────────────────>│  place outbound call│
    │                       │                        │────────────────────>│
    │                       │   GET/POST /otp-answer  │                     │
    │                       │<────────────────────────│  (call answered)    │
    │                       │ look up OTP by call_uuid│                     │
    │                       │ return <Speak> + <GetInput>                   │
    │                       │────────────────────────>│  read code aloud,   │
    │                       │                        │─────────────────────>│  collect 6 digits
    │                       │   POST /verify_otp      │                     │
    │                       │<────────────────────────│  Digits=......      │
    │                       │ compare to stored OTP   │                     │
    │                       │ return <Speak> + <Hangup>                     │
    │                       │────────────────────────>│  "success/failed"   │
    │                       │                        │─────────────────────>│  goodbye, hang up
```

### Endpoints

| Method     | Path            | Purpose                                                                 |
| ---------- | --------------- | ----------------------------------------------------------------------- |
| `POST`     | `/dispatch_otp` | Generate an OTP, store it by `call_uuid`, place the outbound call.      |
| `GET/POST` | `/otp-answer`   | Plivo Answer webhook. Returns XML that speaks the OTP and gathers input. |
| `POST`     | `/verify_otp`   | Plivo action webhook. Compares entered digits to the stored OTP.        |

**Security note:** the OTP is *never* put in a URL. `/dispatch_otp` generates a
random `call_uuid`, stores `{call_uuid: otp}` in memory, and sends only that
`call_uuid` to Plivo in the Answer URL. Every webhook looks the OTP up
server-side by `call_uuid`. The code is popped from the store after
verification so it can't be reused.

## Configuration

The app reads these from the repo-root `.env` (one level up from this folder):

| Variable            | Example                          | Notes                                    |
| ------------------- | -------------------------------- | ---------------------------------------- |
| `PLIVO_AUTH_ID`     | `MAXXXXXXXXXXXXXXXXXX`            | Already present in the shared `.env`.    |
| `PLIVO_AUTH_TOKEN`  | `YyyyyyyyyyyyyyyyyyyyYYYYy`       | Already present in the shared `.env`.    |
| `PLIVO_FROM_NUMBER` | `+14155551234`                   | A Plivo voice-enabled number you own.    |
| `NGROK_HOST`        | `abcd-1234.ngrok-free.app`       | Your public ngrok host (scheme optional).|

> `PLIVO_FROM_NUMBER` and `NGROK_HOST` are **not** in the shared `.env` yet — add
> them before running. `NGROK_HOST` may be given with or without `https://`.

## Test locally with ngrok

Plivo needs to reach your webhooks from the public internet, so tunnel port
`5001` with [ngrok](https://ngrok.com/).

1. **Install deps** (a virtualenv is recommended):

   ```bash
   cd voice-otp
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Start the tunnel** (in a separate terminal):

   ```bash
   ngrok http 5001
   ```

   Copy the forwarding host, e.g. `abcd-1234.ngrok-free.app`.

3. **Set the two extra env vars** in the repo-root `.env`:

   ```
   PLIVO_FROM_NUMBER=+14155551234
   NGROK_HOST=abcd-1234.ngrok-free.app
   ```

4. **Run the app:**

   ```bash
   python app.py
   ```

   It listens on `http://localhost:5001`.

5. **Trigger a call to your phone:**

   ```bash
   curl -X POST http://localhost:5001/dispatch_otp \
     -H "Content-Type: application/json" \
     -d '{"to_number":"+918185075097"}'
   ```

   Answer the call: you'll hear the 6-digit code read out (spelled digit by
   digit), then a prompt to key it back in. Enter the digits to hear
   "Verification successful. Goodbye." — or a wrong code for
   "Verification failed. Goodbye."

### Tips

- Watch the Flask console logs to see the generated OTP and the digits Plivo
  reports for each call (`Verify call_uuid=... entered=... expected=...`).
- If you restart ngrok you get a new host — update `NGROK_HOST` and restart the
  app so the Answer URLs point at the new tunnel.
- The store is in-memory: restarting the app clears any pending OTPs.
