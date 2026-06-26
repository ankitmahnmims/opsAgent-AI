#!/usr/bin/env python3
"""
One-time Gmail OAuth2 authorization.

Run this once to generate the token file that the app uses to access Gmail.

Usage:
    docker compose run --rm --no-deps -p 8080:8080 app python scripts/gmail_auth.py

Steps:
    1. A URL will be printed — open it in your browser
    2. Sign in as ankit.maheshwari@jarvis.consulting and grant Gmail access
    3. You'll be redirected to localhost:8080 — authorization completes automatically
"""
import os
import sys

CREDENTIALS_PATH = "/app/credentials/gmail_credentials.json"
TOKEN_PATH = "/app/credentials/gmail_token.json"
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]


def main() -> None:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("ERROR: Required packages not installed.")
        print("Make sure the container is built with the latest pyproject.toml.")
        sys.exit(1)

    if not os.path.exists(CREDENTIALS_PATH):
        print(f"\nERROR: Credentials file not found at:\n  {CREDENTIALS_PATH}\n")
        print("Steps to fix:")
        print("  1. Go to https://console.cloud.google.com")
        print("  2. APIs & Services → Credentials → Create Credentials → OAuth 2.0 Client ID")
        print("  3. Application type: Desktop app")
        print("  4. Download JSON → rename to gmail_credentials.json")
        print(f"  5. Place at: backend/credentials/gmail_credentials.json")
        sys.exit(1)

    # Check if a valid token already exists
    if os.path.exists(TOKEN_PATH):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
            if creds.valid:
                print("Token already exists and is valid. No action needed.")
                print(f"Token location: {TOKEN_PATH}")
                return
            if creds.expired and creds.refresh_token:
                print("Token expired — refreshing automatically...")
                creds.refresh(Request())
                with open(TOKEN_PATH, "w") as f:
                    f.write(creds.to_json())
                print("Token refreshed successfully.")
                return
        except Exception as e:
            print(f"Existing token is invalid ({e}). Re-authorizing...")

    print("\n" + "=" * 60)
    print("Gmail OAuth2 Authorization for OpsPilot AI")
    print("=" * 60)
    print()
    print("A browser authorization URL will be printed below.")
    print("Open it, sign in as ankit.maheshwari@jarvis.consulting,")
    print("and grant Gmail access.")
    print("You will be redirected to localhost:8080 — this completes automatically.")
    print()

    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
    creds = flow.run_local_server(
        host="localhost",
        bind_addr="0.0.0.0",
        port=8080,
        open_browser=False,
    )

    os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
    with open(TOKEN_PATH, "w") as f:
        f.write(creds.to_json())

    print()
    print("=" * 60)
    print("Authorization complete!")
    print(f"Token saved to: {TOKEN_PATH}")
    print()
    print("Next steps:")
    print("  1. Set GMAIL_POLLING_ENABLED=true in your .env file")
    print("  2. Run: docker compose up -d")
    print("  3. Test with: curl -X POST http://localhost:8000/api/v1/gmail/poll")
    print("=" * 60)


if __name__ == "__main__":
    main()
