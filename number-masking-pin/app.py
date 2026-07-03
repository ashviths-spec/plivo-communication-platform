# Plivo Number Masking + PIN authentication
#
# Same idea as plain number masking (two people talk through a Plivo number
# without seeing each other's real number), but before we bridge the call the
# caller must enter a 4-digit PIN. Only a caller who knows the PIN gets connected.
#
# How to test locally:
#   (a) Start Flask:            python app.py            # listens on :5006
#   (b) Expose it with ngrok:   ngrok http 5006
#   (c) In the Plivo console, open your phone number and set its
#       Answer URL to:         https://<ngrok-host>/handle_incoming
#       with the Answer Method set to GET.
#   (d) Call the Plivo number from the customer phone (+918185075097) — you'll be
#       asked for the PIN (1234). Enter it and you should be bridged to the agent.
#       Repeat from the agent phone (+917416588362) with the same PIN to reach the
#       customer. Enter a wrong PIN and confirm the call is rejected.

import os

from dotenv import load_dotenv
from flask import Flask, request, Response

# Load the shared .env from the repo root (one level up from number-masking-pin/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

# Hardcoded customer -> {agent, pin} mapping. In production this would be a DB
# row scoped to an active masking session.
CUSTOMER_AGENT_MAP = {
    "918185075097": {"agent": "917416588362", "pin": "1234"},
}

app = Flask(__name__)


def _normalize(num):
    """Strip a leading + so comparisons work regardless of the + prefix."""
    if num is None:
        return None
    return num.lstrip("+")


def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


# Build a flat lookup keyed by every recognized number (both customers and
# agents) -> {"other": <other party>, "pin": <expected pin>}. Both directions
# share the customer's PIN, so either party authenticates with the same code.
NUMBER_LOOKUP = {}
for _customer, _info in CUSTOMER_AGENT_MAP.items():
    _customer = _normalize(_customer)
    _agent = _normalize(_info["agent"])
    _pin = _info["pin"]
    NUMBER_LOOKUP[_customer] = {"other": _agent, "pin": _pin}     # customer -> agent
    NUMBER_LOOKUP[_agent] = {"other": _customer, "pin": _pin}     # agent -> customer


def _prompt_pin_xml(from_number):
    """Ask the caller for their 4-digit PIN, posting the result to /verify_pin."""
    action_url = "{base}/verify_pin?from={from_number}".format(
        base=_base_url(), from_number=from_number
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<GetInput action="{action}" method="POST" inputType="dtmf" '
        'digitEndTimeout="5" numDigits="4">'
        '<Speak>Please enter your four digit PIN</Speak>'
        "</GetInput>"
        "</Response>"
    ).format(action=action_url)


def _dial_xml(destination):
    """Bridge the caller to `destination`, masking both real numbers behind
    PLIVO_FROM_NUMBER as the caller ID. Restores E.164 + prefix for dialing."""
    dial_to = "+" + _normalize(destination)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Dial callerId="{caller_id}" timeout="30" hangupOnStar="true" redirect="false">'
        "<Number>{destination}</Number>"
        "</Dial>"
        "</Response>"
    ).format(caller_id=PLIVO_FROM_NUMBER, destination=dial_to)


def _hangup_xml(message):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        "<Speak>{message}</Speak>"
        "<Hangup/>"
        "</Response>"
    ).format(message=message)


@app.route("/handle_incoming", methods=["GET", "POST"])
def handle_incoming():
    from_number = _normalize(request.values.get("From"))

    app.logger.info("Incoming call From=%s", from_number)

    if from_number in NUMBER_LOOKUP:
        # Recognized number (customer or agent) -> challenge for the PIN.
        return Response(_prompt_pin_xml(from_number), mimetype="application/xml")

    # Unknown caller -> refuse.
    return Response(_hangup_xml("Number not recognized"), mimetype="application/xml")


@app.route("/verify_pin", methods=["GET", "POST"])
def verify_pin():
    from_number = _normalize(request.args.get("from"))
    entered = request.values.get("Digits", "").strip()

    entry = NUMBER_LOOKUP.get(from_number)

    if entry and entered == entry["pin"]:
        app.logger.info("PIN ok for %s -> bridging to %s", from_number, entry["other"])
        return Response(_dial_xml(entry["other"]), mimetype="application/xml")

    app.logger.info("PIN failed for %s (entered=%s)", from_number, entered)
    return Response(_hangup_xml("Incorrect PIN. Goodbye."), mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5006, debug=True)
