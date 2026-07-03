# Plivo Call Recording + Transcription

Answer an incoming call with a voicemail-style prompt, **record** the caller's
message, and receive an **automatic transcription** by callback. Recordings and
transcripts are stored in-memory keyed by `CallUUID` and served as JSON.

## The recording XML

When Plivo hits `/voicemail`, we return:

```xml
<Response>
  <Speak voice="Polly.Amy">Please leave a message after the beep. Press pound when done.</Speak>
  <Record action="https://<NGROK_HOST>/handle_recording"
          transcriptionType="auto"
          transcriptionUrl="https://<NGROK_HOST>/handle_transcription"
          maxLength="120" finishOnKey="#" playBeep="true"/>
  <Speak voice="Polly.Amy">Thank you for your message. Goodbye.</Speak>
  <Hangup/>
</Response>
```

Key `<Record>` attributes:

- **`action`** — URL Plivo POSTs to when the recording finishes (gives us
  `RecordUrl`, `RecordingID`, `RecordingDuration`, `From`, `CallUUID`).
- **`transcriptionType="auto"`** — ask Plivo to transcribe the audio.
- **`transcriptionUrl`** — URL Plivo POSTs the transcript to, separately and
  later (`TranscriptionText`, `TranscriptionUrl`, `RecordingID`, `CallUUID`,
  `Status`).
- **`maxLength="120"`** — cap the recording at 120 seconds.
- **`finishOnKey="#"`** — caller presses `#` to stop.
- **`playBeep="true"`** — beep before recording starts.

## Transcription flow (two callbacks, not one)

Recording and transcription arrive as **two separate POSTs at different times**:

1. Caller hangs up (or presses `#`) → Plivo finalizes the audio → POSTs to
   **`/handle_recording`** almost immediately with the `RecordUrl`.
2. Plivo runs transcription in the background → **seconds to minutes later**
   POSTs to **`/handle_transcription`** with the `TranscriptionText`.

Because they're keyed by the same `CallUUID`, this app merges both into one
entry — whichever arrives first creates the record, the second fills in the rest.

## ⚠️ The 20s–2min transcription gotcha

Plivo's **auto transcription only runs on recordings roughly 20 seconds to 2
minutes long**:

- **Under ~20s** → too short; Plivo may skip transcription and
  `/handle_transcription` never fires (or comes back empty).
- **Over ~2min** → beyond the auto-transcription window; you get the recording
  but not a transcript.

That's why `maxLength` is set to `120` (2 min) here. If your test message is a
quick "hi" you'll see `/handle_recording` fire but **no** transcription callback
— that's expected, not a bug. Speak for at least ~20 seconds to reliably get a
transcript.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/voicemail` | Answer XML: greet, record, transcribe, hang up |
| POST | `/handle_recording` | Plivo posts recording metadata → stored by `CallUUID` |
| POST | `/handle_transcription` | Plivo posts the transcript → merged by `CallUUID` |
| GET | `/recordings` | List all stored recordings + transcripts |
| GET | `/recording/<call_uuid>` | One recording + transcript (404 if unknown) |

```bash
curl http://localhost:5010/recordings
curl http://localhost:5010/recording/<call_uuid>
```

## Use cases

- **Compliance** — record and archive calls where a verbal record is legally
  required (consent, disclosures, verbal agreements).
- **Quality assurance** — review support/sales calls, score agents, spot-check
  interactions.
- **Voicemail & missed calls** — capture messages when no one answers, with a
  searchable text transcript.
- **Search & analytics** — transcripts turn audio into text you can search,
  tag, and feed into downstream analysis.

## FDE sell notes

- **Who buys it:** support, sales, and collections teams plus any regulated
  business (finance, healthcare, insurance) that must evidence what was said.
- **Compliance out of the box:** every call archived with a URL and a text
  transcript — audit-ready without extra tooling.
- **Text you can search:** transcripts make thousands of calls searchable and
  taggable instead of un-listenable audio.
- **QA at scale:** review and score interactions from the transcript, not by
  re-listening to every call.
- **Ships fast, extends far:** one Answer URL and two callbacks today; pipe
  transcripts into sentiment, summarization, or CRM tomorrow.

## Configuration

Reads from the shared `.env` at the repo root (one level up):

```
PLIVO_AUTH_ID=...
PLIVO_AUTH_TOKEN=...
NGROK_HOST=abcd-1234.ngrok-free.app
```

## Running & testing

```bash
pip install -r requirements.txt
python app.py                      # listens on :5010
ngrok http 5010                    # expose it publicly
```

Set your Plivo phone number's **Answer URL** to `https://<NGROK_HOST>/voicemail`,
dial in, speak a message, press `#` and hang up, then watch the server logs for
the recording URL followed (shortly after) by the transcription text.
