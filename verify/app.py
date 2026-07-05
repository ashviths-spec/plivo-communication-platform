# Plivo Verify (OTP)
#
# One-time-password flows on top of Plivo's Verify API. Verify is the managed OTP
# product: Plivo generates the code, delivers it over SMS / Voice / WhatsApp,
# handles expiry + retry limits, and validates it for you — no code storage or
# rate-limit logic on your side.
#
# How to test locally:
#   python app.py            # listens on :5013
#
# Send an OTP (SMS):
#   curl -X POST http://localhost:5013/send_otp \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+918185075097","channel":"sms"}'
#
# Send an OTP (Voice call):
#   curl -X POST http://localhost:5013/send_otp \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+918185075097","channel":"voice"}'
#
# Send an OTP (WhatsApp):
#   curl -X POST http://localhost:5013/send_otp \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+918185075097","channel":"whatsapp"}'
#
# Validate the OTP the user received:
#   curl -X POST http://localhost:5013/verify_otp \
#     -H "Content-Type: application/json" \
#     -d '{"session_uuid":"<session_uuid>","otp":"123456"}'
#
# List recent Verify sessions:
#   curl http://localhost:5013/sessions
#
# Get one session's details:
#   curl http://localhost:5013/session/<session_uuid>

import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request
import plivo
from plivo.exceptions import PlivoRestError

# Load the shared .env from the repo root (one level up from verify/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_VERIFY_APP_UUID = os.environ["PLIVO_VERIFY_APP_UUID"]

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)

VALID_CHANNELS = {"sms", "voice", "whatsapp"}


def _resolve_verify_resource(client):
    """Find the Verify Sessions resource on the installed SDK.

    The attribute name has moved between SDK versions, so probe the known
    candidates (dotted paths supported) and return the first that exists. In the
    currently installed SDK this resolves to `client.verify_session`.
    """
    for path in ("verify_sessions", "verify_session", "verify.sessions", "verify.session"):
        obj = client
        for part in path.split("."):
            obj = getattr(obj, part, None)
            if obj is None:
                break
        if obj is not None and hasattr(obj, "create") and hasattr(obj, "validate"):
            app.logger.info("Using Plivo Verify resource: client.%s", path)
            return obj
    raise AttributeError(
        "No Plivo Verify Sessions resource found on this SDK version "
        "(tried verify_sessions, verify_session, verify.sessions, verify.session)"
    )


# Resolve once at import time so every endpoint uses the correct attribute path.
verify_sessions = _resolve_verify_resource(plivo_client)


def _serialize(obj):
    """Turn a Plivo SDK ResponseObject into a plain, JSON-serializable dict.

    Plivo response objects aren't JSON-serializable by Flask directly, so pull
    out their public attributes (skipping the client handle and privates).
    """
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "__dict__"):
        return {
            k: v
            for k, v in vars(obj).items()
            if not k.startswith("_") and k != "client"
        }
    return str(obj)


@app.route("/send_otp", methods=["POST"])
def send_otp():
    """Start a Verify session; Plivo generates and delivers the OTP."""
    data = request.get_json(silent=True) or {}
    to_number = (data.get("to_number") or "").strip()
    channel = (data.get("channel") or "sms").strip().lower()

    if not to_number:
        return jsonify({"error": "to_number is required"}), 400
    if channel not in VALID_CHANNELS:
        return jsonify(
            {"error": "channel must be one of %s" % sorted(VALID_CHANNELS)}
        ), 400

    try:
        resp = verify_sessions.create(
            app_uuid=PLIVO_VERIFY_APP_UUID, recipient=to_number, channel=channel
        )
    except PlivoRestError as e:
        app.logger.warning("send_otp failed for %s: %s", to_number, e)
        return jsonify({"error": str(e)}), 400

    body = _serialize(resp)
    app.logger.info("Verify session created for %s (%s): %s", to_number, channel, body)
    return jsonify(
        {
            "status": "otp_sent",
            "channel": channel,
            "session_uuid": body.get("session_uuid") if isinstance(body, dict) else None,
            "response": body,
        }
    ), 200


@app.route("/verify_otp", methods=["POST"])
def verify_otp():
    """Validate the OTP the user entered against the Verify session."""
    data = request.get_json(silent=True) or {}
    session_uuid = (data.get("session_uuid") or "").strip()
    otp = (data.get("otp") or "").strip()

    if not session_uuid or not otp:
        return jsonify({"error": "session_uuid and otp are required"}), 400

    try:
        resp = verify_sessions.validate(session_uuid=session_uuid, otp=otp)
    except PlivoRestError as e:
        # A wrong/expired OTP surfaces here as a REST error, not an exception in
        # the app — return failure rather than a 500.
        app.logger.info("verify_otp rejected for %s: %s", session_uuid, e)
        return jsonify({"success": False, "error": str(e)}), 200

    body = _serialize(resp)
    app.logger.info("verify_otp ok for %s: %s", session_uuid, body)
    return jsonify({"success": True, "response": body}), 200


@app.route("/sessions", methods=["GET"])
def list_sessions():
    """List the most recent Verify sessions."""
    resp = verify_sessions.list()
    objects = getattr(resp, "objects", None)
    if objects is None and isinstance(resp, dict):
        objects = resp.get("objects", [])
    sessions = [_serialize(s) for s in (objects or [])]
    return jsonify({"sessions": sessions, "count": len(sessions)}), 200


@app.route("/session/<uuid>", methods=["GET"])
def get_session(uuid):
    """Get details for one Verify session by its session_uuid."""
    try:
        resp = verify_sessions.get(session_uuid=uuid)
    except PlivoRestError as e:
        return jsonify({"error": str(e), "session_uuid": uuid}), 404
    return jsonify(_serialize(resp)), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5013, debug=True)
