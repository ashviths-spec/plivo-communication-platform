# Plivo Platform Dashboard
#
# One Flask server (port 5000) that combines every working feature in this repo
# behind a single ngrok tunnel. Each feature is a Flask Blueprint mounted under a
# URL prefix, re-implementing that feature's core endpoints (the standalone
# feature folders are left untouched and still run on their own ports).
#
# Prefix map:
#   /otp/*            voice-otp            /alert/*          voice-alert
#   /verify/*         verify               /notification/*   voice-notification
#   /masking/*        number-masking       /click2call/*     click2call
#   /masking-pin/*    number-masking-pin   /sms/*            sms
#   /conference/*     conference-calling   /recording/*      call-recording
#   /conference-pin/* conference-calling-pin  /status/*      call-status
#   /mpc/*            multiparty-calling   /softphone/*      softphone
#
# Run:
#   python app.py            # listens on :5000
#   ngrok http 5000          # one tunnel; set NGROK_HOST in the repo-root .env
#
# Open http://localhost:5000/ for the dashboard UI.

import os
import random
import secrets
import uuid
from urllib.parse import quote

from dotenv import load_dotenv
from flask import Blueprint, Flask, jsonify, request, Response
import plivo
from plivo.exceptions import PlivoRestError, ResourceNotFoundError

# Load the shared .env from the repo root (one level up from dashboard/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

# --- India org (default sender for voice) --------------------------------------
PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")

# --- US org (used by SMS to reach India without DLT) ---------------------------
PLIVO_US_AUTH_ID = os.environ["PLIVO_US_AUTH_ID"]
PLIVO_US_AUTH_TOKEN = os.environ["PLIVO_US_AUTH_TOKEN"]
PLIVO_US_FROM_NUMBER = os.environ["PLIVO_US_FROM_NUMBER"]

# --- Verify --------------------------------------------------------------------
PLIVO_VERIFY_APP_UUID = os.environ["PLIVO_VERIFY_APP_UUID"]

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)
us_client = plivo.RestClient(PLIVO_US_AUTH_ID, PLIVO_US_AUTH_TOKEN)


# =============================================================================
# Shared helpers
# =============================================================================
def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


def abs_url(path):
    """Absolute public URL for an Answer/callback path (path includes the prefix)."""
    return _base_url() + path


def _xml_escape(text):
    """Escape characters that would break a Plivo XML response."""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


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


def _resolve_verify_resource(client):
    """Find the Verify Sessions resource across SDK versions."""
    for path in ("verify_sessions", "verify_session", "verify.sessions", "verify.session"):
        node = client
        for part in path.split("."):
            node = getattr(node, part, None)
            if node is None:
                break
        if node is not None and hasattr(node, "create") and hasattr(node, "validate"):
            return node
    raise AttributeError("No Plivo Verify Sessions resource found on this SDK version")


verify_sessions = _resolve_verify_resource(plivo_client)


# =============================================================================
# In-memory stores (fine for a demo; use a database in production)
# =============================================================================
otp_store = {}            # call_uuid -> "123456"
alert_store = {}          # alert_id  -> message
notification_store = {}   # notification_id -> rendered message
recordings = {}           # call_uuid -> {recording + transcript fields}


# =============================================================================
# voice-otp  -> /otp/*
# =============================================================================
otp_bp = Blueprint("otp", __name__)


@otp_bp.route("/dispatch_otp", methods=["POST"])
def otp_dispatch():
    data = request.get_json(silent=True) or {}
    to_number = data.get("to_number")
    if not to_number:
        return jsonify({"error": "to_number is required"}), 400

    call_uuid = str(uuid.uuid4())
    otp_store[call_uuid] = "".join(random.choices("0123456789", k=6))
    answer_url = abs_url("/otp/otp-answer?call_uuid=" + call_uuid)
    resp = plivo_client.calls.create(
        from_=PLIVO_FROM_NUMBER, to_=to_number,
        answer_url=answer_url, answer_method="POST",
    )
    app.logger.info("OTP dispatched to %s (call_uuid=%s)", to_number, call_uuid)
    return jsonify({"status": "call_initiated", "call_uuid": call_uuid}), 200


@otp_bp.route("/otp-answer", methods=["GET", "POST"])
def otp_answer():
    call_uuid = request.values.get("call_uuid")
    otp = otp_store.get(call_uuid)
    if not otp:
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
               '<Speak voice="Polly.Amy">Sorry, we could not find your one-time password. Goodbye.</Speak>'
               "<Hangup/></Response>")
        return Response(xml, mimetype="application/xml")
    action = abs_url("/otp/verify_otp?call_uuid=" + call_uuid)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><Response>'
        '<Speak voice="Polly.Amy">Your one-time password is '
        '<say-as interpret-as="spell-out">{otp}</say-as>. '
        'I repeat, <say-as interpret-as="spell-out">{otp}</say-as></Speak>'
        '<GetInput action="{action}" method="POST" inputType="dtmf" '
        'digitEndTimeout="5" numDigits="6">'
        '<Speak voice="Polly.Amy">Using your phone keypad, please enter the six digit code.</Speak>'
        "</GetInput></Response>"
    ).format(otp=otp, action=action)
    return Response(xml, mimetype="application/xml")


@otp_bp.route("/verify_otp", methods=["POST"])
def otp_verify():
    call_uuid = request.values.get("call_uuid")
    entered = request.values.get("Digits", "").strip()
    expected = otp_store.get(call_uuid)
    success = bool(expected) and entered == expected
    otp_store.pop(call_uuid, None)
    message = "Verification successful. Goodbye." if success else "Verification failed. Goodbye."
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           '<Speak voice="Polly.Amy">{m}</Speak><Hangup/></Response>').format(m=message)
    return Response(xml, mimetype="application/xml")


# =============================================================================
# verify  -> /verify/*
# =============================================================================
verify_bp = Blueprint("verify", __name__)
VALID_CHANNELS = {"sms", "voice", "whatsapp"}


@verify_bp.route("/send_otp", methods=["POST"])
def verify_send_otp():
    data = request.get_json(silent=True) or {}
    to_number = (data.get("to_number") or "").strip()
    channel = (data.get("channel") or "sms").strip().lower()
    if not to_number:
        return jsonify({"error": "to_number is required"}), 400
    if channel not in VALID_CHANNELS:
        return jsonify({"error": "channel must be one of %s" % sorted(VALID_CHANNELS)}), 400
    try:
        resp = verify_sessions.create(
            app_uuid=PLIVO_VERIFY_APP_UUID, recipient=to_number, channel=channel)
    except PlivoRestError as e:
        return jsonify({"error": str(e)}), 400
    body = _to_dict(resp)
    return jsonify({
        "status": "otp_sent", "channel": channel,
        "session_uuid": body.get("session_uuid") if isinstance(body, dict) else None,
        "response": body,
    }), 200


@verify_bp.route("/verify_otp", methods=["POST"])
def verify_check_otp():
    data = request.get_json(silent=True) or {}
    session_uuid = (data.get("session_uuid") or "").strip()
    otp = (data.get("otp") or "").strip()
    if not session_uuid or not otp:
        return jsonify({"error": "session_uuid and otp are required"}), 400
    try:
        resp = verify_sessions.validate(session_uuid=session_uuid, otp=otp)
    except PlivoRestError as e:
        return jsonify({"success": False, "error": str(e)}), 200
    return jsonify({"success": True, "response": _to_dict(resp)}), 200


@verify_bp.route("/sessions", methods=["GET"])
def verify_list_sessions():
    resp = verify_sessions.list()
    objects = getattr(resp, "objects", None)
    if objects is None and isinstance(resp, dict):
        objects = resp.get("objects", [])
    return jsonify({"sessions": [_to_dict(s) for s in (objects or [])]}), 200


# =============================================================================
# number-masking  -> /masking/*
# =============================================================================
masking_bp = Blueprint("masking", __name__)
_MASK_CUSTOMER_AGENT = {"918185075097": "917416588362"}  # normalized (no +)
_MASK_AGENT_CUSTOMER = {a: c for c, a in _MASK_CUSTOMER_AGENT.items()}


def _mask_normalize(num):
    return num.lstrip("+") if num else None


def _mask_dial_xml(destination):
    dial_to = "+" + _mask_normalize(destination)
    return ('<?xml version="1.0" encoding="UTF-8"?><Response>'
            '<Dial callerId="{cid}"><Number>{d}</Number></Dial></Response>'
            ).format(cid=PLIVO_FROM_NUMBER, d=dial_to)


@masking_bp.route("/handle_masked_incoming", methods=["GET", "POST"])
def masking_incoming():
    from_number = _mask_normalize(request.values.get("From"))
    app.logger.info("Masked incoming From=%s", from_number)
    if from_number in _MASK_CUSTOMER_AGENT:
        return Response(_mask_dial_xml(_MASK_CUSTOMER_AGENT[from_number]), mimetype="application/xml")
    if from_number in _MASK_AGENT_CUSTOMER:
        return Response(_mask_dial_xml(_MASK_AGENT_CUSTOMER[from_number]), mimetype="application/xml")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           "<Speak>Number not recognized</Speak><Hangup/></Response>")
    return Response(xml, mimetype="application/xml")


