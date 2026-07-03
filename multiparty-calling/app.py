# Plivo Multiparty Calls (MPC)
#
# Programmatically build a live multi-leg phone call: dial out to an Agent, a
# Customer, and (optionally) a Supervisor, and bridge them into one MPC keyed by
# a friendly name. Roles (Agent/Customer/Supervisor) drive who can hear/coach whom.
#
# Try it:
#   # Start an MPC and dial in the initial participants:
#   curl -X POST http://localhost:5007/start_mpc \
#     -H "Content-Type: application/json" \
#     -d '{"name":"test_mpc","participants":[{"number":"+917416588362","role":"Agent"},{"number":"+918185075097","role":"Customer"}]}'
#
#   # Add one more participant (e.g. a supervisor) to an existing MPC:
#   curl -X POST http://localhost:5007/add_participant \
#     -H "Content-Type: application/json" \
#     -d '{"name":"test_mpc","number":"+919999999999","role":"Supervisor"}'
#
#   # Get details of one MPC by friendly name:
#   curl http://localhost:5007/mpc/test_mpc
#
#   # List all MPCs:
#   curl http://localhost:5007/mpcs
#
#   # Terminate an MPC:
#   curl -X DELETE http://localhost:5007/mpc/test_mpc

import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request
import plivo
from plivo.exceptions import PlivoRestError, ResourceNotFoundError

# Load the shared .env from the repo root (one level up from multiparty-calling/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)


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


def _add(name, number, role):
    """Dial one participant into the MPC `name` with the given role."""
    return plivo_client.multi_party_calls.add_participant(
        friendly_name=name,
        role=role,
        from_=PLIVO_FROM_NUMBER,
        to_=number,
        enter_sound="beep:1",
        start_mpc_on_enter=True,
    )


def _call_uuid(resp):
    """Pull the created call UUID out of an add_participant response."""
    data = _to_dict(resp)
    if isinstance(data, dict):
        return data.get("call_uuid") or data.get("callUuid") or data
    return data


@app.route("/start_mpc", methods=["POST"])
def start_mpc():
    body = request.get_json(silent=True) or {}
    name = body.get("name")
    participants = body.get("participants")

    if not name or not participants:
        return jsonify({"error": "name and participants are required"}), 400

    created = []
    for p in participants:
        number = p.get("number")
        role = p.get("role")
        if not number or not role:
            return jsonify({"error": "each participant needs number and role"}), 400
        resp = _add(name, number, role)
        created.append({"number": number, "role": role, "call_uuid": _call_uuid(resp)})

    app.logger.info("Started MPC %s with %d participants", name, len(created))
    return jsonify({"name": name, "participants": created}), 201


@app.route("/add_participant", methods=["POST"])
def add_participant():
    body = request.get_json(silent=True) or {}
    name = body.get("name")
    number = body.get("number")
    role = body.get("role")

    if not name or not number or not role:
        return jsonify({"error": "name, number and role are required"}), 400

    resp = _add(name, number, role)
    app.logger.info("Added %s (%s) to MPC %s", number, role, name)
    return (
        jsonify({"name": name, "number": number, "role": role, "call_uuid": _call_uuid(resp)}),
        201,
    )


@app.route("/mpc/<name>", methods=["GET"])
def get_mpc(name):
    mpc = plivo_client.multi_party_calls.get(friendly_name=name)
    return jsonify(_to_dict(mpc)), 200


@app.route("/mpcs", methods=["GET"])
def list_mpcs():
    result = plivo_client.multi_party_calls.list()
    return jsonify({"mpcs": _to_dict(result)}), 200


@app.route("/mpc/<name>", methods=["DELETE"])
def terminate_mpc(name):
    plivo_client.multi_party_calls.stop(friendly_name=name)
    app.logger.info("Terminated MPC %s", name)
    return jsonify({"name": name, "status": "terminated"}), 200


@app.errorhandler(ResourceNotFoundError)
def handle_not_found(err):
    return jsonify({"error": "mpc not found", "detail": str(err)}), 404


@app.errorhandler(PlivoRestError)
def handle_plivo_error(err):
    message = str(err)
    if "404" in message or "not found" in message.lower():
        return jsonify({"error": "mpc not found", "detail": message}), 404
    return jsonify({"error": "plivo api error", "detail": message}), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5007, debug=True)
