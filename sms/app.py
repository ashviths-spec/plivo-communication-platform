# Plivo SMS (India / USA / International)
#
# Send single and bulk SMS via Plivo, list/inspect recent messages, and receive
# delivery-status webhooks. Works across regions — the only difference is the
# sender (src) you're allowed to use and the local compliance rules (see README:
# India DLT, US 10DLC, international sender IDs).
#
# How to test locally:
#   python app.py            # listens on :5012
#   ngrok http 5012          # public host for the /message_status webhook
#
# Send one SMS (India):
#   curl -X POST http://localhost:5012/send_sms \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+918185075097","message":"Hello from Plivo"}'
#
# Send one SMS (USA):
#   curl -X POST http://localhost:5012/send_sms \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+14155552671","message":"Hello from Plivo"}'
#
# Send one SMS (International — UK):
#   curl -X POST http://localhost:5012/send_sms \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+447700900123","message":"Hello from Plivo"}'
#
# Bulk send (one API call, mixed regions):
#   curl -X POST http://localhost:5012/send_sms_bulk \
#     -H "Content-Type: application/json" \
#     -d '{"to_numbers":["+918185075097","+14155552671","+447700900123"],"message":"Hi all"}'
#
# List recent messages:
#   curl http://localhost:5012/messages
#
# Get a single message:
#   curl http://localhost:5012/message/<message_uuid>
#
# Delivery-status webhook (Plivo POSTs here; set as the message's url/callback):
#   https://<NGROK_HOST>/message_status

import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request
import plivo

# Load the shared .env from the repo root (one level up from sms/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

# India org (kept available for regions where the India org is the right sender).
PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

# US org — used to send to India without DLT registration. Sending goes through
# this client with a US sender number.
PLIVO_US_AUTH_ID = os.environ["PLIVO_US_AUTH_ID"]
PLIVO_US_AUTH_TOKEN = os.environ["PLIVO_US_AUTH_TOKEN"]
PLIVO_US_FROM_NUMBER = os.environ["PLIVO_US_FROM_NUMBER"]

app = Flask(__name__)
# India client kept available; US client is what the send endpoints now use.
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)
us_client = plivo.RestClient(PLIVO_US_AUTH_ID, PLIVO_US_AUTH_TOKEN)


def _serialize(obj):
    """Turn a Plivo SDK ResponseObject into a plain, JSON-serializable dict.

    Plivo's response objects aren't JSON-serializable by Flask directly, so pull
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


@app.route("/send_sms", methods=["POST"])
def send_sms():
    """Send a single SMS to any region."""
    data = request.get_json(silent=True) or {}
    to_number = (data.get("to_number") or "").strip()
    message = data.get("message")

    if not to_number or not message:
        return jsonify({"error": "to_number and message are required"}), 400

    resp = us_client.messages.create(
        src=PLIVO_US_FROM_NUMBER,
        dst=to_number,
        text=message,
        url=_base_url() + "/message_status",
    )
    app.logger.info("Sent SMS to %s: %s", to_number, _serialize(resp))
    return jsonify(_serialize(resp)), 200


@app.route("/send_sms_bulk", methods=["POST"])
def send_sms_bulk():
    """Send the same message to many numbers in one Plivo API call.

    Plivo's dst accepts multiple destinations joined by '<', so we send to all
    numbers (mixed regions welcome) in a single request.
    """
    data = request.get_json(silent=True) or {}
    to_numbers = data.get("to_numbers")
    message = data.get("message")

    if not to_numbers or not isinstance(to_numbers, list) or not message:
        return jsonify({"error": "to_numbers (list) and message are required"}), 400

    dst = "<".join(n.strip() for n in to_numbers if n and n.strip())
    if not dst:
        return jsonify({"error": "to_numbers contained no valid numbers"}), 400

    resp = us_client.messages.create(
        src=PLIVO_US_FROM_NUMBER,
        dst=dst,
        text=message,
        url=_base_url() + "/message_status",
    )
    app.logger.info("Bulk SMS to %s: %s", to_numbers, _serialize(resp))
    return jsonify(_serialize(resp)), 200


@app.route("/messages", methods=["GET"])
def list_messages():
    """List the 20 most recent messages on the account."""
    # Query the US client — that's the org messages are sent from, so sent
    # messages show up here.
    resp = us_client.messages.list(limit=20)
    objects = getattr(resp, "objects", None)
    if objects is None and isinstance(resp, dict):
        objects = resp.get("objects", [])
    messages = [_serialize(m) for m in (objects or [])]
    return jsonify({"messages": messages, "count": len(messages)}), 200


@app.route("/message/<uuid>", methods=["GET"])
def get_message(uuid):
    """Get details for one message by its message_uuid."""
    # Sent from the US org, so look it up there.
    resp = us_client.messages.get(uuid)
    return jsonify(_serialize(resp)), 200


@app.route("/message_status", methods=["POST"])
def message_status():
    """Webhook Plivo hits with delivery-status updates (queued/sent/delivered/failed)."""
    fields = request.values.to_dict()
    app.logger.info("Delivery status callback: %s", fields)
    return "OK", 200


def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5012, debug=True)
