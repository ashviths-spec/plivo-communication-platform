# Plivo Browser Softphone
#
# A WebRTC softphone that runs entirely in the browser using the Plivo Browser
# SDK. The Flask backend mints a Plivo Endpoint (a SIP-registerable identity);
# the browser logs into that endpoint over WebRTC and can place/hang-up calls
# with no desk phone, no dialer app, and no phone number on the client side.
#
# How to test locally:
#   python app.py            # listens on :5016
#   open http://localhost:5016/ in a browser (mic permission required)
#
#   In the page:
#     1. Click "Register"  -> backend creates a Plivo Endpoint and the browser
#                             logs in with those credentials.
#     2. Enter an E.164 number (e.g. +14155552671) and click "Call".
#     3. Click "Hang Up" to end the call.
#
# Mint an endpoint directly (what the "Register" button calls):
#   curl http://localhost:5016/endpoint

import os
import secrets

from dotenv import load_dotenv
from flask import Flask, jsonify, request, Response
import plivo

# Load the shared .env from the repo root (one level up from softphone/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

# Name of the Plivo Application the softphone endpoint uses. We create it once
# and reuse it on subsequent registrations.
SOFTPHONE_APP_NAME = "softphone-outbound"

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)


def _base_url():
    """Public https base for callbacks. NGROK_HOST may or may not include scheme."""
    host = NGROK_HOST
    if host.startswith(("http://", "https://")):
        return host
    return "https://" + host


def _get_or_create_softphone_app():
    """Return the app_id of the softphone Application, creating it if missing.

    An endpoint needs an Application attached so Plivo knows how to handle its
    outbound calls; without one, calls are rejected ("Busy"). The Application's
    Answer URL points at /softphone_answer, which bridges the call to a real
    phone number.
    """
    answer_url = _base_url() + "/softphone_answer"

    # Reuse an existing app with the same name if we've created one before.
    existing = plivo_client.applications.list(app_name=SOFTPHONE_APP_NAME)
    objects = getattr(existing, "objects", None)
    if objects is None and isinstance(existing, dict):
        objects = existing.get("objects", [])
    for obj in objects or []:
        raw = _serialize(obj)
        app_id = raw.get("app_id") if isinstance(raw, dict) else None
        if app_id:
            app.logger.info("Reusing softphone Application %s", app_id)
            return app_id

    # None found — create it.
    resp = plivo_client.applications.create(
        app_name=SOFTPHONE_APP_NAME,
        answer_url=answer_url,
        answer_method="POST",
    )
    raw = _serialize(resp)
    app_id = raw.get("app_id") if isinstance(raw, dict) else None
    app.logger.info("Created softphone Application %s (answer_url=%s)", app_id, answer_url)
    return app_id


@app.route("/endpoint", methods=["GET"])
def endpoint():
    """Create a Plivo Endpoint and return its SIP credentials for the browser.

    Each click mints a fresh throwaway endpoint (username/password) that the
    Browser SDK logs into. In production you'd map endpoints to real users and
    reuse them rather than creating one per registration.
    """
    # Plivo endpoint usernames must be alphanumeric only (no dashes/underscores),
    # and token_hex yields lowercase hex, so this stays within [a-z0-9].
    username = "softphone" + secrets.token_hex(4)
    # Passwords have no such restriction, but keep it alphanumeric too to avoid
    # any URL/SIP-escaping surprises when the browser logs in.
    password = secrets.token_hex(12)

    # Attach an Application so Plivo knows how to route the endpoint's outbound
    # calls; without it the call is rejected with "Busy".
    app_id = _get_or_create_softphone_app()

    resp = plivo_client.endpoints.create(
        username=username,
        password=password,
        alias="softphone",
        app_id=app_id,
    )
    # Read fields the SAME way /endpoint_debug does (via _serialize, which reads
    # vars(resp)) — resp.get("username") does NOT surface the field and was
    # falling back to the short sent-username.
    raw = _serialize(resp)
    endpoint_id = raw.get("endpoint_id") if isinstance(raw, dict) else None

    # Plivo appends random digits to the username on create (we send
    # "softphone869f3f8b" but the real endpoint is "softphone869f3f8b2299...").
    # The browser must log in with the ACTUAL full username from the response, not
    # the one we sent, or SIP registration fails.
    actual_username = (raw.get("username") if isinstance(raw, dict) else None) or username
    app.logger.info(
        "Created endpoint (%s): sent_username=%s actual_username=%s",
        endpoint_id, username, actual_username,
    )

    # Return the ACTUAL username from Plivo + the password WE sent (Plivo never
    # echoes the password back). The browser SDK's .login() takes the bare
    # username (it appends "@phone.plivo.com" internally).
    app.logger.info(
        "Endpoint creds ready: username=%s password_present=%s password_len=%d",
        actual_username,
        bool(password),
        len(password or ""),
    )
    return jsonify({"username": actual_username, "password": password}), 200


