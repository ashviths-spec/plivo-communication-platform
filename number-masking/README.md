# Plivo Number Masking

Let two people talk on the phone through a single Plivo number **without either
of them ever seeing the other's real phone number**. This demo implements it
the DIY way — Plivo hits our Flask app, and we answer with XML that bridges the
call.

## What is number masking?

Number masking (a.k.a. "number privacy" or "proxy calling") puts a Plivo number
in the middle of a conversation. Both parties dial — or are connected through —
that one masking number, and Plivo relays the audio. The customer sees the
masking number, the agent sees the masking number, and nobody's personal
digits leak.

When the interaction is over, the mapping is torn down, so the same masking
number can be recycled for the next pair of people.

## Real-world examples

- **Swiggy / food delivery** — you call the delivery partner about your order,
  but you're really calling a Swiggy number that forwards to them. Neither of
  you keeps the other's number after the order is delivered.
- **Uber / Ola** — rider ↔ driver coordination ("I'm at the gate") happens
  through the app's proxy number, so the driver can't text you next week.
- **Airbnb** — guest ↔ host messaging and calls route through Airbnb, keeping
  personal contact details private until (and after) a stay.

The common thread: a **temporary, private bridge** between two strangers who
have a legitimate reason to talk *right now* but shouldn't own each other's
contact info forever.

## Approach A (Session API) vs. Approach B (DIY XML)

**Approach A — Plivo Masking / Session API.** Plivo offers a managed masking
product where you create a *session* via API, hand it two real numbers, and
Plivo allocates a masking number, enforces the mapping, handles expiry, and
gives you recording/CDR out of the box. You manage sessions, not call flow.

**Approach B — DIY XML (this demo).** You own a Plivo number, point its Answer
URL at your own server, and when a call comes in you look up who's calling and
respond with `<Dial>` XML that bridges them to the right party. You control the
routing logic entirely in your app.

| | **A: Session API** | **B: DIY XML** |
|---|---|---|
| Who holds the mapping | Plivo (managed sessions) | Your app / your DB |
| Masking number pool | Managed & recycled by Plivo | You manage your own numbers |
| Session expiry, limits | Built in | You build it |
| Control over call flow | Limited to product features | Total (IVR, whisper, recording, etc.) |
| Setup cost | Higher-level, less code | A few lines of XML |
| Best when | You want a turnkey privacy product | You want full control / to learn the mechanics |

**Why we picked B:** it's transparent and self-contained — you can see exactly
how the bridge works, run it against a single Plivo number with just an Answer
URL, and extend the routing however you like (add IVR, recording, business-hours
rules) without being boxed in by a managed product. It's the better teaching
and prototyping tool.

## How this demo works

1. A hardcoded `CUSTOMER_AGENT_MAP` pairs a customer number with an agent number.
2. Plivo hits `GET/POST /handle_masked_incoming` with `From` and `To`.
3. We look up the caller:
   - **Customer calling in** → `<Dial callerId="PLIVO_FROM_NUMBER"><Number>agent</Number></Dial>`
   - **Agent calling in** → reverse lookup → dial the customer.
   - **Unknown** → `<Speak>Number not recognized</Speak><Hangup/>`.

Both legs use `PLIVO_FROM_NUMBER` as the caller ID, so the real numbers stay hidden.

## Configuration

Reads from the shared `.env` at the repo root (one level up):

```
PLIVO_FROM_NUMBER=+1XXXXXXXXXX
```

## Running & testing

```bash
pip install -r requirements.txt
python app.py                      # listens on :5005
ngrok http 5005                    # expose it publicly
```

Then in the Plivo console, set your phone number's **Answer URL** to
`https://<ngrok-host>/handle_masked_incoming` with **method GET**. Call the
Plivo number from the customer phone (rings the agent) and from the agent phone
(rings the customer), and confirm neither side sees the other's real number.

## Sell notes (FDE pitch)

- **Privacy that builds trust:** your users talk without ever exposing personal numbers — table stakes for marketplaces and gig platforms.
- **You own the number, not us:** one Plivo number becomes a reusable, recyclable bridge for every customer↔agent pair.
- **Ships in an afternoon:** it's an Answer URL and a few lines of XML — no heavy integration, easy to pilot.
- **Fully in your control:** bolt on call recording, IVR, business-hours routing, or masking-session expiry whenever you're ready.
- **Scales with you:** start DIY today, graduate to Plivo's managed Session API when you want turnkey session management — same platform, no re-platforming.
