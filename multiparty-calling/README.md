# Plivo Multiparty Calls (MPC)

Programmatically build a live, multi-leg phone call. This Flask app dials out to
each participant, bridges them into a single MPC identified by a **friendly
name**, and assigns each a **role** (Agent, Customer, or Supervisor) that
governs what they can hear and do.

## MPC vs. Conference — call center vs. meeting

Both put several people on one call, but they're built for different jobs:

| | **Conference** | **Multiparty Call (MPC)** |
|---|---|---|
| Mental model | A **meeting room** people dial into | A **call center leg-builder** you orchestrate |
| Who initiates | Participants join a room (PIN/URL) | Your server dials each participant out |
| Roles | Everyone's basically equal | First-class **Agent / Customer / Supervisor** roles |
| Coaching | Not built in | **Coach mode** — supervisor whispers to agent only |
| Typical use | Team standup, webinar | Sales/support call with live supervisor oversight |
| Control | Mostly join/leave/mute | Per-participant add/kick/hold/record/coach via API |

Rule of thumb: reach for **Conference** when you want a room people gather in,
and **MPC** when *you* are programmatically assembling a call and need
role-aware control over each leg — the call-center pattern.

## The three roles

- **Agent** — your rep. Talks to the customer; can be coached by a supervisor.
- **Customer** — the external party. Hears the agent, but **not** a supervisor
  who is in coach mode.
- **Supervisor** — oversight. Can silently monitor, and in **coach mode** speak
  to the agent without the customer hearing it.

## Coach mode

Coach mode is the reason MPC exists for contact centers. A supervisor added in
coach mode can **whisper to the agent** — the agent hears the guidance
("offer the annual plan", "escalate this") while the **customer hears nothing**.
It's live, private mentoring layered on top of an ongoing customer conversation:
monitor → whisper → (if needed) barge in.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/start_mpc` | Create an MPC and dial in the initial participants |
| POST | `/add_participant` | Add one more participant to an existing MPC |
| GET | `/mpc/<name>` | Details of one MPC by friendly name |
| GET | `/mpcs` | List all MPCs |
| DELETE | `/mpc/<name>` | Terminate the MPC |

See the `curl` examples at the top of `app.py` for exact payloads.

## FDE sell notes

- **Who buys it:** BPOs and contact centers — sales, support, and collections
  teams that live and die by call quality.
- **Coaching without the customer knowing:** supervisors whisper guidance to
  agents in real time, so reps close more and escalate less.
- **Built-in QA & compliance:** monitor live calls and record per-participant
  tracks — evidence for training and audits out of the box.
- **API-orchestrated, not manual:** your app assembles and tears down calls
  programmatically — no dashboards, no human bridging.
- **Faster ramp for new agents:** live coach mode turns every senior rep into a
  trainer, cutting time-to-productivity on the floor.

## Configuration

Reads from the shared `.env` at the repo root (one level up):

```
PLIVO_AUTH_ID=...
PLIVO_AUTH_TOKEN=...
PLIVO_FROM_NUMBER=+1XXXXXXXXXX
```

## Running it

```bash
pip install -r requirements.txt
python app.py                      # listens on :5007
```
