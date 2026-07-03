# Plivo Conference Calling + PIN

The same dial-in conference room as `../conference-calling/`, with a **PIN
gate** in front of it. When someone dials the Plivo number they're prompted for
a 4-digit PIN; only a correct PIN admits them to `friends-conference-pin`.

## What is a PIN conference?

An open conference connects **anyone** who dials the number — great for public
community lines, risky for anything private. A PIN conference adds an
authentication step: we answer the call with a `<GetInput>` prompt, collect the
DTMF digits, compare them to the expected PIN, and only then serve the
`<Conference>` XML that places the caller in the room. Wrong PIN → polite
hangup.

## Flow

1. `GET/POST /join_conference` → `<GetInput numDigits="4">` prompting for the
   PIN, posting to `https://<NGROK_HOST>/verify_pin`.
2. `GET/POST /verify_pin` reads `Digits`:
   - Correct → `<Conference enterSound="beep:1" exitSound="beep:1">friends-conference-pin</Conference>`.
   - Wrong → `<Speak>Incorrect PIN. Goodbye.</Speak><Hangup/>`.

The `/participants`, `/mute`, `/unmute`, kick, and end-conference management
endpoints all operate on `friends-conference-pin`.

## Security benefit vs. an open conference

An open conference trusts the phone number alone — if someone has the dial-in
number, they're in, and dial-in numbers get forwarded, screenshotted, and
leaked. A PIN adds **a secret the caller must know**, so possessing the number
isn't enough. That's the difference between "anyone who found the door" and
"anyone who has the key":

- Keeps uninvited callers (and war-dialers) out of a private room.
- Gives you a rotate-able secret — change the PIN per meeting or per week
  without changing the number.
- Simple, universal second factor: works on any phone, no app required.

## Use cases

- **Executive / board meetings** — leadership discussions that must not admit a
  wrong-number caller.
- **Sensitive discussions** — legal, HR, incident/security bridges, M&A.
- **Paid or gated group calls** — office hours, expert sessions, member-only
  rooms where the PIN is the ticket.

## FDE sell notes

- **Who buys it:** any org running private group calls — legal, finance,
  healthcare, security teams, and premium/gated community operators.
- **Keeps the wrong people out:** a knowable PIN gates the room, so a leaked
  dial-in number alone can't get someone in.
- **Rotate on demand:** change the PIN per meeting or per week — no new number,
  no reconfiguring the Plivo app.
- **Zero friction for attendees:** four digits on any phone keypad — no app, no
  account, no install.
- **Ships fast, moderated live:** one Answer URL plus the mute/kick/end API you
  already have — pilot a secure room this week.

## Configuration

Reads from the shared `.env` at the repo root (one level up):

```
PLIVO_AUTH_ID=...
PLIVO_AUTH_TOKEN=...
NGROK_HOST=abcd-1234.ngrok-free.app
```

PIN is hardcoded in `app.py` as `VALID_PIN = "1234"`.

## Running & testing

```bash
pip install -r requirements.txt
python app.py                      # listens on :5009
ngrok http 5009                    # expose it publicly
```

Then set your Plivo Application / number's **Answer URL** to
`https://<NGROK_HOST>/join_conference`. Dial the number, enter PIN `1234` to
join `friends-conference-pin`, and confirm a wrong PIN is rejected.
