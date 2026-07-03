# Plivo Voice Notification (templated batch calls)
#
# Try it:
#   curl -X POST http://localhost:5003/send_notification \
#     -H "Content-Type: application/json" \
#     -d '{
#       "to_numbers": ["+918185075097", "+919000000000"],
#       "template": "Hi {name}, your order {order_id} is out for delivery. Expected by {eta}.",
#       "variables_list": [
#         {"name": "Ashvith", "order_id": "12345", "eta": "6 PM"},
#         {"name": "Rahul", "order_id": "67890", "eta": "8 PM"}
#       ]
#     }'
#
# Each number gets its own rendered message. Messages are stored server-side
# keyed by a notification_id; Plivo only receives the notification_id in the
# Answer URL and the message is looked up when the call is answered.

import os
import uuid

from dotenv import load_dotenv
from flask import Flask, request, Response
import plivo

# Load the shared .env from the repo root (one level up from voice-notification/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)

# In-memory store: { notification_id: "Hi Ashvith, your order ..." }.
# Fine for a demo; use Redis (with a short TTL) in production.
notification_store = {}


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


def _render(template, variables):
    """Fill the template with variables via str.format(**variables).

    Raises ValueError with a clear message on a missing/unknown placeholder or
    a malformed template.
    """
    if not isinstance(variables, dict):
        raise ValueError("variables entry must be a JSON object")
    try:
        return template.format(**variables)
    except KeyError as exc:
        missing = str(exc).strip("'")
        raise ValueError(
            "missing template variable: '{}' (provided: {})".format(
                missing, ", ".join(sorted(variables)) or "none"
            )
        )
    except (IndexError, ValueError) as exc:
        # e.g. positional {} placeholders, or unbalanced braces.
        raise ValueError("invalid template: {}".format(exc))


@app.route("/send_notification", methods=["POST"])
def send_notification():
    data = request.get_json(silent=True) or {}
    to_numbers = data.get("to_numbers")
    template = data.get("template")
    variables_list = data.get("variables_list")

    # ---- input validation --------------------------------------------------
    if not isinstance(to_numbers, list) or not to_numbers:
        return {"error": "to_numbers must be a non-empty list"}, 400
    if not isinstance(template, str) or not template:
        return {"error": "template must be a non-empty string"}, 400
    if not isinstance(variables_list, list):
        return {"error": "variables_list must be a list"}, 400
    if len(to_numbers) != len(variables_list):
        return {
            "error": "length mismatch: to_numbers has {} item(s) but "
            "variables_list has {}".format(len(to_numbers), len(variables_list))
        }, 400

    # ---- render all messages up front (fail fast, before any call) ---------
    rendered = []
    for i, (number, variables) in enumerate(zip(to_numbers, variables_list)):
        try:
            message = _render(template, variables)
        except ValueError as exc:
            return {
                "error": "row {}: {}".format(i, exc),
                "to_number": number,
            }, 400
        rendered.append((number, message))

    # ---- place calls --------------------------------------------------------
    notifications = []
    for number, message in rendered:
        notification_id = str(uuid.uuid4())
        notification_store[notification_id] = message

        answer_url = "{base}/notification_answer?notification_id={nid}".format(
            base=_base_url(), nid=notification_id
        )

        try:
            resp = plivo_client.calls.create(
                from_=PLIVO_FROM_NUMBER,
                to_=number,
                answer_url=answer_url,
                answer_method="POST",
            )
            request_uuid = (
                resp.get("request_uuid") if isinstance(resp, dict) else str(resp)
            )
            notifications.append(
                {
                    "to_number": number,
                    "notification_id": notification_id,
                    "status": "call_initiated",
                    "request_uuid": request_uuid,
                }
            )
            app.logger.info(
                "Dispatched notification to %s (notification_id=%s)",
                number,
                notification_id,
            )
        except Exception as exc:  # noqa: BLE001 - report per-number failures
            # Roll back the stored message for this failed call.
            notification_store.pop(notification_id, None)
            notifications.append(
                {
                    "to_number": number,
                    "notification_id": notification_id,
                    "status": "failed",
                    "error": str(exc),
                }
            )
            app.logger.warning("Call to %s failed: %s", number, exc)

    notification_ids = [
        n["notification_id"] for n in notifications if n["status"] == "call_initiated"
    ]
    return {"notification_ids": notification_ids, "notifications": notifications}, 200


@app.route("/notification_answer", methods=["GET", "POST"])
def notification_answer():
    notification_id = request.values.get("notification_id")
    message = notification_store.get(notification_id)

    if not message:
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            '<Speak voice="Polly.Amy">Notification not found</Speak>'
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
    app.run(host="0.0.0.0", port=5003, debug=True)