@masking_bp.route("/map", methods=["GET"])
def masking_map():
    return jsonify({"customer_agent_map": _MASK_CUSTOMER_AGENT,
                    "caller_id": PLIVO_FROM_NUMBER,
                    "answer_url": abs_url("/masking/handle_masked_incoming")}), 200


# =============================================================================
# number-masking-pin  -> /masking-pin/*
# =============================================================================
masking_pin_bp = Blueprint("masking_pin", __name__)
_MP_MAP = {"918185075097": {"agent": "917416588362", "pin": "1234"}}
_MP_LOOKUP = {}
for _c, _info in _MP_MAP.items():
    _c = _mask_normalize(_c)
    _a = _mask_normalize(_info["agent"])
    _MP_LOOKUP[_c] = {"other": _a, "pin": _info["pin"]}
    _MP_LOOKUP[_a] = {"other": _c, "pin": _info["pin"]}


@masking_pin_bp.route("/handle_incoming", methods=["GET", "POST"])
def mp_incoming():
    from_number = _mask_normalize(request.values.get("From"))
    if from_number in _MP_LOOKUP:
        action = abs_url("/masking-pin/verify_pin?from=" + from_number)
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
               '<GetInput action="{action}" method="POST" inputType="dtmf" '
               'digitEndTimeout="5" numDigits="4">'
               "<Speak>Please enter your four digit PIN</Speak></GetInput></Response>"
               ).format(action=action)
        return Response(xml, mimetype="application/xml")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           "<Speak>Number not recognized</Speak><Hangup/></Response>")
    return Response(xml, mimetype="application/xml")


@masking_pin_bp.route("/verify_pin", methods=["GET", "POST"])
def mp_verify_pin():
    from_number = _mask_normalize(request.args.get("from"))
    entered = request.values.get("Digits", "").strip()
    entry = _MP_LOOKUP.get(from_number)
    if entry and entered == entry["pin"]:
        dial_to = "+" + entry["other"]
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
               '<Dial callerId="{cid}" timeout="30" hangupOnStar="true" redirect="false">'
               "<Number>{d}</Number></Dial></Response>").format(cid=PLIVO_FROM_NUMBER, d=dial_to)
        return Response(xml, mimetype="application/xml")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           "<Speak>Incorrect PIN. Goodbye.</Speak><Hangup/></Response>")
    return Response(xml, mimetype="application/xml")


@masking_pin_bp.route("/map", methods=["GET"])
def mp_map():
    return jsonify({"map": _MP_MAP, "pin": "1234",
                    "answer_url": abs_url("/masking-pin/handle_incoming")}), 200


# =============================================================================
# conference-calling  -> /conference/*   and   -pin -> /conference-pin/*
# =============================================================================
def _make_conference_bp(name, conf_name, pin=None):
    bp = Blueprint(name, __name__)

    @bp.route("/join_conference", methods=["GET", "POST"])
    def join():
        if pin:
            action = abs_url("/%s/verify_pin" % _bp_prefix(name))
            xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
                   '<GetInput action="{action}" method="POST" inputType="dtmf" '
                   'digitEndTimeout="5" numDigits="4">'
                   "<Speak>Please enter your four digit PIN to join the conference</Speak>"
                   "</GetInput></Response>").format(action=action)
            return Response(xml, mimetype="application/xml")
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
               '<Conference enterSound="beep:1" exitSound="beep:1" record="false" '
               'waitSound="https://s3.amazonaws.com/plivocloud/music.mp3">'
               "{n}</Conference></Response>").format(n=conf_name)
        return Response(xml, mimetype="application/xml")

    if pin:
        @bp.route("/verify_pin", methods=["GET", "POST"])
        def verify_pin():
            entered = request.values.get("Digits", "").strip()
            if entered == pin:
                xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
                       '<Conference enterSound="beep:1" exitSound="beep:1">'
                       "{n}</Conference></Response>").format(n=conf_name)
                return Response(xml, mimetype="application/xml")
            xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
                   "<Speak>Incorrect PIN. Goodbye.</Speak><Hangup/></Response>")
            return Response(xml, mimetype="application/xml")

    @bp.route("/participants", methods=["GET"])
    def participants():
        return jsonify(_to_dict(plivo_client.conferences.get(conference_name=conf_name))), 200

    @bp.route("/participants/<member_id>", methods=["DELETE"])
    def kick(member_id):
        plivo_client.conferences.member_kick(conf_name, member_id)
        return jsonify({"conference": conf_name, "member_id": member_id, "status": "kicked"}), 200

    @bp.route("/mute/<member_id>", methods=["POST"])
    def mute(member_id):
        plivo_client.conferences.member_mute(conf_name, member_id)
        return jsonify({"conference": conf_name, "member_id": member_id, "status": "muted"}), 200

    @bp.route("/unmute/<member_id>", methods=["POST"])
    def unmute(member_id):
        plivo_client.conferences.member_mute_stop(conf_name, member_id)
        return jsonify({"conference": conf_name, "member_id": member_id, "status": "unmuted"}), 200

    @bp.route("/conference", methods=["DELETE"])
    def end():
        plivo_client.conferences.hangup(conf_name)
        return jsonify({"conference": conf_name, "status": "ended"}), 200

    return bp


def _bp_prefix(name):
    return {"conference": "conference", "conference_pin": "conference-pin"}[name]


conference_bp = _make_conference_bp("conference", "friends-conference")
conference_pin_bp = _make_conference_bp("conference_pin", "friends-conference-pin", pin="1234")


# =============================================================================
# multiparty-calling  -> /mpc/*
# =============================================================================
mpc_bp = Blueprint("mpc", __name__)


def _mpc_add(name, number, role):
    return plivo_client.multi_party_calls.add_participant(
        friendly_name=name, role=role, from_=PLIVO_FROM_NUMBER, to_=number,
        enter_sound="beep:1", start_mpc_on_enter=True)


def _mpc_call_uuid(resp):
    data = _to_dict(resp)
    if isinstance(data, dict):
        return data.get("call_uuid") or data.get("callUuid") or data
    return data


@mpc_bp.route("/start_mpc", methods=["POST"])
def mpc_start():
    body = request.get_json(silent=True) or {}
    name = body.get("name")
    participants = body.get("participants")
    if not name or not participants:
        return jsonify({"error": "name and participants are required"}), 400
    created = []
    for p in participants:
        number, role = p.get("number"), p.get("role")
        if not number or not role:
            return jsonify({"error": "each participant needs number and role"}), 400
        created.append({"number": number, "role": role,
                        "call_uuid": _mpc_call_uuid(_mpc_add(name, number, role))})
    return jsonify({"name": name, "participants": created}), 201


@mpc_bp.route("/add_participant", methods=["POST"])
def mpc_add_participant():
    body = request.get_json(silent=True) or {}
    name, number, role = body.get("name"), body.get("number"), body.get("role")
    if not name or not number or not role:
        return jsonify({"error": "name, number and role are required"}), 400
    return jsonify({"name": name, "number": number, "role": role,
                    "call_uuid": _mpc_call_uuid(_mpc_add(name, number, role))}), 201


@mpc_bp.route("/mpc/<name>", methods=["GET"])
def mpc_get(name):
    return jsonify(_to_dict(plivo_client.multi_party_calls.get(friendly_name=name))), 200


@mpc_bp.route("/mpcs", methods=["GET"])
def mpc_list():
    return jsonify({"mpcs": _to_dict(plivo_client.multi_party_calls.list())}), 200


@mpc_bp.route("/mpc/<name>", methods=["DELETE"])
def mpc_stop(name):
    plivo_client.multi_party_calls.stop(friendly_name=name)
    return jsonify({"name": name, "status": "terminated"}), 200


# =============================================================================
# voice-alert  -> /alert/*
# =============================================================================
alert_bp = Blueprint("alert", __name__)


@alert_bp.route("/send_alert", methods=["POST"])
def alert_send():
    data = request.get_json(silent=True) or {}
    to_number = data.get("to_number")
    message = data.get("message")
    if not to_number or not message:
        return jsonify({"error": "to_number and message are required"}), 400
    alert_id = str(uuid.uuid4())
    alert_store[alert_id] = message
    answer_url = abs_url("/alert/alert_answer?alert_id=" + alert_id)
    plivo_client.calls.create(from_=PLIVO_FROM_NUMBER, to_=to_number,
                              answer_url=answer_url, answer_method="POST")
    return jsonify({"status": "call_initiated", "alert_id": alert_id}), 200


@alert_bp.route("/alert_answer", methods=["GET", "POST"])
def alert_answer():
    message = alert_store.get(request.values.get("alert_id"))
    if not message:
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
               '<Speak voice="Polly.Amy">Alert not found</Speak><Hangup/></Response>')
        return Response(xml, mimetype="application/xml")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           '<Speak voice="Polly.Amy">{m}</Speak><Hangup/></Response>'
           ).format(m=_xml_escape(message))
    return Response(xml, mimetype="application/xml")


