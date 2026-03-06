"""OAuth2 authentication for Spotify Web API."""

import os
import webbrowser
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler

from dotenv import load_dotenv

load_dotenv()

SCOPES = "user-library-read user-top-read playlist-read-private playlist-read-collaborative user-read-recently-played"

_auth_code = None


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global _auth_code
        query = urllib.parse.urlparse(self.path).query
        params = urllib.parse.parse_qs(query)

        if "code" in params:
            _auth_code = params["code"][0]
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(
                b"<html><body><h1>Success! You can close this window and return to your terminal.</h1></body></html>"
            )
        else:
            self.send_response(400)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(
                b"<html><body><h1>Error: No authorization code received</h1></body></html>"
            )

    def log_message(self, format, *args):
        pass


def get_access_token():
    """Run OAuth2 authorization flow and return an access token."""
    global _auth_code
    _auth_code = None

    client_id = os.environ["SPOTIFY_CLIENT_ID"]
    client_secret = os.environ["SPOTIFY_CLIENT_SECRET"]
    redirect_uri = os.environ.get("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8888/callback")

    auth_url = (
        "https://accounts.spotify.com/authorize"
        f"?client_id={client_id}"
        "&response_type=code"
        f"&redirect_uri={urllib.parse.quote(redirect_uri, safe='')}"
        f"&scope={urllib.parse.quote(SCOPES)}"
        "&show_dialog=true"
    )

    print("Opening browser for Spotify authorization...")
    webbrowser.open(auth_url)

    parsed = urllib.parse.urlparse(redirect_uri)
    port = parsed.port or 8888

    server = HTTPServer(("localhost", port), _CallbackHandler)
    print("Waiting for authorization...")
    server.handle_request()

    if not _auth_code:
        raise RuntimeError("No authorization code received")

    import requests

    token_resp = requests.post(
        "https://accounts.spotify.com/api/token",
        data={
            "grant_type": "authorization_code",
            "code": _auth_code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
        },
    )
    token_resp.raise_for_status()
    token_json = token_resp.json()
    print(f"  Granted scopes: {token_json.get('scope', '(none)')}")
    return token_json["access_token"]
