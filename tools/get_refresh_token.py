"""One-time sign-in: turns your Google client JSON into the refresh token the robot needs.

Run it in Google Colab (or any Python): it asks for the client_secret_....json file, prints a sign-in
link, and after you approve, asks you to paste the address you land on. Nothing is sent anywhere except Google.
"""
import json
import urllib.parse

import requests

SCOPES = "https://www.googleapis.com/auth/blogger https://www.googleapis.com/auth/webmasters"
REDIRECT = "http://localhost"


def main(client_json_text):
    c = json.loads(client_json_text)
    c = c.get("installed") or c.get("web")
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": REDIRECT, "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent"})
    print("\n1) Open this link, sign in as clickkernews@gmail.com and click Allow:\n")
    print(url)
    print("\n2) Your browser will then show 'This site can't be reached'. That is expected.")
    landed = input("   Copy the FULL address from the address bar and paste it here: ").strip()
    code = urllib.parse.parse_qs(urllib.parse.urlparse(landed).query).get("code", [landed])[0]
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "code": code, "client_id": c["client_id"], "client_secret": c["client_secret"],
        "redirect_uri": REDIRECT, "grant_type": "authorization_code"})
    r.raise_for_status()
    tok = r.json()
    if "refresh_token" not in tok:
        raise SystemExit("No refresh token returned. Run again; make sure you clicked Allow on every box.")
    print("\nDone. Add these three as GitHub Secrets (do not share them):\n")
    print("GOOGLE_CLIENT_ID     =", c["client_id"])
    print("GOOGLE_CLIENT_SECRET =", c["client_secret"])
    print("GOOGLE_REFRESH_TOKEN =", tok["refresh_token"])


if __name__ == "__main__":
    try:
        from google.colab import files  # type: ignore
        print("Choose your client_secret_....json file:")
        up = files.upload()
        main(next(iter(up.values())).decode())
    except ImportError:
        import sys
        main(open(sys.argv[1]).read())