# =============================================================================
# voice-notification  -> /notification/*
# =============================================================================
notification_bp = Blueprint("notification", __name__)


@notification_bp.route("/send_notification", methods=["POST"])
def notification_send():
    data = request.get_json(silent=True) or {}
    to_numbers = data.get("to_numbers")
    template = data.get("template")
    variables_list = data.get("variables_list") or [{} for _ in (to_numbers or [])]
    if not to_numbers or not isinstance(to_numbers, list) or not template:
        return jsonify({"error": "to_numbers (list) and template are required"}), 400
    results = []
    ids = []
    for i, number in enumerate(to_numbers):
        variables = variables_list[i] if i < len(variables_list) else {}
        try:
            message = template.format(**variables)
        except (KeyError, IndexError) as e:
            return jsonify({"error": "template/variables mismatch: %s" % e}), 400
        notification_id = str(uuid.uuid4())
        notification_store[notification_id] = message
        answer_url = abs_url("/notification/notification_answer?notification_id=" + notification_id)
        try:
            resp = plivo_client.calls.create(from_=PLIVO_FROM_NUMBER, to_=number,
                                             answer_url=answer_url, answer_method="POST")
            ids.append(notification_id)
            results.append({"to_number": number, "notification_id": notification_id,
                            "status": "call_initiated",
                            "request_uuid": _to_dict(resp).get("request_uuid")
                            if isinstance(_to_dict(resp), dict) else None})
        except PlivoRestError as e:
            results.append({"to_number": number, "status": "failed", "error": str(e)})
    return jsonify({"notification_ids": ids, "notifications": results}), 200


@notification_bp.route("/notification_answer", methods=["GET", "POST"])
def notification_answer():
    message = notification_store.get(request.values.get("notification_id"))
    if not message:
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
               '<Speak voice="Polly.Amy">Notification not found</Speak><Hangup/></Response>')
        return Response(xml, mimetype="application/xml")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           '<Speak voice="Polly.Amy">{m}</Speak><Hangup/></Response>'
           ).format(m=_xml_escape(message))
    return Response(xml, mimetype="application/xml")


# =============================================================================
# click2call  -> /click2call/*
# =============================================================================
click2call_bp = Blueprint("click2call", __name__)


@click2call_bp.route("/call", methods=["POST"])
def c2c_call():
    data = request.get_json(silent=True) or {}
    to_number = (data.get("to_number") or "").strip()
    caller_name = (data.get("caller_name") or "there").strip()
    if not to_number:
        return jsonify({"error": "to_number is required"}), 400
    answer_url = abs_url("/click2call/answer?name=" + quote(caller_name))
    resp = plivo_client.calls.create(from_=PLIVO_FROM_NUMBER, to_=to_number,
                                     answer_url=answer_url, answer_method="GET")
    request_uuid = resp.get("request_uuid", resp) if hasattr(resp, "get") else resp
    return jsonify({"status": "call_initiated", "request_uuid": str(request_uuid)}), 200


@click2call_bp.route("/answer", methods=["GET", "POST"])
def c2c_answer():
    name = request.values.get("name", "there")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           '<Speak voice="Polly.Amy">Hi {n}, this is a click to call demo. '
           "Thank you for connecting.</Speak><Hangup/></Response>"
           ).format(n=_xml_escape(name))
    return Response(xml, mimetype="application/xml")


# =============================================================================
# sms  -> /sms/*   (send via US org; list/get via India org)
# =============================================================================
sms_bp = Blueprint("sms", __name__)


@sms_bp.route("/send_sms", methods=["POST"])
def sms_send():
    data = request.get_json(silent=True) or {}
    to_number = (data.get("to_number") or "").strip()
    message = data.get("message")
    if not to_number or not message:
        return jsonify({"error": "to_number and message are required"}), 400
    resp = us_client.messages.create(src=PLIVO_US_FROM_NUMBER, dst=to_number, text=message,
                                     url=abs_url("/sms/message_status"))
    return jsonify(_to_dict(resp)), 200


@sms_bp.route("/send_sms_bulk", methods=["POST"])
def sms_send_bulk():
    data = request.get_json(silent=True) or {}
    to_numbers = data.get("to_numbers")
    message = data.get("message")
    if not to_numbers or not isinstance(to_numbers, list) or not message:
        return jsonify({"error": "to_numbers (list) and message are required"}), 400
    dst = "<".join(n.strip() for n in to_numbers if n and n.strip())
    if not dst:
        return jsonify({"error": "to_numbers contained no valid numbers"}), 400
    resp = us_client.messages.create(src=PLIVO_US_FROM_NUMBER, dst=dst, text=message,
                                     url=abs_url("/sms/message_status"))
    return jsonify(_to_dict(resp)), 200


@sms_bp.route("/messages", methods=["GET"])
def sms_list():
    resp = plivo_client.messages.list(limit=20)
    objects = getattr(resp, "objects", None)
    if objects is None and isinstance(resp, dict):
        objects = resp.get("objects", [])
    msgs = [_to_dict(m) for m in (objects or [])]
    return jsonify({"messages": msgs, "count": len(msgs)}), 200


@sms_bp.route("/message/<msg_uuid>", methods=["GET"])
def sms_get(msg_uuid):
    return jsonify(_to_dict(plivo_client.messages.get(msg_uuid))), 200


@sms_bp.route("/message_status", methods=["POST"])
def sms_status():
    app.logger.info("Delivery status: %s", request.values.to_dict())
    return "OK", 200


# =============================================================================
# call-recording  -> /recording/*
# =============================================================================
recording_bp = Blueprint("recording", __name__)


@recording_bp.route("/voicemail", methods=["GET", "POST"])
def rec_voicemail():
    base = abs_url("/recording")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           '<Speak voice="Polly.Amy">Please leave a message after the beep. '
           "Press pound when done.</Speak>"
           '<Record action="{base}/handle_recording" transcriptionType="auto" '
           'transcriptionUrl="{base}/handle_transcription" '
           'maxLength="120" finishOnKey="#" playBeep="true"/>'
           '<Speak voice="Polly.Amy">Thank you for your message. Goodbye.</Speak>'
           "<Hangup/></Response>").format(base=base)
    return Response(xml, mimetype="application/xml")


@recording_bp.route("/handle_recording", methods=["POST"])
def rec_handle_recording():
    fields = request.values.to_dict()
    call_uuid = fields.get("CallUUID")
    if call_uuid:
        entry = recordings.setdefault(call_uuid, {})
        entry.update({"call_uuid": call_uuid, "record_url": fields.get("RecordUrl"),
                      "recording_id": fields.get("RecordingID"),
                      "recording_duration": fields.get("RecordingDuration"),
                      "from": fields.get("From")})
    return "OK", 200


@recording_bp.route("/handle_transcription", methods=["POST"])
def rec_handle_transcription():
    fields = request.values.to_dict()
    call_uuid = fields.get("call_uuid")
    if call_uuid:
        entry = recordings.setdefault(call_uuid, {"call_uuid": call_uuid})
        entry.update({"transcription_text": fields.get("transcription"),
                      "transcription_url": fields.get("transcription_url", fields.get("TranscriptionUrl")),
                      "transcription_status": fields.get("status", fields.get("Status"))})
    return "OK", 200


@recording_bp.route("/recordings", methods=["GET"])
def rec_list():
    return jsonify({"recordings": list(recordings.values())}), 200


@recording_bp.route("/recording/<call_uuid>", methods=["GET"])
def rec_get(call_uuid):
    entry = recordings.get(call_uuid)
    if not entry:
        return jsonify({"error": "recording not found", "call_uuid": call_uuid}), 404
    return jsonify(entry), 200


# =============================================================================
# call-status  -> /status/*
# =============================================================================
status_bp = Blueprint("status", __name__)


@status_bp.route("/live_calls", methods=["GET"])
def st_live_calls():
    return jsonify({"live_calls": _to_dict(plivo_client.live_calls.list())}), 200


@status_bp.route("/call/<call_uuid>", methods=["GET"])
def st_call(call_uuid):
    return jsonify(_to_dict(plivo_client.calls.get(call_uuid))), 200


@status_bp.route("/calls", methods=["GET"])
def st_calls():
    limit = int(request.args.get("limit", 10))
    offset = int(request.args.get("offset", 0))
    return jsonify({"limit": limit, "offset": offset,
                    "calls": _to_dict(plivo_client.calls.list(limit=limit, offset=offset))}), 200


# =============================================================================
# softphone  -> /softphone/*
# =============================================================================
softphone_bp = Blueprint("softphone", __name__)
SOFTPHONE_APP_NAME = "dashboard-softphone"


