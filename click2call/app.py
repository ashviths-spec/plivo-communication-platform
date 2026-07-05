# Plivo Click2Call
#
# A browser page with a "Call Now" button. Enter the number to reach and a
# caller name, click the button, and Plivo places an outbound call from your
# Plivo number. When the callee answers, they hear a short spoken greeting.
#
# How to test locally:
#   (a) Start Flask + ngrok:
#         python app.py            # listens on :5011
#         ngrok http 5011
#   (b) Put the ngrok host in the repo-root .env as NGROK_HOST, e.g.
#         NGROK_HOST=abcd-1234.ngrok-free.app
#       (the Answer URL Plivo fetches must be publicly reachable).
#   (c) Open http://localhost:5011/ in a browser, fill in the number +
#       caller name, and click "Call Now".
#
# Or trigger a call straight from the command line:
#   curl -X POST http://localhost:5011/call \
#     -H "Content-Type: application/json" \
#     -d '{"to_number":"+918185075097","caller_name":"Ashvith"}'

import os
from urllib.parse import quote

from dotenv import load_dotenv
from flask import Flask, jsonify, request, Response
import plivo

# Load the shared .env from the repo root (one level up from click2call/).
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

PLIVO_AUTH_ID = os.environ["PLIVO_AUTH_ID"]
PLIVO_AUTH_TOKEN = os.environ["PLIVO_AUTH_TOKEN"]
PLIVO_FROM_NUMBER = os.environ["PLIVO_FROM_NUMBER"]
NGROK_HOST = os.environ["NGROK_HOST"].rstrip("/")  # e.g. "abcd-1234.ngrok-free.app"

app = Flask(__name__)
plivo_client = plivo.RestClient(PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN)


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


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Click2Call</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body class="bg-light">
  <div class="container" style="max-width: 480px;">
    <div class="card shadow-sm mt-5">
      <div class="card-body p-4">
        <h3 class="card-title mb-1">Click2Call</h3>
        <p class="text-muted small mb-4">Enter a number and place a call in one click.</p>
        <div class="mb-3">
          <label for="to_number" class="form-label">Number to call</label>
          <input type="text" class="form-control" id="to_number" placeholder="+918185075097">
        </div>
        <div class="mb-3">
          <label for="caller_name" class="form-label">Caller name</label>
          <input type="text" class="form-control" id="caller_name" placeholder="Ashvith">
        </div>
        <button id="callBtn" class="btn btn-primary w-100">Call Now</button>
        <div id="result" class="mt-3"></div>
      </div>
    </div>
  </div>

  <script>
    const btn = document.getElementById("callBtn");
    const result = document.getElementById("result");

    btn.addEventListener("click", async () => {
      const to_number = document.getElementById("to_number").value.trim();
      const caller_name = document.getElementById("caller_name").value.trim();

      result.innerHTML = "";
      btn.disabled = true;
      btn.textContent = "Calling…";

      try {
        const res = await fetch("/call", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ to_number, caller_name }),
        });
        const data = await res.json();
        const ok = res.ok;
        result.innerHTML =
          '<div class="alert ' + (ok ? "alert-success" : "alert-danger") + ' mb-0">' +
          '<pre class="mb-0" style="white-space: pre-wrap;">' +
          JSON.stringify(data, null, 2) + "</pre></div>";
      } catch (err) {
        result.innerHTML =
          '<div class="alert alert-danger mb-0">Request failed: ' + err + "</div>";
      } finally {
        btn.disabled = false;
        btn.textContent = "Call Now";
      }
    });
  </script>
</body>
</html>"""


@app.route("/", methods=["GET"])
def index():
    """Serve the Click2Call page."""
    return Response(PAGE, mimetype="text/html")


@app.route("/call", methods=["POST"])
def call():
    """Place an outbound call from PLIVO_FROM_NUMBER to the requested number."""
    data = request.get_json(silent=True) or {}
    to_number = (data.get("to_number") or "").strip()
    caller_name = (data.get("caller_name") or "there").strip()

    if not to_number:
        return jsonify({"error": "to_number is required"}), 400

    # The caller name rides along in the Answer URL so /answer can greet by name.
    answer_url = "{base}/answer?name={name}".format(
        base=_base_url(), name=quote(caller_name)
    )

    resp = plivo_client.calls.create(
        from_=PLIVO_FROM_NUMBER,
        to_=to_number,
        answer_url=answer_url,
        answer_method="GET",
    )

    # resp is a Plivo SDK ResponseObject (not JSON-serializable by Flask), so pull
    # out the request_uuid — falling back to a string of the whole resp.
    request_uuid = str(resp.get("request_uuid", resp))
    app.logger.info(
        "Click2Call to %s (caller_name=%s, request_uuid=%s)",
        to_number,
        caller_name,
        request_uuid,
    )
    return jsonify({"status": "call_initiated", "request_uuid": request_uuid}), 200


@app.route("/answer", methods=["GET", "POST"])
def answer():
    """Plivo fetches this when the callee picks up; return the spoken greeting."""
    name = request.values.get("name", "there")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        '<Speak voice="Polly.Amy">'
        "Hi {name}, this is a click to call demo. Thank you for connecting."
        "</Speak>"
        "<Hangup/>"
        "</Response>"
    ).format(name=_xml_escape(name))
    return Response(xml, mimetype="application/xml")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5011, debug=True)
