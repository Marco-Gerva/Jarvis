# Jarvis Gmail Client
# Handles OAuth2 authentication and email fetching

# ⚠️ DISABILITATO TEMPORANEAMENTE (2026-11-01):
# L'accesso a Google Cloud / Gmail API è commentato perché non si usa
# il servizio cloud di Google per ora. Per riattivarlo, decommentare
# tutto il contenuto qui sotto e ripristinare le dipendenze google-*
# in requirements.txt.

# import os
# import base64
# import json
# from pathlib import Path
# from typing import Optional, List, Dict, Any
# from datetime import datetime, timedelta

# from google.auth.transport.requests import Request
# from google.oauth2.credentials import Credentials
# from google_auth_oauthlib.flow import InstalledAppFlow
# from googleapiclient.discovery import build
# from googleapiclient.errors import HttpError

# from loguru import logger
# from config import get_settings


# class GmailClient:
#     """Wrapper for Gmail API with automatic token management."""

#     def __init__(self):
#         self.settings = get_settings()
#         self.service = None
#         self._authenticate()

#     def _authenticate(self) -> None:
#         """Authenticate with Gmail API using OAuth2."""
#         creds = None
#         token_path = self.settings.gmail_token_path
#         creds_path = self.settings.gmail_credentials_path

#         # Load existing token
#         if token_path.exists():
#             creds = Credentials.from_authorized_user_file(
#                 str(token_path),
#                 scopes=[self.settings.gmail_scopes]
#             )

#         # Refresh or re-authenticate
#         if not creds or not creds.valid:
#             if creds and creds.expired and creds.refresh_token:
#                 logger.info("🔄 Refreshing expired Gmail token...")
#                 creds.refresh(Request())
#             else:
#                 logger.info("🔐 Avvio autenticazione Gmail (si aprirà il browser)...")
#                 if not creds_path.exists():
#                     raise FileNotFoundError(
#                         f"credentials.json non trovato in {creds_path}. "
#                         "Scaricalo da Google Cloud Console."
#                     )
#                 flow = InstalledAppFlow.from_client_secrets_file(
#                     str(creds_path),
#                     scopes=[self.settings.gmail_scopes]
#                 )
#                 creds = flow.run_local_server(port=0)

#             # Save token for next run
#             with open(token_path, "w") as token_file:
#                 token_file.write(creds.to_json())
#             logger.success(f"✅ Token salvato in {token_path}")

#         # Build service
#         self.service = build("gmail", "v1", credentials=creds)
#         logger.success("✅ Gmail API connessa")

#     def search_messages(
#         self,
#         query: str = "is:unread",
#         max_results: int = 20
#     ) -> List[Dict[str, Any]]:
#         """Search for messages matching query."""
#         try:
#             result = self.service.users().messages().list(
#                 userId="me",
#                 q=query,
#                 maxResults=max_results
#             ).execute()

#             messages = result.get("messages", [])
#             logger.debug(f"🔍 Trovate {len(messages)} email per query: {query}")
#             return messages

#         except HttpError as error:
#             logger.error(f"❌ Errore ricerca Gmail: {error}")
#             return []

#     def get_message(self, message_id: str) -> Optional[Dict[str, Any]]:
#         """Fetch full message details by ID."""
#         try:
#             message = self.service.users().messages().get(
#                 userId="me",
#                 id=message_id,
#                 format="full"
#             ).execute()
#             return message

#         except HttpError as error:
#             logger.error(f"❌ Errore fetch email {message_id}: {error}")
#             return None

#     def parse_message(self, message: Dict[str, Any]) -> Dict[str, Any]:
#         """Extract relevant fields from Gmail message."""
#         payload = message.get("payload", {})
#         headers = payload.get("headers", [])

#         # Extract headers
#         header_map = {h["name"].lower(): h["value"] for h in headers}

#         # Get body
#         body = self._extract_body(payload)

#         return {
#             "id": message.get("id"),
#             "thread_id": message.get("threadId"),
#             "subject": header_map.get("subject", ""),
#             "from": header_map.get("from", ""),
#             "to": header_map.get("to", ""),
#             "date": header_map.get("date", ""),
#             "snippet": message.get("snippet", ""),
#             "body": body,
#             "labels": message.get("labelIds", []),
#             "internal_date": message.get("internalDate", ""),
#         }

#     def _extract_body(self, payload: Dict[str, Any]) -> str:
#         """Recursively extract text body from payload."""
#         # Simple case: body directly in payload
#         if "body" in payload and payload["body"].get("data"):
#             data = payload["body"]["data"]
#             return base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")

#         # Multipart: recurse into parts
#         parts = payload.get("parts", [])
#         for part in parts:
#             mime_type = part.get("mimeType", "")
#             if mime_type == "text/plain" and part.get("body", {}).get("data"):
#                 data = part["body"]["data"]
#                 return base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")
#             # Recurse for nested parts
#             if "parts" in part:
#                 result = self._extract_body(part)
#                 if result:
#                     return result

#         # Fallback: try HTML
#         for part in parts:
#             if part.get("mimeType") == "text/html" and part.get("body", {}).get("data"):
#                 data = part["body"]["data"]
#                 html = base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")
#                 # Strip HTML tags (basic)
#                 import re
#                 return re.sub(r"<[^>]+>", "", html)

#         return ""

#     def get_recent_collaboration_emails(
#         self,
#         max_results: int = None,
#         days_back: int = 7
#     ) -> List[Dict[str, Any]]:
#         """Get recent emails that might be collaboration proposals."""
#         if max_results is None:
#             max_results = self.settings.max_emails_per_poll

#         # Query: unread emails from last N days, exclude promotions/social
#         query = f"is:unread newer_than:{days_back}d -category:promotions -category:social"

#         messages = self.search_messages(query, max_results)
#         emails = []

#         for msg in messages:
#             full_msg = self.get_message(msg["id"])
#             if full_msg:
#                 parsed = self.parse_message(full_msg)
#                 emails.append(parsed)

#         logger.info(f"📧 Recuperate {len(emails)} email candidate")
#         return emails


# def main():
#     """Test function - run directly to verify Gmail connection."""
#     client = GmailClient()
#     emails = client.get_recent_collaboration_emails(max_results=5)

#     for email in emails:
#         print(f"\n{'='*60}")
#         print(f"📧 Da: {email['from']}")
#         print(f"📝 Oggetto: {email['subject']}")
#         print(f"📄 Anteprima: {email['snippet'][:100]}...")
#         print(f"{'='*60}")


# if __name__ == "__main__":
#     main()
