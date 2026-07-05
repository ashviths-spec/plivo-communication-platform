# Click2Call

A one-click outbound calling widget. A browser page collects a phone number and
a caller name; clicking **Call Now** triggers Plivo to place an outbound call
from your Plivo number to that destination. When the callee answers, they hear a
short spoken greeting rendered from text-to-speech.

This is the classic "call me" / callback pattern: no dialer, no copy-pasting
numbers, no telephony knowledge on the user's side — just a button on a web page.

## How it works

1. `GET /` serves a Bootstrap page with two inputs (`to_number`, `caller_name`)
   and a **Call Now** button.
2. Clicking the button `POST`s JSON to `/call`.
3. `/call` uses the Plivo SDK to create an outbound call from `PLIVO_FROM_NUMBER`
   to `to_number`, with `answer_url = https://<NGROK_HOST>/answer?name=<caller_name>`.
4. When the callee picks up, Plivo fetches `/answer`, which returns XML:
   `<Speak voice="Polly.Amy">Hi {name}, this is a click to call demo. Thank you
   for connecting.</Speak><Hangup/>`.

## Setup

Reads from the repo-root `.env`:

- `PLIVO_AUTH_ID`
- `PLIVO_AUTH_TOKEN`
- `PLIVO_FROM_NUMBER` — the Plivo number calls originate from
- `NGROK_HOST` — public host so Plivo can reach `/answer`

```bash
pip install -r requirements.txt
python app.py            # listens on :5011
ngrok http 5011          # in another terminal; put the host in .env as NGROK_HOST
```

Then open <http://localhost:5011/> and click **Call Now**, or trigger via curl:

```bash
curl -X POST http://localhost:5011/call \
  -H "Content-Type: application/json" \
  -d '{"to_number":"+918185075097","caller_name":"Ashvith"}'
```

## Use cases

- **Sales callback widgets** — "Talk to sales" button on a pricing page connects
  a prospect instantly instead of leaking them to a contact form.
- **Help-desk "Call me" buttons** — support portals let a stuck user request an
  immediate callback, cutting hold-queue abandonment.
- **Healthcare appointment reminders** — front-desk staff click a patient row to
  place a reminder/confirmation call without touching a handset.
- **Field ops dispatch** — dispatchers one-click-call drivers or technicians from
  an internal web console.
- **Real-estate / lead follow-up** — agents call inbound web leads the moment the
  form is submitted, while intent is hot.

## FDE sell notes

1. **Zero telephony UX for the end user** — it's just a button on a page; Plivo
   handles the PSTN leg, TTS, and call control behind an Answer URL.
2. **Embeds anywhere** — the whole widget is one Flask route + one POST; drop it
   into an existing app, CRM, or admin panel in an afternoon.
3. **Server-side control of who gets called** — the browser never sees the Plivo
   number or credentials; the backend decides `from_`, so numbers can't be abused.
4. **Programmable answer flow** — the greeting is dynamic XML, so it can branch to
   IVR, bridge to an agent, record, or transcribe with the same primitive.
5. **Faster speed-to-lead = more revenue** — click-to-call collapses "fill a form,
   wait for a callback" into seconds, the single biggest lever on conversion.
