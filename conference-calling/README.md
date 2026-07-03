# Plivo Conference Calling

A dial-in conference **room**. Anyone who calls the Plivo number is dropped into
the same fixed conference (`friends-conference`) and can hear everyone else.
Everyone is an equal peer — plus a small set of management endpoints to list,
mute, kick, or end the room.

## Conference vs. MPC — equality vs. roles

Both put several people on one call, but they model the call differently:

| | **Conference** | **Multiparty Call (MPC)** |
|---|---|---|
| Mental model | A **room** people dial into | A **call-center leg-builder** you orchestrate |
| Who initiates | Participants call in (shared Answer URL) | Your server dials each participant out |
| Participants | **Equal peers** — everyone hears everyone | First-class **Agent / Customer / Supervisor** roles |
| Coaching / whisper | No | Yes (coach mode — supervisor whispers to agent) |
| Control | Room-level + per-member mute/kick | Per-participant role-aware control |
| Typical use | All-hands, community call, group catch-up | Sales/support call with live supervisor oversight |

Rule of thumb: **Conference** when everyone is a peer in one room;
**MPC** when the call has *roles* and you need asymmetric control (who coaches
whom, who hears whom). See `../multiparty-calling/` for the MPC counterpart.

## Typical use cases

- **All-hands / town halls** — one number, the whole team dials in.
- **Community & interest calls** — a recurring "friends" room anyone can join.
- **Study groups, support circles, group interviews** — casual many-to-many
  audio where everyone is on equal footing.
- **Ad-hoc bridges** — spin up a shared line for an incident call or a quick
  group huddle without scheduling a meeting platform.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/join_conference` | Answer XML that drops the caller into `friends-conference` |
| GET | `/participants` | List active participants (404 if no live conference) |
| DELETE | `/participants/<member_id>` | Kick one participant |
| POST | `/mute/<member_id>` | Mute a participant |
| POST | `/unmute/<member_id>` | Unmute a participant |
| DELETE | `/conference` | End the whole conference (hangs up everyone) |

The Answer XML served on `/join_conference`:

```xml
<Response>
  <Conference enterSound="beep:1" exitSound="beep:1" record="false"
              waitSound="https://s3.amazonaws.com/plivocloud/music.mp3">friends-conference</Conference>
</Response>
```

## FDE sell notes

- **Who buys it:** teams and communities that need a always-there group line —
  internal comms, member orgs, education, event operators.
- **One number, everyone in:** no per-person invites or PINs to manage — share a
  number and people join.
- **Live moderation:** mute the noisy line, kick a bad actor, or end the room —
  all over a simple API.
- **Ships in a day:** it's a single Answer URL plus a handful of REST calls — no
  meeting platform to license.
- **Grows into MPC:** when you outgrow "everyone's equal" and need agent/
  supervisor roles and coaching, the same Plivo account steps up to MPC.

## Configuration

Reads from the shared `.env` at the repo root (one level up):

```
PLIVO_AUTH_ID=...
PLIVO_AUTH_TOKEN=...
```

## Running & testing

```bash
pip install -r requirements.txt
python app.py                      # listens on :5008
ngrok http 5008                    # expose it publicly
```

Then set your Plivo Application / number's **Answer URL** to
`https://<NGROK_HOST>/join_conference`, and have several people dial the Plivo
number — they'll all land in `friends-conference`.