def _get_or_create_softphone_app():
    answer_url = abs_url("/softphone/softphone_answer")
    existing = plivo_client.applications.list(app_name=SOFTPHONE_APP_NAME)
    objects = getattr(existing, "objects", None)
    if objects is None and isinstance(existing, dict):
        objects = existing.get("objects", [])
    for obj in objects or []:
        raw = _to_dict(obj)
        if isinstance(raw, dict) and raw.get("app_id"):
            return raw["app_id"]
    resp = plivo_client.applications.create(app_name=SOFTPHONE_APP_NAME,
                                            answer_url=answer_url, answer_method="POST")
    raw = _to_dict(resp)
    return raw.get("app_id") if isinstance(raw, dict) else None


@softphone_bp.route("/endpoint", methods=["GET"])
def sp_endpoint():
    username = "softphone" + secrets.token_hex(4)
    password = secrets.token_hex(12)
    app_id = _get_or_create_softphone_app()
    resp = plivo_client.endpoints.create(username=username, password=password,
                                         alias="softphone", app_id=app_id)
    raw = _to_dict(resp)
    actual_username = (raw.get("username") if isinstance(raw, dict) else None) or username
    return jsonify({"username": actual_username, "password": password}), 200


@softphone_bp.route("/softphone_answer", methods=["GET", "POST"])
def sp_answer():
    to_number = (request.values.get("To") or request.values.get("to_number") or "").strip()
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           '<Dial callerId="{cid}"><Number>{n}</Number></Dial></Response>'
           ).format(cid=_xml_escape(PLIVO_FROM_NUMBER), n=_xml_escape(to_number))
    return Response(xml, mimetype="application/xml")


@softphone_bp.route("/", methods=["GET"])
def sp_page():
    return Response(SOFTPHONE_PAGE, mimetype="text/html")


# =============================================================================
# App-level error handlers (cover conference / mpc SDK errors across blueprints)
# =============================================================================
@app.errorhandler(ResourceNotFoundError)
def _handle_not_found(err):
    return jsonify({"error": "not found", "detail": str(err)}), 404


@app.errorhandler(PlivoRestError)
def _handle_plivo_error(err):
    message = str(err)
    if "404" in message or "not found" in message.lower():
        return jsonify({"error": "not found", "detail": message}), 404
    return jsonify({"error": "plivo api error", "detail": message}), 502


# =============================================================================
# Register blueprints under their prefixes
# =============================================================================
app.register_blueprint(otp_bp, url_prefix="/otp")
app.register_blueprint(verify_bp, url_prefix="/verify")
app.register_blueprint(masking_bp, url_prefix="/masking")
app.register_blueprint(masking_pin_bp, url_prefix="/masking-pin")
app.register_blueprint(conference_bp, url_prefix="/conference")
app.register_blueprint(conference_pin_bp, url_prefix="/conference-pin")
app.register_blueprint(mpc_bp, url_prefix="/mpc")
app.register_blueprint(alert_bp, url_prefix="/alert")
app.register_blueprint(notification_bp, url_prefix="/notification")
app.register_blueprint(click2call_bp, url_prefix="/click2call")
app.register_blueprint(sms_bp, url_prefix="/sms")
app.register_blueprint(recording_bp, url_prefix="/recording")
app.register_blueprint(status_bp, url_prefix="/status")
app.register_blueprint(softphone_bp, url_prefix="/softphone")


# =============================================================================
# IVR router  ->  single inbound entry point to every inbound feature
# =============================================================================
# Digit -> the inbound handler to <Redirect> the call to.
IVR_ROUTES = {
    "1": "/masking/handle_masked_incoming",
    "2": "/masking-pin/handle_incoming",
    "3": "/conference/join_conference",
    "4": "/conference-pin/join_conference",
    "5": "/recording/voicemail",
}


@app.route("/ivr_router", methods=["GET", "POST"])
def ivr_router():
    """Demo menu: one number reaches every inbound feature."""
    action = abs_url("/ivr_route")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><Response>'
        '<GetInput action="{action}" method="POST" inputType="dtmf" '
        'numDigits="1" digitEndTimeout="5">'
        '<Speak voice="Polly.Amy">Welcome to the Plivo communication platform demo. '
        "Press 1 for number masking, 2 for PIN masking, 3 for conference, "
        "4 for PIN conference, 5 to leave a voicemail recording.</Speak>"
        "</GetInput></Response>"
    ).format(action=action)
    return Response(xml, mimetype="application/xml")


@app.route("/ivr_route", methods=["GET", "POST"])
def ivr_route():
    """Read the pressed digit and redirect the call to the matching handler."""
    digit = request.values.get("Digits", "").strip()
    target = IVR_ROUTES.get(digit)
    if not target:
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
               '<Speak voice="Polly.Amy">Sorry, that was not a valid choice. Goodbye.</Speak>'
               "<Hangup/></Response>")
        return Response(xml, mimetype="application/xml")
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Response>'
           "<Redirect>{url}</Redirect></Response>").format(url=abs_url(target))
    return Response(xml, mimetype="application/xml")


@app.route("/", methods=["GET"])
def index():
    return Response(DASHBOARD_PAGE.replace("__NGROK_BASE__", _base_url()),
                    mimetype="text/html")


