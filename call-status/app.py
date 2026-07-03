# Plivo Call Status
#
# Read-only utilities for inspecting the state of your Plivo voice calls:
# what's ringing/connected right now, and the historical record of past calls.
#
# Try it:
#   curl http://localhost:5004/live_calls
#   curl http://localhost:5004/call/<some-uuid>
#   curl http://localhost:5004/calls?limit=5
#
# "Live calls" are calls happening this instant (from Plivo's real-time view).
# "Calls" (a.k.a. CDR — Call Detail Records) are the finished, billed calls.
# See README.md for the full explanation of the difference.

import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request
import plivo
from plivo.exceptions import PlivoRestError, ResourceNotFoundError

# Load the shared .env from the repo root (one level up from call-status/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)


def _to_dict(obj):
    """Normalize a Plivo SDK response into plain JSON-serializable data.

    SDK responses are objects that expose their fields via .__dict__; some
    also carry SDK internals (like a client reference) we don't want to leak.
    """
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


@app.route("/live_calls", methods=["GET"])
def live_calls():
    """List all currently in-progress calls (Plivo's real-time view)."""
    result = plivo_client.live_calls.list()
    # live_calls.list() returns a list of call UUIDs for calls in progress.
    return jsonify({"live_calls": _to_dict(result)}), 200


@app.route("/call/<call_uuid>", methods=["GET"])
def get_call(call_uuid):
    """Full historical detail (CDR) for a single call by its UUID."""
    call = plivo_client.calls.get(call_uuid)
    return jsonify(_to_dict(call)), 200


@app.route("/calls", methods=["GET"])
def list_calls():
    """Paginated list of recent completed calls (CDR).

    Optional query params: ?limit=10&offset=0
    """
    try:
        limit = int(request.args.get("limit", 10))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        return jsonify({"error": "limit and offset must be integers"}), 400

    result = plivo_client.calls.list(limit=limit, offset=offset)
    return (
        jsonify(
            {
                "limit": limit,
                "offset": offset,
                "calls": _to_dict(result),
            }
        ),
        200,
    )


@app.errorhandler(ResourceNotFoundError)
def handle_not_found(err):
    return jsonify({"error": "call not found", "detail": str(err)}), 404


@app.errorhandler(PlivoRestError)
def handle_plivo_error(err):
    # A 404 from the API also surfaces here on some SDK versions — treat it as not-found.
    message = str(err)
    if "404" in message or "not found" in message.lower():
        return jsonify({"error": "call not found", "detail": message}), 404
    return jsonify({"error": "plivo api error", "detail": message}), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5004, debug=True)
