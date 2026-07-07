# Plivo SIP Outbound Calling
#
# Place outbound calls that terminate to a SIP endpoint (a SIP URI) instead of a
# PSTN phone number. Plivo dials out and, on answer, returns XML that <Dial>s a
# <User> SIP URI — bridging the call to a SIP provider (e.g. LiveKit, a PBX, or a
# WebRTC softphone) on the other end.
#
# IMPORTANT — what end-to-end SIP outbound actually requires:
#   1. A Plivo *outbound (termination) trunk* configured in the Plivo console,
#      authorized to route to your SIP domain. Without a trunk, Plivo will place
#      the call but the SIP leg won't terminate anywhere.
#   2. A SIP provider on the receiving end (this demo targets LiveKit's SIP
#      ingress at sip.livekit.cloud) that accepts the INVITE and joins it to a
#      room / agent / softphone.
#   This Flask app only produces the call + the answer XML; the trunk and the SIP
#   provider are configured out-of-band.
#
# Working reference: the flagship *AI Voice Receptionist* uses exactly this path —
# Plivo SIP outbound → LiveKit room → a real-time AI agent answers.
#
# How to test locally:
#   (a) Start Flask + ngrok:
#         python app.py            # listens on :5015
#         ngrok http 5015
#   (b) Put the ngrok host in the repo-root .env as NGROK_HOST.
#   (c) Dial a raw SIP URI:
#         curl -X POST http://localhost:5015/call_sip_user \
#           -H "Content-Type: application/json" \
#           -d '{"sip_uri":"sip:user@phone.plivo.com"}'
#   (d) Or dial a LiveKit room by name (builds the SIP URI for you):
#         curl -X POST http://localhost:5015/call_livekit_room \
#           -H "Content-Type: application/json" \
#           -d '{"room_name":"support-42"}'

import os
from urllib.parse import quote

from dotenv import load_dotenv
from flask import Flask, jsonify, request, Response
import plivo

# Load the shared .env from the repo root (one level up from sip-outbound/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

# LiveKit's SIP ingress host. Rooms are addressed as sip:room-<name>@<this host>.
LIVEKIT_SIP_HOST = "sip.livekit.cloud"

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)


def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


def _xml_escape(text):
    """Escape characters that would break the Plivo XML response."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _place_sip_call(sip_uri):
    """Place an outbound call whose Answer URL will <Dial> the given SIP URI."""
    answer_url = "{base}/sip_answer?sip_uri={uri}".format(
        base=_base_url(), uri=quote(sip_uri)
    )
    resp = plivo_client.calls.create(
        from_=PLIVO_FROM_NUMBER,
        to_=sip_uri,  # Plivo accepts a SIP URI as the destination
        answer_url=answer_url,
        answer_method="POST",
    )
    request_uuid = resp.get("request_uuid", resp) if hasattr(resp, "get") else resp
    app.logger.info("Placed SIP call to %s (request_uuid=%s)", sip_uri, request_uuid)
    return str(request_uuid)


@app.route("/call_sip_user", methods=["POST"])
def call_sip_user():
    """Place an outbound call that bridges to a raw SIP URI."""
    data = request.get_json(silent=True) or {}
    sip_uri = (data.get("sip_uri") or "").strip()
    if not sip_uri:
        return jsonify({"error": "sip_uri is required"}), 400
    if not sip_uri.startswith("sip:"):
        return jsonify({"error": "sip_uri must start with 'sip:'"}), 400

    request_uuid = _place_sip_call(sip_uri)
    return jsonify(
        {"status": "call_initiated", "sip_uri": sip_uri, "request_uuid": request_uuid}
    ), 200


@app.route("/call_livekit_room", methods=["POST"])
def call_livekit_room():
    """Convenience: dial a LiveKit room by name.

    Builds the LiveKit SIP URI (sip:room-<name>@sip.livekit.cloud) and dials it.
    This is the shape the flagship AI Voice Receptionist uses to bridge a Plivo
    call into a LiveKit room where a real-time AI agent is waiting.
    """
    data = request.get_json(silent=True) or {}
    room_name = (data.get("room_name") or "").strip()
    if not room_name:
        return jsonify({"error": "room_name is required"}), 400

    sip_uri = "sip:room-{room}@{host}".format(room=room_name, host=LIVEKIT_SIP_HOST)
    request_uuid = _place_sip_call(sip_uri)
    return jsonify(
        {
            "status": "call_initiated",
            "room_name": room_name,
            "sip_uri": sip_uri,
            "request_uuid": request_uuid,
        }
    ), 200


@app.route("/sip_answer", methods=["GET", "POST"])
def sip_answer():
    """Answer XML: <Dial> the SIP URI so Plivo bridges the call to the SIP leg."""
    sip_uri = request.values.get("sip_uri", "")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        "<Dial>"
        "<User>{uri}</User>"
        "</Dial>"
        "</Response>"
    ).format(uri=_xml_escape(sip_uri))
    return Response(xml, mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5015, debug=True)