# =============================================================================
# HTML: softphone page (served at /softphone/)
# =============================================================================
SOFTPHONE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Plivo Softphone</title>
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
<script src="https://cdn.plivo.com/sdk/browser/v2/plivo.min.js"></script></head>
<body class="bg-light"><div class="container" style="max-width:480px;">
<div class="card shadow-sm mt-5"><div class="card-body p-4">
<h3 class="card-title mb-1">Plivo Softphone</h3>
<p class="text-muted small mb-4">WebRTC softphone (part of the dashboard).</p>
<div class="mb-3"><label class="form-label">Destination number (E.164)</label>
<input type="text" class="form-control" id="number" placeholder="+14155552671"></div>
<div class="d-flex gap-2 mb-4">
<button id="registerBtn" class="btn btn-secondary flex-fill">Register</button>
<button id="callBtn" class="btn btn-primary flex-fill" disabled>Call</button>
<button id="hangupBtn" class="btn btn-danger flex-fill" disabled>Hang Up</button></div>
<div class="mb-2"><span class="text-muted small">Endpoint:</span>
<span id="endpointState" class="badge bg-secondary">not registered</span></div>
<div class="mb-2"><span class="text-muted small">Call:</span>
<span id="callState" class="badge bg-secondary">idle</span></div>
<div id="log" class="mt-3 small text-muted" style="white-space:pre-wrap;"></div>
</div></div></div>
<script>
const registerBtn=document.getElementById("registerBtn"),callBtn=document.getElementById("callBtn"),
hangupBtn=document.getElementById("hangupBtn"),endpointState=document.getElementById("endpointState"),
callState=document.getElementById("callState"),logEl=document.getElementById("log");
function log(m){logEl.textContent="["+new Date().toLocaleTimeString()+"] "+m+"\\n"+logEl.textContent;}
function setEndpoint(t,c){endpointState.textContent=t;endpointState.className="badge "+c;}
function setCall(t,c){callState.textContent=t;callState.className="badge "+c;}
function resolvePlivo(o){const P=window.Plivo;if(!P)throw new Error("Plivo SDK failed to load");
console.log("window.Plivo typeof:",typeof P,"keys:",(typeof P==="object"?Object.keys(P):"(callable)"));
if(typeof P==="function")return new P(o);
if(typeof P.PlivoWebSDK==="function")return new P.PlivoWebSDK(o);
if(typeof P.Plivo==="function")return new P.Plivo(o);
if(P.default&&typeof P.default==="function")return new P.default(o);
if(typeof P.getInstance==="function")return P.getInstance(o);
throw new Error("No Plivo constructor on window.Plivo");}
const options={debug:"DEBUG",permOnClick:true,enableTracking:true,closeProtection:true};
let plivoWebSdk;
try{plivoWebSdk=resolvePlivo(options);log("Plivo SDK initialized.");}
catch(e){log("SDK init error: "+e.message);setEndpoint("SDK error","bg-danger");registerBtn.disabled=true;throw e;}
const MAX_LOGIN_ATTEMPTS=3,LOGIN_RETRY_DELAY_MS=2000;let currentCreds=null,loginAttempts=0;
function attemptLogin(c){currentCreds=c;loginAttempts+=1;
setEndpoint("logging in ("+loginAttempts+"/"+MAX_LOGIN_ATTEMPTS+")...","bg-warning text-dark");
log("Login attempt "+loginAttempts+" of "+MAX_LOGIN_ATTEMPTS+"...");
plivoWebSdk.client.login(c.username,c.password);}
plivoWebSdk.client.on("onLogin",()=>{loginAttempts=0;setEndpoint("registered","bg-success");
log("Logged in.");callBtn.disabled=false;registerBtn.disabled=false;});
plivoWebSdk.client.on("onLoginFailed",(err)=>{log("Login failed: "+err);
if(currentCreds&&loginAttempts<MAX_LOGIN_ATTEMPTS){setEndpoint("retrying in 2s...","bg-warning text-dark");
setTimeout(()=>attemptLogin(currentCreds),LOGIN_RETRY_DELAY_MS);}
else{setEndpoint("login failed","bg-danger");log("Giving up.");registerBtn.disabled=false;}});
plivoWebSdk.client.on("onCalling",()=>setCall("calling","bg-warning text-dark"));
plivoWebSdk.client.on("onCallRemoteRinging",()=>setCall("ringing","bg-warning text-dark"));
plivoWebSdk.client.on("onCallAnswered",()=>{setCall("in call","bg-success");hangupBtn.disabled=false;});
plivoWebSdk.client.on("onCallTerminated",()=>{setCall("idle","bg-secondary");hangupBtn.disabled=true;log("Call ended.");});
plivoWebSdk.client.on("onCallFailed",(err)=>{setCall("failed","bg-danger");hangupBtn.disabled=true;log("Call failed: "+err);});
registerBtn.addEventListener("click",async()=>{registerBtn.disabled=true;
setEndpoint("registering...","bg-warning text-dark");
try{const res=await fetch("/softphone/endpoint");const creds=await res.json();
if(!res.ok)throw new Error(creds.error||"failed");log("Got endpoint "+creds.username);
loginAttempts=0;attemptLogin(creds);}
catch(e){setEndpoint("error","bg-danger");log("Register error: "+e);registerBtn.disabled=false;}});
callBtn.addEventListener("click",()=>{const n=document.getElementById("number").value.trim();
if(!n){log("Enter a number first.");return;}log("Calling "+n+"...");plivoWebSdk.client.call(n);});
hangupBtn.addEventListener("click",()=>{plivoWebSdk.client.hangup();log("Hangup requested.");});
</script></body></html>"""


# =============================================================================
# HTML: the unified dashboard (served at /)
# =============================================================================
DASHBOARD_PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Plivo Communication Platform</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root{
  --accent:#4f46e5; --accent-hover:#4338ca; --accent-soft:#eef2ff; --accent-ring:rgba(79,70,229,.35);
  --bg:#f7f8fa; --surface:#ffffff; --surface-2:#fbfbfd;
  --border:#e6e8ec; --border-strong:#d6d9e0;
  --text:#0f172a; --text-muted:#64748b; --text-faint:#94a3b8;
  --success:#16a34a; --success-soft:#f0fdf4; --error:#dc2626; --error-soft:#fef2f2;
  --code-bg:#0d1220; --code-text:#e2e8f0;
  --radius:12px; --radius-sm:8px;
  --shadow:0 1px 2px rgba(16,24,40,.04),0 4px 14px rgba(16,24,40,.06);
  --shadow-lift:0 10px 30px rgba(16,24,40,.12);
  --nav-h:60px;
}
*{box-sizing:border-box;}
html{scroll-behavior:smooth;}
body{margin:0;background:var(--bg);color:var(--text);
  font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;
  font-size:14px;line-height:1.5;-webkit-font-smoothing:antialiased;}
a{color:inherit;text-decoration:none;}
.icon{width:18px;height:18px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none;}

/* ---------- top nav ---------- */
.topbar{position:sticky;top:0;z-index:50;height:var(--nav-h);display:flex;align-items:center;
  gap:12px;padding:0 24px;background:rgba(255,255,255,.85);backdrop-filter:saturate(180%) blur(10px);
  border-bottom:1px solid var(--border);}
.brand{display:flex;align-items:center;gap:10px;font-weight:600;font-size:15px;letter-spacing:-.01em;}
.brand .logo{width:26px;height:26px;border-radius:7px;background:linear-gradient(135deg,var(--accent),#7c74f0);
  display:grid;place-items:center;color:#fff;}
.brand .logo .icon{width:15px;height:15px;stroke-width:2.2;}
.status{margin-left:auto;display:flex;align-items:center;gap:8px;font-size:12.5px;color:var(--text-muted);
  background:var(--success-soft);border:1px solid #bbf7d0;color:#166534;padding:5px 11px;border-radius:999px;font-weight:500;}
.status .dot{width:7px;height:7px;border-radius:50%;background:var(--success);box-shadow:0 0 0 0 rgba(22,163,74,.5);
  animation:pulse 2s infinite;}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(22,163,74,.45);}70%{box-shadow:0 0 0 6px rgba(22,163,74,0);}100%{box-shadow:0 0 0 0 rgba(22,163,74,0);}}

/* ---------- shell ---------- */
.shell{display:grid;grid-template-columns:236px 1fr;gap:0;max-width:1320px;margin:0 auto;}
.sidebar{position:sticky;top:var(--nav-h);align-self:start;height:calc(100vh - var(--nav-h));
  padding:22px 14px;border-right:1px solid var(--border);}
.side-label{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--text-faint);
  font-weight:600;padding:0 10px;margin:0 0 10px;}
.nav-link{display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:var(--radius-sm);
  color:var(--text-muted);font-weight:500;margin-bottom:2px;transition:all .15s ease;cursor:pointer;}
.nav-link .icon{width:16px;height:16px;color:var(--text-faint);transition:color .15s ease;}
.nav-link:hover{background:var(--surface-2);color:var(--text);}
.nav-link.active{background:var(--accent-soft);color:var(--accent);}
.nav-link.active .icon{color:var(--accent);}

/* ---------- main ---------- */
.content{padding:28px 32px 80px;min-width:0;}
.page-lead{color:var(--text-muted);font-size:13px;margin:0 0 26px;}
.page-lead code{background:var(--surface);border:1px solid var(--border);padding:2px 7px;border-radius:6px;
  font-size:12px;color:var(--accent);}
.section{scroll-margin-top:calc(var(--nav-h) + 16px);margin-bottom:40px;}
.sec-head{margin:0 0 16px;}
.sec-head h2{font-size:18px;font-weight:600;letter-spacing:-.01em;margin:0;}
.sec-head p{margin:3px 0 0;color:var(--text-muted);font-size:13px;}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:18px;}

/* ---------- card ---------- */
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);
  padding:18px;box-shadow:var(--shadow);transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease;
  display:flex;flex-direction:column;}
.card:hover{transform:translateY(-3px);box-shadow:var(--shadow-lift);border-color:var(--border-strong);}
.card.wide{grid-column:1 / -1;}
.card-head{display:flex;align-items:center;gap:11px;margin-bottom:6px;}
.card-ico{width:34px;height:34px;border-radius:9px;background:var(--accent-soft);color:var(--accent);
  display:grid;place-items:center;flex:none;}
.card-ico .icon{width:18px;height:18px;}
.card-title{font-size:14.5px;font-weight:600;margin:0;letter-spacing:-.01em;}
.tag{margin-left:auto;font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;
  padding:3px 8px;border-radius:999px;}
.tag.live{background:var(--success-soft);color:#15803d;}
.tag.inbound{background:var(--accent-soft);color:var(--accent);}
.card-desc{color:var(--text-muted);font-size:12.5px;margin:0 0 14px;min-height:32px;}
.fields{display:flex;flex-direction:column;gap:8px;margin-bottom:12px;}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:8px;}
.row-inline{display:flex;gap:8px;}
.input,select.input{width:100%;padding:8px 11px;border:1px solid var(--border-strong);border-radius:var(--radius-sm);
  font-family:inherit;font-size:13px;color:var(--text);background:var(--surface);transition:border-color .15s,box-shadow .15s;}
.input::placeholder{color:var(--text-faint);}
.input:focus{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-ring);}
.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:auto;}

/* ---------- buttons ---------- */
.btn{position:relative;display:inline-flex;align-items:center;justify-content:center;gap:6px;
  font-family:inherit;font-size:13px;font-weight:600;padding:8px 14px;border-radius:var(--radius-sm);
  border:1px solid transparent;cursor:pointer;transition:all .15s ease;white-space:nowrap;}
.btn:active{transform:translateY(1px);}
.btn-primary{background:var(--accent);color:#fff;box-shadow:0 1px 2px rgba(79,70,229,.35);}
.btn-primary:hover{background:var(--accent-hover);}
.btn-secondary{background:var(--surface);color:var(--text);border-color:var(--border-strong);}
.btn-secondary:hover{background:var(--surface-2);border-color:var(--text-faint);}
.btn-ghost{background:transparent;color:var(--text-muted);}
.btn-ghost:hover{background:var(--surface-2);color:var(--text);}
.btn-danger{background:var(--error-soft);color:var(--error);border-color:#fecaca;}
.btn-danger:hover{background:#fee2e2;}
.btn.is-loading{color:transparent !important;pointer-events:none;}
.btn.is-loading::after{content:"";position:absolute;width:14px;height:14px;border-radius:50%;
  border:2px solid currentColor;border-top-color:transparent;
  color:#fff;animation:spin .6s linear infinite;}
.btn-secondary.is-loading::after,.btn-ghost.is-loading::after,.btn-danger.is-loading::after{color:var(--text-muted);}
@keyframes spin{to{transform:rotate(360deg);}}
.btn-xs{padding:4px 9px;font-size:11.5px;}

/* ---------- conference member rows ---------- */
.members{display:flex;flex-direction:column;gap:7px;margin-top:12px;}
.members:empty{margin-top:0;}
.mrow{display:flex;align-items:center;gap:10px;padding:8px 11px;background:var(--surface-2);
  border:1px solid var(--border);border-radius:var(--radius-sm);}
.mrow-name{font-size:12.5px;font-weight:500;color:var(--text);}
.mrow-badge{font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;
  color:#92400e;background:#fef3c7;border:1px solid #fde68a;padding:1px 6px;border-radius:999px;}
.mrow-acts{margin-left:auto;display:flex;gap:6px;}
.mrow-empty{font-size:12.5px;color:var(--text-faint);padding:8px 2px;}

/* ---------- note ---------- */
.note{background:#fffbeb;border:1px solid #fde68a;color:#92400e;border-radius:var(--radius-sm);
  padding:9px 11px;font-size:12px;margin-bottom:12px;line-height:1.45;}
.note code{display:inline-block;background:#fff;border:1px solid #fcd34d;color:#92400e;
  padding:1px 6px;border-radius:5px;margin-top:3px;font-size:11.5px;word-break:break-all;}

/* ---------- response ---------- */
.resp{display:none;margin-top:14px;background:var(--code-bg);color:var(--code-text);border-radius:var(--radius-sm);
  padding:12px 14px;font-family:'SF Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  font-size:12px;line-height:1.55;white-space:pre-wrap;word-break:break-word;max-height:300px;overflow:auto;
  border-left:3px solid #334155;cursor:pointer;}
.resp.show{display:block;}
.resp.ok{border-left-color:var(--success);}
.resp.err{border-left-color:var(--error);}
.resp.fade{animation:fadeUp .28s ease;}
.resp.collapsed{max-height:38px;overflow:hidden;}
@keyframes fadeUp{from{opacity:0;transform:translateY(4px);}to{opacity:1;transform:translateY(0);}}
.resp-status{color:#94a3b8;font-weight:600;}
.j-key{color:#93c5fd;}
.j-str{color:#86efac;}
.j-num{color:#fca5a5;}
.j-bool{color:#c4b5fd;}
.j-null{color:#94a3b8;}

@media (max-width:860px){
  .shell{grid-template-columns:1fr;}
  .sidebar{display:none;}
  .content{padding:22px 18px 60px;}
}
</style></head>
<body>

<!-- icon sprite -->
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<symbol id="i-bolt" viewBox="0 0 24 24"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/></symbol>
<symbol id="i-phone" viewBox="0 0 24 24"><path d="M14.05 2a9 9 0 0 1 8 7.94"/><path d="M14.05 6A5 5 0 0 1 18 10"/><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/></symbol>
<symbol id="i-shield" viewBox="0 0 24 24"><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/></symbol>
<symbol id="i-eyeoff" viewBox="0 0 24 24"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/><line x1="2" x2="22" y1="2" y2="22"/></symbol>
<symbol id="i-lock" viewBox="0 0 24 24"><rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></symbol>
<symbol id="i-users" viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></symbol>
<symbol id="i-headphones" viewBox="0 0 24 24"><path d="M3 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5a9 9 0 0 1 18 0v5a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3"/></symbol>
<symbol id="i-bell" viewBox="0 0 24 24"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></symbol>
<symbol id="i-megaphone" viewBox="0 0 24 24"><path d="m3 11 18-5v12L3 14v-3z"/><path d="M11.6 16.8a3 3 0 1 1-5.8-1.6"/></symbol>
<symbol id="i-click" viewBox="0 0 24 24"><path d="m9 9 5 12 1.8-5.2L21 14Z"/><path d="M7.2 2.2 8 5.1"/><path d="m5.1 8-2.9-.8"/><path d="M14 4.1 12 6"/><path d="m6 12-1.9 2"/></symbol>
<symbol id="i-message" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></symbol>
<symbol id="i-mic" viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" x2="12" y1="19" y2="22"/></symbol>
<symbol id="i-activity" viewBox="0 0 24 24"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></symbol>
<symbol id="i-monitor" viewBox="0 0 24 24"><rect width="20" height="14" x="2" y="3" rx="2"/><line x1="8" x2="16" y1="21" y2="21"/><line x1="12" x2="12" y1="17" y2="21"/></symbol>
<symbol id="i-server" viewBox="0 0 24 24"><rect width="20" height="8" x="2" y="2" rx="2"/><rect width="20" height="8" x="2" y="14" rx="2"/><line x1="6" x2="6.01" y1="6" y2="6"/><line x1="6" x2="6.01" y1="18" y2="18"/></symbol>
</defs></svg>

<header class="topbar">
  <span class="brand"><span class="logo"><svg class="icon"><use href="#i-bolt"/></svg></span>Plivo Communication Platform</span>
  <span class="status"><span class="dot"></span>14 features · live</span>
</header>

<div class="shell">
<aside class="sidebar">
  <p class="side-label">Use cases</p>
  <a class="nav-link" href="#s1"><svg class="icon"><use href="#i-shield"/></svg>Authentication</a>
  <a class="nav-link" href="#s2"><svg class="icon"><use href="#i-lock"/></svg>Privacy</a>
  <a class="nav-link" href="#s3"><svg class="icon"><use href="#i-users"/></svg>Multi-party</a>
  <a class="nav-link" href="#s4"><svg class="icon"><use href="#i-megaphone"/></svg>Engagement</a>
  <a class="nav-link" href="#s5"><svg class="icon"><use href="#i-mic"/></svg>Recording &amp; Intelligence</a>
  <a class="nav-link" href="#s6"><svg class="icon"><use href="#i-activity"/></svg>Infrastructure</a>
</aside>

<main class="content">
<p class="page-lead">Public base for Answer/callback URLs: <code>__NGROK_BASE__</code></p>

<!-- ===== IVR Router (demo entry point) ===== -->
<article class="card wide" style="border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft),var(--shadow);margin-bottom:32px;">
  <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-phone"/></svg></span>
    <h3 class="card-title">IVR Router — demo entry point</h3><span class="tag inbound">inbound</span></div>
  <p class="card-desc">Point <b>one</b> Plivo number at this menu and reach every inbound feature by keypad:
    <b>1</b> number masking · <b>2</b> PIN masking · <b>3</b> conference · <b>4</b> PIN conference · <b>5</b> voicemail recording.</p>
  <div class="note">Configure this single <b>Answer URL</b> once<br><code>__NGROK_BASE__/ivr_router</code></div>
  <p class="card-desc" style="margin:0;">Demo convenience — instead of assigning a separate number to each inbound demo, callers land here and press a digit to be redirected to the matching handler.</p>
</article>

<!-- ===== Authentication ===== -->
<section id="s1" class="section">
 <div class="sec-head"><h2>Authentication</h2><p>Verify identity before you trust it — one-time codes over voice, SMS &amp; WhatsApp.</p></div>
 <div class="grid">
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-phone"/></svg></span><h3 class="card-title">Voice OTP</h3><span class="tag live">live</span></div>
    <p class="card-desc">Deliver a one-time code by phone call and verify the keypad reply — the code never leaves your server.</p>
    <div class="fields"><input id="otp_num" class="input" placeholder="+919999999999"></div>
    <div class="actions"><button class="btn btn-primary" data-h="otpDispatch">Send OTP Call</button></div>
    <pre id="otp_resp" class="resp"></pre>
  </article>
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-shield"/></svg></span><h3 class="card-title">Verify</h3><span class="tag live">live</span></div>
    <p class="card-desc">Plivo-managed OTP over SMS, Voice or WhatsApp — send a code, then validate it.</p>
    <div class="fields">
      <div class="row-inline"><input id="vf_num" class="input" placeholder="+919999999999">
        <select id="vf_ch" class="input" style="max-width:130px"><option value="sms">SMS</option><option value="voice">Voice</option><option value="whatsapp">WhatsApp</option></select></div>
      <div class="row-inline"><input id="vf_otp" class="input" placeholder="enter the code you received"><span id="vf_sess_ind" style="font-size:11.5px;color:var(--text-faint);align-self:center;white-space:nowrap;">no session yet</span></div>
    </div>
    <div class="actions"><button class="btn btn-primary" data-h="verifySend">Send OTP</button>
      <button class="btn btn-secondary" data-h="verifyCheck">Validate</button>
      <button class="btn btn-ghost" data-h="verifyList">List sessions</button></div>
    <pre id="vf_resp" class="resp"></pre>
  </article>
 </div>
</section>

<!-- ===== Privacy ===== -->
<section id="s2" class="section">
 <div class="sec-head"><h2>Privacy</h2><p>Mask real numbers in marketplaces like Uber &amp; Swiggy — two parties talk, neither sees the other's number.</p></div>
 <div class="grid">
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-eyeoff"/></svg></span><h3 class="card-title">Number Masking</h3><span class="tag inbound">inbound</span></div>
    <p class="card-desc">Connect a customer and an agent through your Plivo number; both see only the platform number.</p>
    <div class="note">Set your Plivo number's <b>Answer URL</b> to<br><code>__NGROK_BASE__/masking/handle_masked_incoming</code></div>
    <div class="actions"><button class="btn btn-secondary" data-h="maskMap">Show routing map</button></div>
    <pre id="mask_resp" class="resp"></pre>
  </article>
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-lock"/></svg></span><h3 class="card-title">PIN Masking</h3><span class="tag inbound">inbound</span></div>
    <p class="card-desc">Masked bridging gated by a 4-digit PIN (1234) — only an authenticated caller gets connected.</p>
    <div class="note">Answer URL<br><code>__NGROK_BASE__/masking-pin/handle_incoming</code></div>
    <div class="actions"><button class="btn btn-secondary" data-h="mpMap">Show routing map</button></div>
    <pre id="mp_resp" class="resp"></pre>
  </article>
 </div>
</section>

<!-- ===== Multi-party ===== -->
<section id="s3" class="section">
 <div class="sec-head"><h2>Multi-party</h2><p>Put three or more people on one call — with an optional silent coach.</p></div>
 <div class="grid">
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-users"/></svg></span><h3 class="card-title">Conference</h3><span class="tag inbound">inbound + control</span></div>
    <p class="card-desc">A dial-in room everyone shares. List, mute, kick participants or end the room live.</p>
    <div class="note">Answer URL<br><code>__NGROK_BASE__/conference/join_conference</code></div>
    <div class="actions"><button class="btn btn-primary" data-h="confList" data-arg="conference">Participants</button>
      <button class="btn btn-danger" data-h="confEnd" data-arg="conference">End room</button></div>
    <div id="conference_members" class="members"></div>
    <pre id="conference_resp" class="resp"></pre>
  </article>
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-lock"/></svg></span><h3 class="card-title">PIN Conference</h3><span class="tag inbound">inbound + control</span></div>
    <p class="card-desc">Same shared room, gated by PIN 1234 before a caller is admitted.</p>
    <div class="note">Answer URL<br><code>__NGROK_BASE__/conference-pin/join_conference</code></div>
    <div class="actions"><button class="btn btn-primary" data-h="confList" data-arg="conference-pin">Participants</button>
      <button class="btn btn-danger" data-h="confEnd" data-arg="conference-pin">End room</button></div>
    <div id="conference-pin_members" class="members"></div>
    <pre id="conference-pin_resp" class="resp"></pre>
  </article>
  <article class="card wide">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-headphones"/></svg></span><h3 class="card-title">Multiparty (coach mode)</h3><span class="tag live">live</span></div>
    <p class="card-desc">Outbound multi-party call with roles — <code>agent</code>, <code>customer</code>, and a <code>supervisor</code> who can coach silently.</p>
    <div class="fields">
      <input id="mpc_name" class="input" placeholder="friendly name e.g. deal-42">
      <div class="row2" style="grid-template-columns:1fr 1fr 1fr">
        <div class="row-inline"><input id="mpc_n1" class="input" placeholder="+91… number 1"><input id="mpc_r1" class="input" placeholder="role" value="agent" style="max-width:110px"></div>
        <div class="row-inline"><input id="mpc_n2" class="input" placeholder="+91… number 2"><input id="mpc_r2" class="input" placeholder="role" value="customer" style="max-width:110px"></div>
        <div class="row-inline"><input id="mpc_n3" class="input" placeholder="+91… number 3 (opt)"><input id="mpc_r3" class="input" placeholder="role" value="supervisor" style="max-width:110px"></div>
      </div>
    </div>
    <div class="actions"><button class="btn btn-primary" data-h="mpcStart">Start MPC</button>
      <button class="btn btn-secondary" data-h="mpcList">List MPCs</button>
      <button class="btn btn-secondary" data-h="mpcGet">Get by name</button>
      <button class="btn btn-danger" data-h="mpcStop">Stop by name</button></div>
    <pre id="mpc_resp" class="resp"></pre>
  </article>
 </div>
</section>

<!-- ===== Engagement ===== -->
<section id="s4" class="section">
 <div class="sec-head"><h2>Engagement</h2><p>Reach customers proactively — alerts, notifications, click-to-call &amp; SMS.</p></div>
 <div class="grid">
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-bell"/></svg></span><h3 class="card-title">Voice Alert</h3><span class="tag live">live</span></div>
    <p class="card-desc">Call a number and speak a one-off, time-critical alert.</p>
    <div class="fields"><input id="al_num" class="input" placeholder="+919999999999"><input id="al_msg" class="input" placeholder="Your server is down"></div>
    <div class="actions"><button class="btn btn-primary" data-h="alertSend">Send Alert</button></div>
    <pre id="al_resp" class="resp"></pre>
  </article>
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-megaphone"/></svg></span><h3 class="card-title">Voice Notification</h3><span class="tag live">live</span></div>
    <p class="card-desc">Templated voice calls to many numbers. Uses <code>{name}</code> — one value applied to all here.</p>
    <div class="fields"><input id="nt_nums" class="input" placeholder="+91…, +91…  (comma separated)">
      <input id="nt_tpl" class="input" placeholder="Hello {name}, your order shipped" value="Hello {name}, your order shipped">
      <input id="nt_name" class="input" placeholder="name value e.g. Ashvith"></div>
    <div class="actions"><button class="btn btn-primary" data-h="notifSend">Send Notifications</button></div>
    <pre id="nt_resp" class="resp"></pre>
  </article>
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-click"/></svg></span><h3 class="card-title">Click2Call</h3><span class="tag live">live</span></div>
    <p class="card-desc">A button that places a call and greets the callee by name — the classic callback widget.</p>
    <div class="fields"><input id="c2c_num" class="input" placeholder="+919999999999"><input id="c2c_name" class="input" placeholder="Ashvith"></div>
    <div class="actions"><button class="btn btn-primary" data-h="c2cCall">Call Now</button></div>
    <pre id="c2c_resp" class="resp"></pre>
  </article>
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-message"/></svg></span><h3 class="card-title">SMS</h3><span class="tag live">live</span></div>
    <p class="card-desc">Send single or bulk SMS via the US org (reaches India without DLT).</p>
    <div class="fields"><input id="sms_num" class="input" placeholder="+919999999999  (single)">
      <input id="sms_bulk" class="input" placeholder="+91…, +1…, +44…  (bulk)">
      <input id="sms_msg" class="input" placeholder="message text"></div>
    <div class="actions"><button class="btn btn-primary" data-h="smsSend">Send</button>
      <button class="btn btn-secondary" data-h="smsBulk">Send bulk</button>
      <button class="btn btn-ghost" data-h="smsList">List recent</button></div>
    <pre id="sms_resp" class="resp"></pre>
  </article>
 </div>
</section>

<!-- ===== Recording & Intelligence ===== -->
<section id="s5" class="section">
 <div class="sec-head"><h2>Recording &amp; Intelligence</h2><p>Capture and auto-transcribe every conversation.</p></div>
 <div class="grid">
  <article class="card wide">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-mic"/></svg></span><h3 class="card-title">Call Recording + Transcription</h3><span class="tag inbound">inbound</span></div>
    <p class="card-desc">A voicemail prompt records the caller and auto-transcribes it; recordings and transcripts are stored together.</p>
    <div class="note">Set your Plivo number's <b>Answer URL</b> to<br><code>__NGROK_BASE__/recording/voicemail</code> — call in, leave a message, press #.</div>
    <div class="fields"><input id="rec_uuid" class="input" placeholder="call_uuid (for single lookup)"></div>
    <div class="actions"><button class="btn btn-primary" data-h="recList">List recordings</button>
      <button class="btn btn-secondary" data-h="recGet">Get by call_uuid</button></div>
    <pre id="rec_resp" class="resp"></pre>
  </article>
 </div>
</section>

<!-- ===== Infrastructure ===== -->
<section id="s6" class="section">
 <div class="sec-head"><h2>Infrastructure</h2><p>See what's live and put a phone in the browser.</p></div>
 <div class="grid">
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-activity"/></svg></span><h3 class="card-title">Call Status</h3><span class="tag live">live</span></div>
    <p class="card-desc">Inspect live calls, recent CDRs, and single-call detail.</p>
    <div class="fields"><input id="st_uuid" class="input" placeholder="call_uuid (for single lookup)"></div>
    <div class="actions"><button class="btn btn-primary" data-h="stLive">Live calls</button>
      <button class="btn btn-secondary" data-h="stCalls">Recent calls</button>
      <button class="btn btn-ghost" data-h="stCall">Get by call_uuid</button></div>
    <pre id="st_resp" class="resp"></pre>
  </article>
  <article class="card">
    <div class="card-head"><span class="card-ico"><svg class="icon"><use href="#i-monitor"/></svg></span><h3 class="card-title">Softphone (WebRTC)</h3><span class="tag live">live</span></div>
    <p class="card-desc">A browser softphone built on the Plivo Browser SDK — opens as its own page (needs mic permission).</p>
    <div class="note">Endpoint Application Answer URL<br><code>__NGROK_BASE__/softphone/softphone_answer</code></div>
    <div class="actions"><a class="btn btn-primary" href="/softphone/" target="_blank" rel="noopener">Open Softphone ↗</a></div>
  </article>
 </div>
</section>

</main></div>

<script>
// ---- rendering helpers (visual only; fetch calls unchanged) ----
function esc(s){return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}
function hl(json){return esc(json).replace(/("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false)\b|\bnull\b|-?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?)/g,function(m){
  var cls="j-num";
  if(/^"/.test(m)){cls=/:$/.test(m)?"j-key":"j-str";}
  else if(/true|false/.test(m)){cls="j-bool";}
  else if(/null/.test(m)){cls="j-null";}
  return '<span class="'+cls+'">'+m+'</span>';});}

async function api(method,path,body,respId,btn){
  const el=document.getElementById(respId);
  el.classList.remove("ok","err","collapsed");el.classList.add("show");
  el.innerHTML='<span class="resp-status">…</span>';
  el.classList.remove("fade");void el.offsetWidth;el.classList.add("fade");
  if(btn)btn.classList.add("is-loading");
  try{
    const opts={method,headers:{}};
    if(body!==null&&body!==undefined){opts.headers["Content-Type"]="application/json";opts.body=JSON.stringify(body);}
    const res=await fetch(path,opts);const text=await res.text();let out,isJson=false,parsed=null;
    try{parsed=JSON.parse(text);out=JSON.stringify(parsed,null,2);isJson=true;}catch(e){out=text;}
    el.classList.add(res.ok?"ok":"err");
    el.innerHTML='<span class="resp-status">HTTP '+res.status+'</span>\n'+(isJson?hl(out):esc(out));
    el.classList.remove("fade");void el.offsetWidth;el.classList.add("fade");
    return isJson?parsed:null;
  }catch(e){el.classList.add("err");el.innerHTML='<span class="resp-status">Error</span>\n'+esc(String(e));return null;}
  finally{if(btn)btn.classList.remove("is-loading");}
}
function val(id){const e=document.getElementById(id);return e?e.value.trim():"";}
// Render conference participants as rows with inline mute/unmute/kick buttons.
function renderMembers(p,data){
  const box=document.getElementById(p+"_members");if(!box)return;
  const members=(data&&Array.isArray(data.members))?data.members:[];
  if(!members.length){box.innerHTML='<div class="mrow-empty">No active participants.</div>';return;}
  box.innerHTML=members.map(function(m){
    const mid=esc(String(m.member_id==null?"":m.member_id));
    const name=esc(String(m.caller_name||m.from||m.to||"unknown"));
    const muted=(m.muted===true||m.muted==="true");
    return '<div class="mrow"><span class="mrow-name">#'+mid+' · '+name+(muted?' <span class="mrow-badge">muted</span>':'')+'</span>'+
      '<span class="mrow-acts">'+
      '<button class="btn btn-secondary btn-xs" data-cf-act="mute" data-cf-p="'+p+'" data-cf-mid="'+mid+'">Mute</button>'+
      '<button class="btn btn-secondary btn-xs" data-cf-act="unmute" data-cf-p="'+p+'" data-cf-mid="'+mid+'">Unmute</button>'+
      '<button class="btn btn-danger btn-xs" data-cf-act="kick" data-cf-p="'+p+'" data-cf-mid="'+mid+'">Kick</button>'+
      '</span></div>';
  }).join("");
}
// Per-member row actions: act on that member_id, then refresh the roster.
document.addEventListener("click",(e)=>{const t=e.target.closest("[data-cf-act]");if(!t)return;
  const p=t.dataset.cfP,mid=t.dataset.cfMid,act=t.dataset.cfAct;
  const spec={mute:["POST","/"+p+"/mute/"+mid],unmute:["POST","/"+p+"/unmute/"+mid],kick:["DELETE","/"+p+"/participants/"+mid]}[act];
  if(!spec)return;
  api(spec[0],spec[1],null,p+"_resp",t).then(()=>api("GET","/"+p+"/participants",null,p+"_resp").then(d=>renderMembers(p,d)));
});
function splitList(s){return s.split(",").map(x=>x.trim()).filter(Boolean);}

// --- feature handlers (endpoints & fetch payloads unchanged) ---
let verifySession=null;  // captured from Send OTP, reused by Validate
const H={
 otpDispatch:(b)=>api("POST","/otp/dispatch_otp",{to_number:val("otp_num")},"otp_resp",b),
 verifySend:(b)=>api("POST","/verify/send_otp",{to_number:val("vf_num"),channel:val("vf_ch")},"vf_resp",b)
   .then(r=>{if(r&&r.session_uuid){verifySession=r.session_uuid;const ind=document.getElementById("vf_sess_ind");
     if(ind){ind.textContent="session ✓ "+r.session_uuid.slice(0,8)+"…";ind.style.color="var(--success)";}}}),
 verifyCheck:(b)=>{if(!verifySession){const el=document.getElementById("vf_resp");
     el.classList.remove("ok");el.classList.add("show","err");
     el.innerHTML='<span class="resp-status">No session</span>\nSend OTP first, then enter the code.';return;}
   api("POST","/verify/verify_otp",{session_uuid:verifySession,otp:val("vf_otp")},"vf_resp",b);},
 verifyList:(b)=>api("GET","/verify/sessions",null,"vf_resp",b),
 maskMap:(b)=>api("GET","/masking/map",null,"mask_resp",b),
 mpMap:(b)=>api("GET","/masking-pin/map",null,"mp_resp",b),
 confList:(p,b)=>api("GET","/"+p+"/participants",null,p+"_resp",b).then(d=>renderMembers(p,d)),
 confEnd:(p,b)=>api("DELETE","/"+p+"/conference",null,p+"_resp",b).then(()=>renderMembers(p,null)),
 mpcStart:(b)=>{const parts=[];
   if(val("mpc_n1"))parts.push({number:val("mpc_n1"),role:val("mpc_r1")});
   if(val("mpc_n2"))parts.push({number:val("mpc_n2"),role:val("mpc_r2")});
   if(val("mpc_n3"))parts.push({number:val("mpc_n3"),role:val("mpc_r3")});
   api("POST","/mpc/start_mpc",{name:val("mpc_name"),participants:parts},"mpc_resp",b);},
 mpcList:(b)=>api("GET","/mpc/mpcs",null,"mpc_resp",b),
 mpcGet:(b)=>api("GET","/mpc/mpc/"+encodeURIComponent(val("mpc_name")),null,"mpc_resp",b),
 mpcStop:(b)=>api("DELETE","/mpc/mpc/"+encodeURIComponent(val("mpc_name")),null,"mpc_resp",b),
 alertSend:(b)=>api("POST","/alert/send_alert",{to_number:val("al_num"),message:val("al_msg")},"al_resp",b),
 notifSend:(b)=>api("POST","/notification/send_notification",
   {to_numbers:splitList(val("nt_nums")),template:val("nt_tpl"),
    variables_list:splitList(val("nt_nums")).map(()=>({name:val("nt_name")}))},"nt_resp",b),
 c2cCall:(b)=>api("POST","/click2call/call",{to_number:val("c2c_num"),caller_name:val("c2c_name")},"c2c_resp",b),
 smsSend:(b)=>api("POST","/sms/send_sms",{to_number:val("sms_num"),message:val("sms_msg")},"sms_resp",b),
 smsBulk:(b)=>api("POST","/sms/send_sms_bulk",{to_numbers:splitList(val("sms_bulk")),message:val("sms_msg")},"sms_resp",b),
 smsList:(b)=>api("GET","/sms/messages",null,"sms_resp",b),
 recList:(b)=>api("GET","/recording/recordings",null,"rec_resp",b),
 recGet:(b)=>api("GET","/recording/recording/"+encodeURIComponent(val("rec_uuid")),null,"rec_resp",b),
 stLive:(b)=>api("GET","/status/live_calls",null,"st_resp",b),
 stCalls:(b)=>api("GET","/status/calls?limit=10",null,"st_resp",b),
 stCall:(b)=>api("GET","/status/call/"+encodeURIComponent(val("st_uuid")),null,"st_resp",b),
};
document.addEventListener("click",(e)=>{const t=e.target.closest("[data-h]");if(!t)return;
  const fn=H[t.dataset.h];if(fn)fn.length>=2?fn(t.dataset.arg,t):fn(t);});

// collapse/expand a response by clicking it
document.addEventListener("click",(e)=>{const r=e.target.closest(".resp");
  if(r&&r.classList.contains("show"))r.classList.toggle("collapsed");});

// scrollspy: highlight the sidebar item for the section in view
const navLinks=[].slice.call(document.querySelectorAll(".nav-link"));
const spy=new IntersectionObserver((entries)=>{entries.forEach((en)=>{if(en.isIntersecting){
  const id="#"+en.target.id;navLinks.forEach(l=>l.classList.toggle("active",l.getAttribute("href")===id));}});},
  {rootMargin:"-45% 0px -50% 0px",threshold:0});
navLinks.forEach(l=>{const s=document.querySelector(l.getAttribute("href"));if(s)spy.observe(s);});
</script>
</body></html>
"""


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
