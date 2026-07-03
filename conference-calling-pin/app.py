# Plivo Conference Calling + PIN authentication
#
# Same dial-in conference room as conference-calling/, but callers must enter a
# 4-digit PIN before they're placed into the room. No correct PIN, no entry.
# The protected room is "friends-conference-pin".
#
# How to test locally:
#   (a) Start Flask + ngrok:
#         python app.py            # listens on :5009
#         ngrok http 5009
#   (b) In the Plivo console, open your Application / phone number and set the
#       Answer URL to:            https://<NGROK_HOST>/join_conference
#   (c) Dial the Plivo number — you'll be asked for the PIN (1234). Enter it and
#       you're joined into "friends-conference-pin". Enter a wrong PIN and the
#       call is rejected. Use the management endpoints below to list/mute/kick
#       participants or end the room.
#
# Management endpoints:
#   curl http://localhost:5009/participants
#   curl -X POST   http://localhost:5009/mute/<member_id>
#   curl -X POST   http://localhost:5009/unmute/<member_id>
#   curl -X DELETE http://localhost:5009/participants/<member_id>
#   curl -X DELETE http://localhost:5009/conference

import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request, Response
import plivo
from plivo.exceptions import PlivoRestError, ResourceNotFoundError

# Load the shared .env from the repo root (one level up from conference-calling-pin/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

# Hardcoded PIN that gates entry to the conference.
VALID_PIN = "1234"

# Fixed conference name — everyone who passes the PIN shares this one room.
CONFERENCE_NAME = "friends-conference-pin"

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)


def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


def _to_dict(obj):
    """Normalize a Plivo SDK response into plain JSON-serializable data."""
    if isinstance(obj, (list, tuple)):
        return [_to_dict(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _to_dict(v) for k, v in obj.items() if not k.startswith("_")}
    if hasattr(obj, "__dict__"):
        return {
            k: _to_dict(v)
            for k, v in vars(obj).items()
            if not k.startswith("_") and k != "client"
        }
    return obj


@app.route("/join_conference", methods=["GET", "POST"])
def join_conference():
    """Answer XML that challenges the caller for a 4-digit PIN before entry."""
    action_url = "{base}/verify_pin".format(base=_base_url())
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<GetInput action="{action}" method="POST" inputType="dtmf" '
        'digitEndTimeout="5" numDigits="4">'
        '<Speak>Please enter your four digit PIN to join the conference</Speak>'
        "</GetInput>"
        "</Response>"
    ).format(action=action_url)
    return Response(xml, mimetype="application/xml")


@app.route("/verify_pin", methods=["GET", "POST"])
def verify_pin():
    """Validate the entered PIN; on success drop the caller into the room."""
    entered = request.values.get("Digits", "").strip()

    if entered == VALID_PIN:
        app.logger.info("PIN ok -> joining %s", CONFERENCE_NAME)
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            '<Conference enterSound="beep:1" exitSound="beep:1">'
            "{name}"
            "</Conference>"
            "</Response>"
        ).format(name=CONFERENCE_NAME)
        return Response(xml, mimetype="application/xml")

    app.logger.info("PIN failed (entered=%s)", entered)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        "<Speak>Incorrect PIN. Goodbye.</Speak>"
        "<Hangup/>"
        "</Response>"
    )
    return Response(xml, mimetype="application/xml")


@app.route("/participants", methods=["GET"])
def participants():
    """List active participants in the conference (404 if it isn't live)."""
    details = plivo_client.conferences.get(conference_name=CONFERENCE_NAME)
    return jsonify(_to_dict(details)), 200


@app.route("/participants/<member_id>", methods=["DELETE"])
def kick_participant(member_id):
    """Kick one participant out of the conference."""
    # SDK method is member_kick(conference_name, member_id).
    plivo_client.conferences.member_kick(CONFERENCE_NAME, member_id)
    app.logger.info("Kicked member %s from %s", member_id, CONFERENCE_NAME)
    return jsonify({"conference": CONFERENCE_NAME, "member_id": member_id, "status": "kicked"}), 200


@app.route("/mute/<member_id>", methods=["POST"])
def mute(member_id):
    plivo_client.conferences.member_mute(CONFERENCE_NAME, member_id)
    app.logger.info("Muted member %s in %s", member_id, CONFERENCE_NAME)
    return jsonify({"conference": CONFERENCE_NAME, "member_id": member_id, "status": "muted"}), 200


@app.route("/unmute/<member_id>", methods=["POST"])
def unmute(member_id):
    # Unmute is member_mute_stop in the SDK.
    plivo_client.conferences.member_mute_stop(CONFERENCE_NAME, member_id)
    app.logger.info("Unmuted member %s in %s", member_id, CONFERENCE_NAME)
    return jsonify({"conference": CONFERENCE_NAME, "member_id": member_id, "status": "unmuted"}), 200


@app.route("/conference", methods=["DELETE"])
def end_conference():
    """End the whole conference — hangs up every participant."""
    plivo_client.conferences.hangup(CONFERENCE_NAME)
    app.logger.info("Ended conference %s", CONFERENCE_NAME)
    return jsonify({"conference": CONFERENCE_NAME, "status": "ended"}), 200


@app.errorhandler(ResourceNotFoundError)
def handle_not_found(err):
    return jsonify({"error": "no active conference", "detail": str(err)}), 404


@app.errorhandler(PlivoRestError)
def handle_plivo_error(err):
    message = str(err)
    if "404" in message or "not found" in message.lower():
        return jsonify({"error": "no active conference", "detail": message}), 404
    return jsonify({"error": "plivo api error", "detail": message}), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5009, debug=True)
