# Plivo Call Recording + Transcription
#
# Answer an incoming call with a voicemail prompt, record the caller's message,
# and receive an automatic transcription via callback. Recordings and their
# transcripts are stored in-memory keyed by CallUUID and exposed as JSON.
#
# How to test locally:
#   (a) Start Flask + ngrok:
#         python app.py            # listens on :5010
#         ngrok http 5010
#   (b) In the Plivo console, set your phone number's Answer URL to:
#         https://<NGROK_HOST>/voicemail
#   (c) Dial the Plivo number, speak a message after the beep, press # (or wait),
#       then hang up. Watch the server logs: /handle_recording fires first with
#       the RecordUrl, then /handle_transcription fires (seconds later) with the
#       TranscriptionText.
#
# Inspect what was captured:
#   curl http://localhost:5010/recordings
#   curl http://localhost:5010/recording/<call_uuid>

import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request, Response

# Load the shared .env from the repo root (one level up from call-recording/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

app = Flask(__name__)

# In-memory store: { call_uuid: { recording fields..., transcription... } }.
# Fine for a demo; use a database in production.
recordings = {}


def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


@app.route("/voicemail", methods=["GET", "POST"])
def voicemail():
    """Answer XML: greet, record with auto-transcription, then hang up."""
    base = _base_url()
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Speak voice="Polly.Amy">Please leave a message after the beep. '
        'Press pound when done.</Speak>'
        '<Record action="{base}/handle_recording" '
        'transcriptionType="auto" '
        'transcriptionUrl="{base}/handle_transcription" '
        'maxLength="120" finishOnKey="#" playBeep="true"/>'
        '<Speak voice="Polly.Amy">Thank you for your message. Goodbye.</Speak>'
        "<Hangup/>"
        "</Response>"
    ).format(base=base)
    return Response(xml, mimetype="application/xml")


@app.route("/handle_recording", methods=["POST"])
def handle_recording():
    """Plivo posts recording metadata once the recording is ready."""
    fields = request.values.to_dict()
    app.logger.info("Recording callback: %s", fields)

    call_uuid = fields.get("CallUUID")
    if call_uuid:
        entry = recordings.setdefault(call_uuid, {})
        entry.update(
            {
                "call_uuid": call_uuid,
                "record_url": fields.get("RecordUrl"),
                "recording_id": fields.get("RecordingID"),
                "recording_duration": fields.get("RecordingDuration"),
                "from": fields.get("From"),
            }
        )

    return "OK", 200


@app.route("/handle_transcription", methods=["POST"])
def handle_transcription():
    """Plivo posts the transcript (seconds to minutes after the recording)."""
    fields = request.values.to_dict()
    app.logger.info("Transcription callback: %s", fields)

    # Plivo's transcription callback uses lowercase field names: the transcript
    # text arrives as "transcription" and the call id as "call_uuid" — unlike the
    # recording callback which uses "CallUUID". Merge by that same call_uuid so
    # GET /recordings shows the recording and its transcript together.
    call_uuid = fields.get("call_uuid")
    if call_uuid:
        entry = recordings.setdefault(call_uuid, {"call_uuid": call_uuid})
        entry.update(
            {
                "transcription_text": fields.get("transcription"),
                "transcription_url": fields.get("transcription_url", fields.get("TranscriptionUrl")),
                "transcription_status": fields.get("status", fields.get("Status")),
                "recording_id": fields.get("recording_id", entry.get("recording_id")),
            }
        )

    return "OK", 200


@app.route("/recordings", methods=["GET"])
def list_recordings():
    """All stored recordings + transcripts."""
    return jsonify({"recordings": list(recordings.values())}), 200


@app.route("/recording/<call_uuid>", methods=["GET"])
def get_recording(call_uuid):
    """One recording + transcript by CallUUID."""
    entry = recordings.get(call_uuid)
    if not entry:
        return jsonify({"error": "recording not found", "call_uuid": call_uuid}), 404
    return jsonify(entry), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5010, debug=True)
