# Plivo Number Masking + PIN

Number masking (two people talk through a single Plivo number without seeing
each other's real number) with an extra **authentication gate**: before we
bridge the call, the caller must key in a 4-digit PIN. No correct PIN, no
connection.

## What is PIN masking?

Plain masking answers "*route this caller to the right person, privately*."
PIN masking adds "*…but only if they can prove they're allowed to*."

When a recognized number calls the Plivo number, we don't immediately connect
them — we play a `<GetInput>` prompt asking for their PIN. The DTMF digits are
posted to `/verify_pin`, we compare against the expected PIN for that number,
and only on a match do we return the `<Dial>` XML that bridges the two parties.

## Flow

1. `GET/POST /handle_incoming` — read `From`, normalize (strip `+`).
   - Recognized (customer **or** agent) → prompt for a 4-digit PIN via `<GetInput>`.
   - Unknown → `<Speak>Number not recognized</Speak><Hangup/>`.
2. `GET/POST /verify_pin?from=<number>` — read the captured `Digits`.
   - Correct PIN → `<Dial callerId="PLIVO_FROM_NUMBER"><Number>+<other party></Number></Dial>`.
   - Wrong PIN → `<Speak>Incorrect PIN. Goodbye.</Speak><Hangup/>`.

Numbers are normalized (leading `+` stripped) for all comparisons, and the `+`
is restored when dialing so the destination is proper E.164.

## Security benefit vs. plain masking

Plain masking hides the numbers, but it trusts **caller ID** to decide who
you are — and caller ID can be spoofed. If an attacker spoofs a known
customer's number, plain masking would happily connect them.

PIN masking adds a **second factor the caller must know**, not just a number
they can fake. It turns "I appear to be this number" into "I appear to be this
number *and* I know the secret tied to this session." That's the difference
between identification and authentication — critical when the conversation
itself is sensitive or valuable.

## FDE sell notes

- **Who buys it:** fintech (loan/collections calls), healthcare (patient ↔
  provider), and any high-value transaction desk where a wrong connection is a
  compliance incident.
- **Stops caller-ID spoofing:** a knowable secret gates the bridge, so a spoofed
  number alone can't reach the other party.
- **Audit-friendly:** every connect is preceded by a logged PIN check — easy to
  evidence "we verified the caller" for regulators.
- **Zero hardware, ships fast:** it's an Answer URL plus one extra prompt — pilot
  it on a single number this week.
- **Grows with you:** swap the hardcoded PIN for per-session codes, OTP, or
  time-boxed PINs without changing the call flow.

## Configuration

Reads from the shared `.env` at the repo root (one level up):

```
PLIVO_FROM_NUMBER=+1XXXXXXXXXX
```

Demo mapping (in `app.py`):

```python
CUSTOMER_AGENT_MAP = {
    "918185075097": {"agent": "917416588362", "pin": "1234"},
}
```

## Running & testing

```bash
pip install -r requirements.txt
python app.py                      # listens on :5006
ngrok http 5006                    # expose it publicly
```

Then in the Plivo console set your phone number's **Answer URL** to
`https://<ngrok-host>/handle_incoming` with **method GET**. Call from the
customer phone, enter PIN `1234`, and confirm you're bridged to the agent; call
from the agent phone with the same PIN to reach the customer; enter a wrong PIN
and confirm the call is rejected.
