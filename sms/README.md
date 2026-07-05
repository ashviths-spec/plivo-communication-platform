# SMS (India / USA / International)

A Flask app that sends SMS through Plivo — single and bulk — and tracks delivery
via webhooks. The same code path works globally; what changes region-to-region
is the **sender** you're allowed to use and the **local compliance registration**
behind it.

## Endpoints

| Method | Path | Purpose |
| ------ | ---- | ------- |
| POST | `/send_sms` | Send one message: `{"to_number":"+91...","message":"hi"}` |
| POST | `/send_sms_bulk` | Send one message to many numbers in a single API call: `{"to_numbers":["+91...","+1..."],"message":"hi"}` |
| GET | `/messages` | List the 20 most recent messages |
| GET | `/message/<uuid>` | Fetch one message by `message_uuid` |
| POST | `/message_status` | Webhook Plivo calls with delivery-status updates |

Bulk sends exploit Plivo's `<`-separated `dst`: the app joins the list into
`"+91123<+1456<+44789"` so all destinations go out in one request.

## Setup

Reads from the repo-root `.env`:

- `PLIVO_AUTH_ID`
- `PLIVO_AUTH_TOKEN`
- `PLIVO_FROM_NUMBER` — the sender (long code / short code / sender ID)
- `NGROK_HOST` — public host so Plivo can reach `/message_status`

```bash
pip install -r requirements.txt
python app.py            # listens on :5012
ngrok http 5012          # public tunnel for the delivery webhook
```

## curl examples

```bash
# India
curl -X POST http://localhost:5012/send_sms \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+918185075097","message":"Hello from Plivo"}'

# USA
curl -X POST http://localhost:5012/send_sms \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+14155552671","message":"Hello from Plivo"}'

# International (UK)
curl -X POST http://localhost:5012/send_sms \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+447700900123","message":"Hello from Plivo"}'

# Bulk (mixed regions, one API call)
curl -X POST http://localhost:5012/send_sms_bulk \
  -H "Content-Type: application/json" \
  -d '{"to_numbers":["+918185075097","+14155552671","+447700900123"],"message":"Hi all"}'

# List recent messages
curl http://localhost:5012/messages

# Get one message
curl http://localhost:5012/message/<message_uuid>
```

## Regional differences (read before you send to real numbers)

- **India — DLT registration (mandatory).** Under TRAI rules, every sender must
  register on a DLT platform: register the entity, the Header/Sender ID, and each
  message **template** (content must match a pre-approved template or it's
  blocked). Traffic splits into **transactional/service** vs **promotional**, and
  promotional is subject to DND scrubbing. Use a registered **6-char sender ID**
  (e.g. `PLIVOX`); long codes are generally not for A2P in India.
- **USA — 10DLC.** A2P traffic on 10-digit long codes must go through **10DLC**:
  register a **Brand** and a **Campaign** with the carriers (via TCR). Throughput
  and daily caps are tied to your trust score. Alternatives: **toll-free**
  (requires verification) or **short codes** (highest throughput, slowest to
  provision). Unregistered long-code A2P gets filtered/blocked.
- **International — sender IDs.** Many countries (much of Europe, the Middle East,
  APAC) support **alphanumeric sender IDs** (e.g. `PLIVO`) — but these are often
  **one-way** (no replies), and some countries require **pre-registration** of the
  sender ID. Rules, allowed sender types, and whether concatenation/Unicode is
  supported vary per country; always check Plivo's country-specific guidelines.

## Delivery reports

Set the message `url` to `/message_status` (this app does that automatically).
Plivo then POSTs status callbacks as the message moves through
`queued → sent → delivered` (or `failed`/`undelivered`), including the
`MessageUUID`, `Status`, and any error code. The webhook logs the full payload;
in production you'd persist it keyed by `MessageUUID` for reporting and retries.

## FDE sell notes

1. **One API, every region** — the same `messages.create` reaches India, the US,
   and 190+ countries; you scale globally without rewriting the send path.
2. **Bulk in a single call** — the `<`-separated `dst` fans one request out to
   thousands of numbers, cutting latency and API overhead for campaigns/alerts.
3. **Compliance is a feature, not a blocker** — Plivo supports DLT (India) and
   10DLC (US) registration, so regulated senders get deliverability out of the box.
4. **Closed-loop delivery** — status webhooks give real-time delivered/failed
   signals to drive retries, dashboards, and SLA reporting.
5. **Drop-in for any workflow** — OTPs, alerts, notifications, and two-way support
   all ride the same primitive; integrates behind an existing app in hours.
