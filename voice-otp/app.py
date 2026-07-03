# Plivo Voice OTP
#
# Try it:
#   curl -X POST http://localhost:5001/dispatch_otp \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+918185075097"}'
#
# The OTP is generated and stored server-side keyed by a call UUID we generate.
# It is NEVER placed in the Answer URL — Plivo only receives the call_uuid and
# the OTP is looked up on our side, so the secret never travels in a URL.

import os
import random
import uuid

from dotenv import load_dotenv
from flask import Flask, request, Response
import plivo

# Load the shared .env from the repo root (one level up from voice-otp/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)

# In-memory store: { call_uuid: "123456" }.
# Fine for a demo; use Redis (with a short TTL) in production.
otp_store = {}


def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


@app.route("/dispatch_otp", methods=["POST"])
def dispatch_otp():
    data = request.get_json(silent=True) or {}
    to_number = data.get("to_number")
    if not to_number:
        return {"error": "to_number is required"}, 400

    # Our own call UUID — the key for the OTP and the token in the Answer URL.
    call_uuid = str(uuid.uuid4())
    otp = "".join(random.choices("0123456789", k=6))
    otp_store[call_uuid] = otp

    # Only the call_uuid is sent to Plivo; the OTP stays server-side.
    answer_url = "{base}/otp-answer?call_uuid={uuid}".format(
        base=_base_url(), uuid=call_uuid
    )

    resp = plivo_client.calls.create(
        from_=PLIVO_FROM_NUMBER,
        to_=to_number,
        answer_url=answer_url,
        answer_method="POST",
    )

    app.logger.info(
        "Dispatched OTP to %s (call_uuid=%s, request_uuid=%s)",
        to_number,
        call_uuid,
        resp.get("request_uuid") if isinstance(resp, dict) else resp,
    )
    return {"status": "call_initiated", "call_uuid": call_uuid}, 200


@app.route("/otp-answer", methods=["GET", "POST"])
def otp_answer():
    call_uuid = request.values.get("call_uuid")
    otp = otp_store.get(call_uuid)

    if not otp:
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            '<Speak voice="Polly.Amy">Sorry, we could not find your one-time password. Goodbye.</Speak>'
            "<Hangup/>"
            "</Response>"
        )
        return Response(xml, mimetype="application/xml")

    action_url = "{base}/verify_otp?call_uuid={uuid}".format(
        base=_base_url(), uuid=call_uuid
    )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Speak voice="Polly.Amy">Your one-time password is '
        '<say-as interpret-as="spell-out">{otp}</say-as>. '
        'I repeat, <say-as interpret-as="spell-out">{otp}</say-as></Speak>'
        '<GetInput action="{action}" method="POST" inputType="dtmf" '
        'digitEndTimeout="5" numDigits="6">'
        '<Speak voice="Polly.Amy">Using your phone keypad, please enter the six digit code.</Speak>'
        "</GetInput>"
        "</Response>"
    ).format(otp=otp, action=action_url)

    return Response(xml, mimetype="application/xml")


@app.route("/verify_otp", methods=["POST"])
def verify_otp():
    call_uuid = request.values.get("call_uuid")
    # Plivo posts the captured DTMF in the "Digits" field for <GetInput dtmf>.
    entered = request.values.get("Digits", "").strip()

    expected = otp_store.get(call_uuid)
    success = bool(expected) and entered == expected

    app.logger.info(
        "Verify call_uuid=%s entered=%s expected=%s success=%s",
        call_uuid,
        entered,
        expected,
        success,
    )

    # Clean up so an OTP can't be reused.
    otp_store.pop(call_uuid, None)

    message = (
        "Verification successful. Goodbye."
        if success
        else "Verification failed. Goodbye."
    )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Speak voice="Polly.Amy">{message}</Speak>'
        "<Hangup/>"
        "</Response>"
    ).format(message=message)

    return Response(xml, mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)
