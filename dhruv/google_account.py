"""Read-only Google Calendar and Gmail sign-in, started from the Settings screen."""

from __future__ import annotations

import os
import secrets
from urllib.parse import urlencode

import httpx

from dhruv.briefing import SCOPES, credentials_path


class GoogleSignInError(RuntimeError):
    pass


class GoogleSignIn:
    """One sign-in at a time. `state` ties Google's answer to the request that we made."""

    def __init__(self):
        self._pending: dict | None = None
        self.error: str | None = None  # why the last attempt failed

    @staticmethod
    def connected() -> bool:
        return os.path.exists(credentials_path())

    @staticmethod
    def disconnect() -> None:
        if os.path.exists(credentials_path()):
            os.remove(credentials_path())

    def start(self, client_file: dict, redirect_uri: str) -> str:
        """Returns the Google page to open."""
        try:
            client = client_file["installed"]
            client_id, client_secret = str(client["client_id"]), str(client["client_secret"])
        except (KeyError, TypeError) as e:
            raise GoogleSignInError("That is not the JSON file of a 'Desktop app' client.") from e
        credentials_path()  # sets OPENJARVIS_HOME, which must happen before the import
        from openjarvis.connectors.oauth import build_google_auth_url

        self.error = None
        self._pending = {
            "state": secrets.token_urlsafe(32),
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
        }
        # Our own scopes: OpenJarvis's defaults can also change mail and calendars.
        url = build_google_auth_url(client_id=client_id, redirect_uri=redirect_uri, scopes=SCOPES)
        return f"{url}&{urlencode({'state': self._pending['state']})}"

    def finish(self, state: str, code: str, error: str) -> bool:
        """Google sent the user back. False if this is no answer to our request; failures end up in `error`."""
        pending = self._pending
        if not pending or not secrets.compare_digest(state.encode(), pending["state"].encode()):
            return False  # not an answer to our request
        self._pending = None
        from openjarvis.connectors.oauth import exchange_google_token, save_tokens

        if error or not code:
            self.error = "Google sign-in was cancelled."
            return True
        client = {k: pending[k] for k in ("client_id", "client_secret")}
        try:
            tokens = exchange_google_token(code=code, redirect_uri=pending["redirect_uri"], **client)
        except (httpx.HTTPError, ValueError, RuntimeError):
            self.error = "Google refused the sign-in. Check that the JSON file is current, then try again."
            return True
        if set(SCOPES) - set(tokens.get("scope", "").split()):
            self.error = "Please try again and tick both the Gmail and Calendar boxes."
            return True
        os.makedirs(os.path.dirname(credentials_path()), exist_ok=True)
        save_tokens(credentials_path(), {
            "access_token": tokens.get("access_token", ""),
            "refresh_token": tokens.get("refresh_token", ""),
            "token_type": tokens.get("token_type", "Bearer"),
            "expires_in": tokens.get("expires_in", 3600),
            **client,
        })  # fmt: skip
        return True