def _serialize(obj):
    """Turn a Plivo SDK ResponseObject into a plain, JSON-serializable dict."""
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "__dict__"):
        return {
            k: v
            for k, v in vars(obj).items()
            if not k.startswith("_") and k != "client"
        }
    return str(obj)


@app.route("/endpoint_debug", methods=["GET"])
def endpoint_debug():
    """Debug: create an endpoint and return the RAW create() response fields so we
    can see exactly what Plivo sends back (notably whether password is present)."""
    username = "softphone" + secrets.token_hex(4)
    password = secrets.token_hex(12)

    resp = plivo_client.endpoints.create(
        username=username,
        password=password,
        alias="softphone",
    )
    raw = _serialize(resp)
    app.logger.info("endpoint_debug raw create() response: %s", raw)
    return jsonify(
        {
            "sent": {"username": username, "password": password, "alias": "softphone"},
            "raw_create_response": raw,
            "note": (
                "The 'password' field almost certainly does NOT appear in "
                "raw_create_response — Plivo never returns it. Use the value we "
                "sent. SDK .login() wants the bare username (no @phone.plivo.com)."
            ),
        }
    ), 200


def _xml_escape(text):
    """Escape characters that would break the Plivo XML response."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


@app.route("/softphone_answer", methods=["GET", "POST"])
def softphone_answer():
    """Answer URL for the softphone Application: bridge the browser call to the
    real phone number the user dialed.

    Plivo posts the dialed destination as `To`; we also accept a custom
    `to_number` param as a fallback.
    """
    to_number = (
        request.values.get("To")
        or request.values.get("to_number")
        or ""
    ).strip()
    app.logger.info("softphone_answer: dialing %s", to_number)

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Dial callerId="{caller_id}">'
        "<Number>{to_number}</Number>"
        "</Dial>"
        "</Response>"
    ).format(
        caller_id=_xml_escape(PLIVO_FROM_NUMBER),
        to_number=_xml_escape(to_number),
    )
    return Response(xml, mimetype="application/xml")


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Plivo Softphone</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <!-- Correct SDK filename is plivo.min.js. The old plivobrowsersdk.min.js path
       returns a 403/404, leaving window.Plivo undefined ("not a constructor"). -->
  <script src="https://cdn.plivo.com/sdk/browser/v2/plivo.min.js"></script>
</head>
<body class="bg-light">
  <div class="container" style="max-width: 480px;">
    <div class="card shadow-sm mt-5">
      <div class="card-body p-4">
        <h3 class="card-title mb-1">Plivo Softphone</h3>
        <p class="text-muted small mb-4">A WebRTC softphone in your browser.</p>

        <div class="mb-3">
          <label for="number" class="form-label">Destination number (E.164)</label>
          <input type="text" class="form-control" id="number" placeholder="+14155552671">
        </div>

        <div class="d-flex gap-2 mb-4">
          <button id="registerBtn" class="btn btn-secondary flex-fill">Register</button>
          <button id="callBtn" class="btn btn-primary flex-fill" disabled>Call</button>
          <button id="hangupBtn" class="btn btn-danger flex-fill" disabled>Hang Up</button>
        </div>

        <div class="mb-2">
          <span class="text-muted small">Endpoint:</span>
          <span id="endpointState" class="badge bg-secondary">not registered</span>
        </div>
        <div class="mb-2">
          <span class="text-muted small">Call:</span>
          <span id="callState" class="badge bg-secondary">idle</span>
        </div>
        <div id="log" class="mt-3 small text-muted" style="white-space: pre-wrap;"></div>
      </div>
    </div>
  </div>

  <script>
    const registerBtn = document.getElementById("registerBtn");
    const callBtn = document.getElementById("callBtn");
    const hangupBtn = document.getElementById("hangupBtn");
    const endpointState = document.getElementById("endpointState");
    const callState = document.getElementById("callState");
    const logEl = document.getElementById("log");

    function log(msg) {
      logEl.textContent = "[" + new Date().toLocaleTimeString() + "] " + msg + "\\n" + logEl.textContent;
    }
    function setEndpoint(text, cls) {
      endpointState.textContent = text;
      endpointState.className = "badge " + cls;
    }
    function setCall(text, cls) {
      callState.textContent = text;
      callState.className = "badge " + cls;
    }

    // The Browser SDK's global export shape has varied across builds/versions:
    // it may be the constructor itself (window.Plivo), a namespaced class
    // (window.Plivo.Plivo / window.Plivo.PlivoWebSDK), an ES-module default
    // (window.Plivo.default), or a factory (window.Plivo.getInstance()). Inspect
    // the actual structure before constructing so we don't assume one pattern.
    function resolvePlivo(options) {
      const P = window.Plivo;
      if (!P) {
        throw new Error("Plivo SDK failed to load (window.Plivo is undefined). " +
          "Check the CDN <script> URL.");
      }
      // Log what we actually got, so the shape is visible in devtools.
      console.log("window.Plivo typeof:", typeof P,
        "keys:", (typeof P === "object" ? Object.keys(P) : "(callable)"));

      // 1) window.Plivo is itself the constructor  -> new window.Plivo(opts)
      if (typeof P === "function") return new P(options);
      // 2) namespaced constructors
      if (typeof P.PlivoWebSDK === "function") return new P.PlivoWebSDK(options);
      if (typeof P.Plivo === "function") return new P.Plivo(options);
      // 3) ES-module default export
      if (P.default && typeof P.default === "function") return new P.default(options);
      // 4) factory pattern
      if (typeof P.getInstance === "function") return P.getInstance(options);
      throw new Error("Could not find a Plivo constructor on window.Plivo. " +
        "Keys: " + Object.keys(P).join(", "));
    }

    // Initialize the Plivo Browser SDK.
    const options = { debug: "DEBUG", permOnClick: true, enableTracking: true, closeProtection: true };
    let plivoWebSdk;
    try {
      plivoWebSdk = resolvePlivo(options);
      log("Plivo SDK initialized.");
    } catch (err) {
      log("SDK init error: " + err.message);
      setEndpoint("SDK error", "bg-danger");
      registerBtn.disabled = true;
      throw err;
    }

    // A freshly created endpoint takes a few seconds before SIP registration
    // succeeds, so the first login() can fail with "Authentication Error". Retry
    // login up to MAX_LOGIN_ATTEMPTS times with LOGIN_RETRY_DELAY_MS between tries.
    const MAX_LOGIN_ATTEMPTS = 3;
    const LOGIN_RETRY_DELAY_MS = 2000;
    let currentCreds = null;
    let loginAttempts = 0;

    function attemptLogin(creds) {
      currentCreds = creds;
      loginAttempts += 1;
      setEndpoint("logging in (attempt " + loginAttempts + "/" + MAX_LOGIN_ATTEMPTS + ")...",
        "bg-warning text-dark");
      log("Login attempt " + loginAttempts + " of " + MAX_LOGIN_ATTEMPTS + "...");
      plivoWebSdk.client.login(creds.username, creds.password);
    }

    plivoWebSdk.client.on("onLogin", () => {
      loginAttempts = 0;  // reset so a later re-register starts fresh
      setEndpoint("registered", "bg-success");
      log("Logged in to endpoint.");
      callBtn.disabled = false;
      registerBtn.disabled = false;
    });
    plivoWebSdk.client.on("onLoginFailed", (err) => {
      log("Login failed: " + err);
      if (currentCreds && loginAttempts < MAX_LOGIN_ATTEMPTS) {
        setEndpoint("retrying in " + (LOGIN_RETRY_DELAY_MS / 1000) + "s...",
          "bg-warning text-dark");
        log("Endpoint may still be registering; retrying in " +
          (LOGIN_RETRY_DELAY_MS / 1000) + "s.");
        setTimeout(() => attemptLogin(currentCreds), LOGIN_RETRY_DELAY_MS);
      } else {
        setEndpoint("login failed", "bg-danger");
        log("Giving up after " + loginAttempts + " attempts.");
        registerBtn.disabled = false;
      }
    });
    plivoWebSdk.client.on("onCalling", () => { setCall("calling", "bg-warning text-dark"); });
    plivoWebSdk.client.on("onCallRemoteRinging", () => { setCall("ringing", "bg-warning text-dark"); });
    plivoWebSdk.client.on("onCallAnswered", () => {
      setCall("in call", "bg-success");
      hangupBtn.disabled = false;
    });
    plivoWebSdk.client.on("onCallTerminated", () => {
      setCall("idle", "bg-secondary");
      hangupBtn.disabled = true;
      log("Call ended.");
    });
    plivoWebSdk.client.on("onCallFailed", (err) => {
      setCall("failed", "bg-danger");
      hangupBtn.disabled = true;
      log("Call failed: " + err);
    });

    // Register: ask the backend for endpoint creds, then log in.
    registerBtn.addEventListener("click", async () => {
      registerBtn.disabled = true;
      setEndpoint("registering...", "bg-warning text-dark");
      try {
        const res = await fetch("/endpoint");
        const creds = await res.json();
        if (!res.ok) throw new Error(creds.error || "failed to create endpoint");
        log("Got endpoint " + creds.username + "; logging in...");
        loginAttempts = 0;  // fresh registration -> reset the retry counter
        attemptLogin(creds);
      } catch (err) {
        setEndpoint("error", "bg-danger");
        log("Register error: " + err);
        registerBtn.disabled = false;
      }
    });

    // Call the entered number.
    callBtn.addEventListener("click", () => {
      const number = document.getElementById("number").value.trim();
      if (!number) { log("Enter a destination number first."); return; }
      log("Calling " + number + "...");
      plivoWebSdk.client.call(number);
    });

    // Hang up the current call.
    hangupBtn.addEventListener("click", () => {
      plivoWebSdk.client.hangup();
      log("Hangup requested.");
    });
  </script>
</body>
</html>"""


@app.route("/", methods=["GET"])
def index():
    """Serve the softphone page."""
    return Response(PAGE, mimetype="text/html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5016, debug=True)
