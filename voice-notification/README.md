# Voice Notification (Plivo)

A Flask service that places **templated, personalized voice calls to a batch of
recipients** using [Plivo](https://www.plivo.com/) Voice. You send one message
template plus a list of per-recipient variables; each person gets their own
rendered message read aloud.

## What is a Voice Notification?

Where [`voice-alert`](../voice-alert) sends a single fixed message to one
number, **Voice Notification** is the batch/personalized cousin: one template,
many recipients, each with their own variables filled in.

```
template:  "Hi {name}, your order {order_id} is out for delivery. Expected by {eta}."
+ vars:    {"name": "Ashvith", "order_id": "12345", "eta": "6 PM"}
= call:    "Hi Ashvith, your order 12345 is out for delivery. Expected by 6 PM."
```

### When to use it

- **Delivery / logistics updates** — "your order is out for delivery".
- **Appointment reminders** — personalized time, doctor, location per patient.
- **Payment / renewal reminders** — amount and due date per customer.
- Any case where you'd send the same *shape* of message to many people but with
  different details, and voice is the right urgency/accessibility channel.

## Flow

```
  Client                     Flask app                    Plivo            Phones
    │  POST /send_notification    │                          │                │
    │────────────────────────────>│                          │                │
    │                             │ validate lengths match    │                │
    │                             │ render each template      │                │
    │                             │   (fail fast on error)    │                │
    │                             │ for each recipient:       │                │
    │                             │   store {nid: message}    │                │
    │                             │   calls.create(answer_url │                │
    │                             │     =/notification_answer?nid)             │
    │                             │──────────────────────────>│  outbound calls│
    │  { notification_ids: [...] }│                          │───────────────>│
    │<────────────────────────────│                          │                │
    │                             │ GET/POST                  │                │
    │                             │   /notification_answer    │                │
    │                             │<──────────────────────────│ (call answered)│
    │                             │ look up msg by nid        │                │
    │                             │ return <Speak>+<Hangup>   │                │
    │                             │──────────────────────────>│  read aloud    │
    │                             │                          │───────────────>│  hang up
```

### Endpoints

| Method     | Path                    | Purpose                                                                     |
| ---------- | ----------------------- | --------------------------------------------------------------------------- |
| `POST`     | `/send_notification`    | Render each recipient's message, store by `notification_id`, place calls. Returns `notification_ids` (plus a per-recipient `notifications` list). |
| `GET/POST` | `/notification_answer`  | Plivo Answer webhook. Looks the message up by `notification_id`, XML-escapes it, speaks it, hangs up. Speaks "Notification not found" for an unknown id. |

### Request body

```json
{
  "to_numbers": ["+918185075097", "+919000000000"],
  "template": "Hi {name}, your order {order_id} is out for delivery. Expected by {eta}.",
  "variables_list": [
    {"name": "Ashvith", "order_id": "12345", "eta": "6 PM"},
    {"name": "Rahul", "order_id": "67890", "eta": "8 PM"}
  ]
}
```

`to_numbers[i]` is paired with `variables_list[i]`, so the two lists must be the
same length.

### Error handling

All rendering happens **before any call is placed**, so a bad template fails the
whole request cleanly (no half-sent batch). Returns HTTP `400` with a clear
message for:

- `to_numbers` missing / empty / not a list
- `template` missing / empty / not a string
- `variables_list` not a list
- **Length mismatch** — e.g. `length mismatch: to_numbers has 2 item(s) but variables_list has 1`
- **Missing template variable** — e.g. `row 1: missing template variable: 'eta' (provided: name, order_id)`
- **Malformed template** — unbalanced braces / positional placeholders

Per-recipient **call** failures don't fail the whole batch: each entry in the
returned `notifications` list carries its own `status` (`call_initiated` or
`failed` with an `error`), and `notification_ids` contains only the successful
ones.

## Configuration

Reads these from the repo-root `.env` (one level up from this folder):

| Variable            | Example                    | Notes                                     |
| ------------------- | -------------------------- | ----------------------------------------- |
| `PLIVO_AUTH_ID`     | `MAXXXXXXXXXXXXXXXXXX`      | Already present in the shared `.env`.     |
| `PLIVO_AUTH_TOKEN`  | `YyyyyyyyyyyyyyyyyyyyYYYYy` | Already present in the shared `.env`.     |
| `PLIVO_FROM_NUMBER` | `+14155551234`             | A Plivo voice-enabled number you own.     |
| `NGROK_HOST`        | `abcd-1234.ngrok-free.app` | Your public ngrok host (scheme optional). |

> Add `PLIVO_FROM_NUMBER` and `NGROK_HOST` to the shared `.env` if they aren't
> there yet. `NGROK_HOST` may be given with or without `https://`.

## Test locally with ngrok

Plivo must reach `/notification_answer` from the public internet, so tunnel port
`5003` with [ngrok](https://ngrok.com/).

1. **Install deps** (a virtualenv is recommended):

   ```bash
   cd voice-notification
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Start the tunnel** (separate terminal):

   ```bash
   ngrok http 5003
   ```

   Copy the forwarding host, e.g. `abcd-1234.ngrok-free.app`.

3. **Set the extra env vars** in the repo-root `.env`:

   ```
   PLIVO_FROM_NUMBER=+14155551234
   NGROK_HOST=abcd-1234.ngrok-free.app
   ```

4. **Run the app** (listens on `http://localhost:5003`):

   ```bash
   python app.py
   ```

5. **Trigger a batch of notification calls:**

   ```bash
   curl -X POST http://localhost:5003/send_notification \
     -H "Content-Type: application/json" \
     -d '{
       "to_numbers": ["+918185075097", "+919000000000"],
       "template": "Hi {name}, your order {order_id} is out for delivery. Expected by {eta}.",
       "variables_list": [
         {"name": "Ashvith", "order_id": "12345", "eta": "6 PM"},
         {"name": "Rahul", "order_id": "67890", "eta": "8 PM"}
       ]
     }'
   ```

   Each number rings and hears its own personalized message.

### Tips

- Runs on port **5003** so it coexists with `voice-otp` (5001) and
  `voice-alert` (5002).
- Watch the Flask console logs for each generated `notification_id`.
- If you restart ngrok you get a new host — update `NGROK_HOST` and restart the
  app so Answer URLs point at the new tunnel.
- The store is in-memory: restarting the app clears any pending notifications.
