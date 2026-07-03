# Plivo Voice Alert
#
# Try it:
#   curl -X POST http://localhost:5002/send_alert \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+918185075097","message":"Warning your server is down"}'
#
# The alert message is stored server-side keyed by an alert_id we generate.
# Plivo only receives the alert_id in the Answer URL; the message is looked up
# on our side when the call is answered.

import os
import uuid

from dotenv import load_dotenv
from flask import Flask, request, Response
import plivo

# Load the shared .env from the repo root (one level up from voice-alert/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)

# In-memory store: { alert_id: "Your server is down" }.
# Fine for a demo; use Redis (with a short TTL) in production.
alert_store = {}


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


@app.route("/send_alert", methods=["POST"])
def send_alert():
    data = request.get_json(silent=True) or {}
    to_number = data.get("to_number")
    message = data.get("message")
    if not to_number or not message:
        return {"error": "to_number and message are required"}, 400

    alert_id = str(uuid.uuid4())
    alert_store[alert_id] = message

    # Only the alert_id is sent to Plivo; the message stays server-side.
    answer_url = "{base}/alert_answer?alert_id={aid}".format(
        base=_base_url(), aid=alert_id
    )

    resp = plivo_client.calls.create(
        from_=PLIVO_FROM_NUMBER,
        to_=to_number,
        answer_url=answer_url,
        answer_method="POST",
    )

    app.logger.info(
        "Dispatched alert to %s (alert_id=%s, request_uuid=%s)",
        to_number,
        alert_id,
        resp.get("request_uuid") if isinstance(resp, dict) else resp,
    )
    return {"status": "call_initiated", "alert_id": alert_id}, 200


@app.route("/alert_answer", methods=["GET", "POST"])
def alert_answer():
    alert_id = request.values.get("alert_id")
    message = alert_store.get(alert_id)

    if not message:
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            '<Speak voice="Polly.Amy">Alert not found</Speak>'
            "<Hangup/>"
            "</Response>"
        )
        return Response(xml, mimetype="application/xml")

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Speak voice="Polly.Amy">{message}</Speak>'
        "<Hangup/>"
        "</Response>"
    ).format(message=_xml_escape(message))

    return Response(xml, mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5002, debug=True)
