# Plivo Number Masking — DIY / XML approach
#
# Two people talk to each other through your Plivo number without ever seeing
# each other's real phone number. Plivo calls this "masking".
#
# How to test locally:
#   (a) Start Flask:                python app.py           # listens on :5005
#   (b) Expose it with ngrok:       ngrok http 5005
#   (c) In the Plivo console, open your phone number and set its
#       Answer URL to:             https://<ngrok-host>/handle_masked_incoming
#       with the Answer Method set to GET.
#   (d) Call the Plivo number from the customer phone (+918185075097) — it should
#       ring the agent. Then call it from the agent phone (+917416588362) — it
#       should ring the customer. Verify both legs connect and neither side sees
#       the other's real number (they see PLIVO_FROM_NUMBER as the caller ID).

import os

from dotenv import load_dotenv
from flask import Flask, request, Response

# Load the shared .env from the repo root (one level up from number-masking/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]

# Hardcoded customer <-> agent mapping. Key is the customer, value is the agent.
# In production this would live in a database keyed by an active "session".
CUSTOMER_AGENT_MAP = {
    "+918185075097": "+917416588362",   # customer -> agent
}

def _normalize(num):
    """Strip a leading + so comparisons work regardless of the + prefix."""
    if num is None:
        return None
    return num.lstrip("+")


# Normalized maps: keys and values have any leading + stripped, so lookups are
# consistent no matter how Plivo formats the incoming From/To numbers.
CUSTOMER_AGENT_MAP = {
    _normalize(customer): _normalize(agent)
    for customer, agent in CUSTOMER_AGENT_MAP.items()
}

# Reverse map so an agent's number resolves back to their customer.
AGENT_CUSTOMER_MAP = {agent: customer for customer, agent in CUSTOMER_AGENT_MAP.items()}

app = Flask(__name__)


def _dial_xml(destination):
    """Bridge the caller to `destination`, masking both real numbers behind
    PLIVO_FROM_NUMBER as the caller ID."""
    # Map values are normalized (no leading +); restore E.164 form for dialing.
    dial_to = "+" + _normalize(destination)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Dial callerId="{caller_id}">'
        "<Number>{destination}</Number>"
        "</Dial>"
        "</Response>"
    ).format(caller_id=PLIVO_FROM_NUMBER, destination=dial_to)


def _not_recognized_xml():
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Speak>Number not recognized</Speak>'
        "<Hangup/>"
        "</Response>"
    )


@app.route("/handle_masked_incoming", methods=["GET", "POST"])
def handle_masked_incoming():
    # Plivo posts (or gets) the caller and the dialed Plivo number.
    from_number = _normalize(request.values.get("From"))
    to_number = request.values.get("To")

    app.logger.info("Incoming masked call From=%s To=%s", from_number, to_number)

    if from_number in CUSTOMER_AGENT_MAP:
        # A customer called in -> connect them to their agent.
        agent_number = CUSTOMER_AGENT_MAP[from_number]
        return Response(_dial_xml(agent_number), mimetype="application/xml")

    if from_number in AGENT_CUSTOMER_MAP:
        # An agent called in -> reverse lookup, connect to the customer.
        customer_number = AGENT_CUSTOMER_MAP[from_number]
        return Response(_dial_xml(customer_number), mimetype="application/xml")

    # Unknown caller -> refuse.
    return Response(_not_recognized_xml(), mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5005, debug=True)
