# Plivo Outbound Audio Streaming
#
# Place an outbound call and have Plivo stream the call's audio to our WebSocket
# in real time. We don't play the audio back here — we just observe the stream
# lifecycle (start / media / stop) and record metadata. This is the plumbing
# that real-time transcription, sentiment analysis, and AI voice agents sit on.
#
# How to test locally:
#   (a) Start Flask + ngrok (one tunnel covers both HTTP and the WebSocket):
#         python app.py            # listens on :5014
#         ngrok http 5014
#   (b) Put the ngrok host in the repo-root .env as NGROK_HOST, e.g.
#         NGROK_HOST=abcd-1234.ngrok-free.app
#   (c) Kick off a streamed call:
#         curl -X POST http://localhost:5014/start_stream_call \
#           -H "Content-Type: application/json" \
#           -d '{"to_number":"+918185075097"}'
#   (d) Answer the call and speak. Watch the server logs: a "start" event, a
#       running "media" chunk count, then a "stop" event when the call ends.
#   (e) Inspect recorded streams:
#         curl http://localhost:5014/streams

import json
import os
from datetime import datetime, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, request, Response
from flask_sock import Sock
import plivo

# Load the shared .env from the repo root (one level up from audio-stream-outbound/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

app = Flask(__name__)
sock = Sock(app)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)

# In-memory record of every stream we've seen. Fine for a demo; use a database
# (and don't keep raw audio in memory) in production.
# { stream_id: {call_id, stream_id, chunk_count, start_ts, stop_ts, duration} }
streams = {}


def _host():
    """Bare host without scheme, for building ws:// / https:// URLs."""
    host = NGROK_HOST
    for scheme in ("http://", "https://"):
        if host.startswith(scheme):
            host = host[len(scheme):]
    return host


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


@app.route("/start_stream_call", methods=["POST"])
def start_stream_call():
    """Place an outbound call whose audio Plivo will stream to our WebSocket."""
    data = request.get_json(silent=True) or {}
    to_number = (data.get("to_number") or "").strip()
    if not to_number:
        return jsonify({"error": "to_number is required"}), 400

    answer_url = "https://{host}/stream_answer".format(host=_host())
    resp = plivo_client.calls.create(
        from_=PLIVO_FROM_NUMBER,
        to_=to_number,
        answer_url=answer_url,
        answer_method="POST",
    )
    request_uuid = resp.get("request_uuid", resp) if hasattr(resp, "get") else resp
    app.logger.info("Started stream call to %s (request_uuid=%s)", to_number, request_uuid)
    return jsonify({"status": "call_initiated", "request_uuid": str(request_uuid)}), 200


@app.route("/stream_answer", methods=["GET", "POST"])
def stream_answer():
    """Answer XML: greet, then stream the call audio to our /ws WebSocket."""
    ws_url = "wss://{host}/ws".format(host=_host())
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Speak voice="Polly.Amy">Streaming your audio for analysis. Speak now.</Speak>'
        '<Stream bidirectional="false" '
        'contentType="audio/x-mulaw;rate=8000" '
        'keepCallAlive="true">{ws_url}</Stream>'
        "</Response>"
    ).format(ws_url=ws_url)
    return Response(xml, mimetype="application/xml")


@sock.route("/ws")
def ws(ws):
    """Receive Plivo's audio stream. We log lifecycle events + a chunk count, but
    never log the raw audio payloads themselves."""
    stream_id = None
    call_id = None
    chunk_count = 0
    start_ts = None

    try:
        while True:
            raw = ws.receive()
            if raw is None:
                break
            try:
                msg = json.loads(raw)
            except (ValueError, TypeError):
                # Non-JSON frame (shouldn't happen with Plivo's protocol); skip.
                continue

            event = msg.get("event")

            if event == "start":
                start = msg.get("start", {})
                stream_id = msg.get("streamId") or start.get("streamId")
                call_id = start.get("callId") or msg.get("callId")
                start_ts = _now_iso()
                streams[stream_id] = {
                    "call_id": call_id,
                    "stream_id": stream_id,
                    "chunk_count": 0,
                    "start_ts": start_ts,
                    "stop_ts": None,
                    "duration": None,
                }
                app.logger.info(
                    "[stream start] stream_id=%s call_id=%s at %s",
                    stream_id, call_id, start_ts,
                )

            elif event == "media":
                chunk_count += 1
                if stream_id in streams:
                    streams[stream_id]["chunk_count"] = chunk_count
                # Log every 50th chunk so we don't flood the console; never log
                # the base64 audio payload itself.
                if chunk_count % 50 == 0:
                    app.logger.info(
                        "[stream media] stream_id=%s chunks=%d",
                        stream_id, chunk_count,
                    )

            elif event == "stop":
                stop_ts = _now_iso()
                duration = _duration(start_ts, stop_ts)
                if stream_id in streams:
                    streams[stream_id]["stop_ts"] = stop_ts
                    streams[stream_id]["duration"] = duration
                    streams[stream_id]["chunk_count"] = chunk_count
                app.logger.info(
                    "[stream stop] stream_id=%s chunks=%d duration=%ss at %s",
                    stream_id, chunk_count, duration, stop_ts,
                )
                break
    finally:
        app.logger.info(
            "[stream closed] stream_id=%s total_chunks=%d", stream_id, chunk_count
        )


def _duration(start_ts, stop_ts):
    """Seconds between two ISO timestamps, or None if start is missing."""
    if not start_ts or not stop_ts:
        return None
    start = datetime.fromisoformat(start_ts)
    stop = datetime.fromisoformat(stop_ts)
    return round((stop - start).total_seconds(), 2)


@app.route("/streams", methods=["GET"])
def list_streams():
    """Return metadata for every stream we've observed."""
    return jsonify({"streams": list(streams.values()), "count": len(streams)}), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5014, debug=True)
