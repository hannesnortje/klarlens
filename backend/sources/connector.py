import abc
import imaplib
import email
import asyncio
import os
import glob
import base64
from datetime import datetime
from typing import List, Dict, Any, Optional
import mailparser
from email_reply_parser import EmailReplyParser

# Google OAuth2 & Gmail API imports
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from google.auth.transport.requests import Request

from api.schemas import CleanEmail, EmailRecipient

class EmailConnector(abc.ABC):
    """
    Abstract Base Class for email sources (IMAP, Gmail API, Emlx, etc.)
    """
    @abc.abstractmethod
    async def connect(self) -> None:
        """Establish connection to the email provider."""
        pass

    @abc.abstractmethod
    async def disconnect(self) -> None:
        """Close connection to the email provider."""
        pass

    @abc.abstractmethod
    async def fetch_recent(self, limit: int = 100) -> List[CleanEmail]:
        """Fetch the most recent N emails."""
        pass

    @abc.abstractmethod
    async def fetch_since(self, since_date: datetime) -> List[CleanEmail]:
        """Fetch all emails received since a specific timestamp."""
        pass


class IMAPConnector(EmailConnector):
    """
    Ingest emails from any standard IMAP server (Gmail, Apple Mail, custom mail servers).
    """
    def __init__(self, host: str, port: int, username: str, password: str, folder: str = "INBOX"):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.folder = folder
        self.imap: Optional[imaplib.IMAP4_SSL] = None

    async def connect(self) -> None:
        def _connect():
            imap = imaplib.IMAP4_SSL(self.host, self.port)
            imap.login(self.username, self.password)
            imap.select(self.folder)
            return imap
        
        self.imap = await asyncio.to_thread(_connect)
        print(f"IMAP Connected to {self.host} successfully.")

    async def disconnect(self) -> None:
        if self.imap:
            def _disconnect():
                try:
                    self.imap.close()
                    self.imap.logout()
                except Exception:
                    pass
            await asyncio.to_thread(_disconnect)
            self.imap = None
            print("IMAP Disconnected.")

    def _parse_message(self, raw_msg_bytes: bytes) -> CleanEmail:
        """
        Parse raw RFC822 bytes into normalized CleanEmail schema.
        Strips signatures and quoted historical replies.
        """
        mail = mailparser.parse_from_bytes(raw_msg_bytes)
        
        # 1. Parse Subject
        subject = mail.subject or "(No Subject)"
        
        # 2. Parse Sender
        sender = ""
        if mail.from_:
            name, addr = mail.from_[0]
            sender = f"{name} <{addr}>" if name else addr
        else:
            sender = "unknown@unknown.com"
            
        # 3. Parse Recipients
        recipients = []
        if mail.to:
            for name, addr in mail.to:
                recipients.append(EmailRecipient(name=name or None, email=addr))
                
        # 4. Extract Body (plain text preferred, fallback to HTML stripped)
        raw_body = ""
        if mail.text_plain:
            raw_body = "\n".join(mail.text_plain)
        elif mail.text_html:
            # Simple conversion from html if no plain text
            import re
            html = "\n".join(mail.text_html)
            # Remove script and style elements
            html = re.sub(r'<(script|style).*?>.*?</\1>', '', html, flags=re.DOTALL|re.IGNORECASE)
            # Strip tags
            raw_body = re.sub(r'<[^>]+>', '', html)
            # Unescape common html entities
            raw_body = raw_body.replace('&nbsp;', ' ').replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')
            
        # 5. Clean Quotes & Signatures
        cleaned_body = EmailReplyParser.read(raw_body).text.strip()
        if not cleaned_body:
            cleaned_body = raw_body.strip() # fallback if parser strips everything
            
        # 6. Parse Date
        sent_at = mail.date
        if not sent_at:
            sent_at = datetime.utcnow()
            
        # 7. Extract message-id or construct one
        message_id = mail.message_id or f"local-gen-{hash(raw_msg_bytes)}"
        
        # 8. Thread ID reconstruction (use Message-ID header or References if available)
        # Note: A real IMAP sync would look at headers. For now we use References or generate thread hash
        # mail.headers is a dict. Let's look for In-Reply-To or References
        thread_id = message_id
        headers = {k.lower(): v for k, v in mail.headers.items()}
        if "in-reply-to" in headers:
            thread_id = headers["in-reply-to"].strip("<>")
        elif "references" in headers:
            refs = headers["references"].split()
            if refs:
                thread_id = refs[0].strip("<>")

        # Extract attachment metadata
        attachments = []
        for att in mail.attachments:
            attachments.append({
                "filename": att.get("filename"),
                "mail_content_type": att.get("mail_content_type"),
                "size": len(att.get("payload", ""))
            })

        return CleanEmail(
            subject=subject,
            sender=sender,
            recipients=recipients,
            sent_at=sent_at,
            body=cleaned_body,
            thread_id=thread_id,
            message_id=message_id,
            attachments=attachments
        )

    async def fetch_recent(self, limit: int = 100) -> List[CleanEmail]:
        if not self.imap:
            raise RuntimeError("IMAP connection not established. Call connect() first.")

        def _fetch():
            # Search for all messages in the folder
            status, messages = self.imap.search(None, "ALL")
            if status != "OK" or not messages[0]:
                return []
                
            # Get list of message IDs (most recent last)
            msg_ids = messages[0].split()
            recent_ids = msg_ids[-limit:]
            
            clean_emails = []
            for msg_id in reversed(recent_ids):
                try:
                    res, msg_data = self.imap.fetch(msg_id, "(RFC822)")
                    if res != "OK":
                        continue
                    
                    for response_part in msg_data:
                        if isinstance(response_part, tuple):
                            raw_msg = response_part[1]
                            clean_email = self._parse_message(raw_msg)
                            clean_emails.append(clean_email)
                except Exception as e:
                    print(f"Failed to fetch or parse message {msg_id}: {e}")
                    
            return clean_emails

        return await asyncio.to_thread(_fetch)

    async def fetch_since(self, since_date: datetime) -> List[CleanEmail]:
        if not self.imap:
            raise RuntimeError("IMAP connection not established. Call connect() first.")

        # Format date for IMAP search query (e.g. 04-Jun-2026)
        imap_date_str = since_date.strftime("%d-%b-%Y")

        def _fetch():
            status, messages = self.imap.search(None, f"SINCE {imap_date_str}")
            if status != "OK" or not messages[0]:
                return []
                
            msg_ids = messages[0].split()
            clean_emails = []
            
            for msg_id in reversed(msg_ids):
                try:
                    res, msg_data = self.imap.fetch(msg_id, "(RFC822)")
                    if res != "OK":
                        continue
                    
                    for response_part in msg_data:
                        if isinstance(response_part, tuple):
                            raw_msg = response_part[1]
                            clean_email = self._parse_message(raw_msg)
                            
                            # Filter results more precisely (IMAP SINCE is granularity of day, not timestamp)
                            if clean_email.sent_at.replace(tzinfo=None) >= since_date.replace(tzinfo=None):
                                clean_emails.append(clean_email)
                except Exception as e:
                    print(f"Failed to fetch or parse message {msg_id}: {e}")
                    
            return clean_emails

        return await asyncio.to_thread(_fetch)


class GmailAPIConnector(EmailConnector):
    """
    Ingest emails from Google Gmail API using OAuth2 credentials.
    """
    def __init__(self, token_info: Dict[str, Any]):
        """
        token_info should contain: access_token, refresh_token, token_uri, client_id, client_secret, scopes, expiry.
        """
        self.token_info = token_info
        self.service = None

    async def connect(self) -> None:
        def _connect():
            # Load credentials
            creds = Credentials.from_authorized_user_info(self.token_info)
            # Refresh if expired
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                # Update self.token_info with refreshed values
                self.token_info["access_token"] = creds.token
                if creds.expiry:
                    self.token_info["expiry"] = creds.expiry.isoformat()
            self.service = build("gmail", "v1", credentials=creds)
            print("Gmail API client initialized successfully.")
            
        await asyncio.to_thread(_connect)

    async def disconnect(self) -> None:
        self.service = None
        print("Gmail API client disconnected.")

    def _parse_message(self, raw_msg_bytes: bytes) -> CleanEmail:
        dummy = IMAPConnector("", 993, "", "")
        return dummy._parse_message(raw_msg_bytes)

    async def fetch_recent(self, limit: int = 100) -> List[CleanEmail]:
        if not self.service:
            raise RuntimeError("Gmail API connection not established. Call connect() first.")

        def _fetch():
            results = self.service.users().messages().list(userId="me", maxResults=limit).execute()
            messages = results.get("messages", [])
            
            clean_emails = []
            for msg_summary in messages:
                msg_id = msg_summary["id"]
                try:
                    msg_detail = self.service.users().messages().get(userId="me", id=msg_id, format="raw").execute()
                    raw_content = base64.urlsafe_b64decode(msg_detail["raw"].encode("utf-8"))
                    clean_email = self._parse_message(raw_content)
                    clean_emails.append(clean_email)
                except Exception as e:
                    print(f"Failed to fetch or parse Gmail message {msg_id}: {e}")
            return clean_emails

        return await asyncio.to_thread(_fetch)

    async def fetch_since(self, since_date: datetime) -> List[CleanEmail]:
        if not self.service:
            raise RuntimeError("Gmail API connection not established. Call connect() first.")

        epoch_secs = int(since_date.timestamp())
        query = f"after:{epoch_secs}"

        def _fetch():
            clean_emails = []
            next_page_token = None
            
            while True:
                results = self.service.users().messages().list(
                    userId="me", q=query, pageToken=next_page_token
                ).execute()
                messages = results.get("messages", [])
                
                for msg_summary in messages:
                    msg_id = msg_summary["id"]
                    try:
                        msg_detail = self.service.users().messages().get(userId="me", id=msg_id, format="raw").execute()
                        raw_content = base64.urlsafe_b64decode(msg_detail["raw"].encode("utf-8"))
                        clean_email = self._parse_message(raw_content)
                        if clean_email.sent_at.replace(tzinfo=None) >= since_date.replace(tzinfo=None):
                            clean_emails.append(clean_email)
                    except Exception as e:
                        print(f"Failed to fetch/parse Gmail message {msg_id}: {e}")
                        
                next_page_token = results.get("nextPageToken")
                if not next_page_token or len(clean_emails) >= 500:
                    break
                    
            return clean_emails

        return await asyncio.to_thread(_fetch)


class AppleMailConnector(EmailConnector):
    """
    Ingest local Apple Mail (.emlx) files from a local directory path.
    """
    def __init__(self, mail_dir: str):
        self.mail_dir = mail_dir
        self.is_connected = False

    async def connect(self) -> None:
        if not os.path.exists(self.mail_dir):
            raise FileNotFoundError(f"Apple Mail directory does not exist: {self.mail_dir}")
        self.is_connected = True
        print(f"AppleMailConnector: Connected to path '{self.mail_dir}'")

    async def disconnect(self) -> None:
        self.is_connected = False
        print("AppleMailConnector: Disconnected.")

    def _parse_message(self, raw_msg_bytes: bytes) -> CleanEmail:
        dummy = IMAPConnector("", 993, "", "")
        return dummy._parse_message(raw_msg_bytes)

    def _read_emlx(self, filepath: str) -> Optional[bytes]:
        try:
            with open(filepath, "rb") as f:
                content = f.read()
            first_newline_idx = content.find(b"\n")
            if first_newline_idx != -1:
                first_line = content[:first_newline_idx].strip()
                try:
                    length = int(first_line)
                    return content[first_newline_idx + 1: first_newline_idx + 1 + length]
                except ValueError:
                    return content
            return content
        except Exception as e:
            print(f"Failed to read .emlx file {filepath}: {e}")
            return None

    async def fetch_recent(self, limit: int = 100) -> List[CleanEmail]:
        if not self.is_connected:
            raise RuntimeError("AppleMail connection not established. Call connect() first.")

        def _fetch():
            search_pattern = os.path.join(self.mail_dir, "**", "*.emlx")
            files = glob.glob(search_pattern, recursive=True)
            files.sort(key=os.path.getmtime, reverse=True)
            recent_files = files[:limit]
            
            clean_emails = []
            for filepath in recent_files:
                raw_bytes = self._read_emlx(filepath)
                if raw_bytes:
                    try:
                        clean_email = self._parse_message(raw_bytes)
                        clean_emails.append(clean_email)
                    except Exception as e:
                        print(f"Failed to parse email from {filepath}: {e}")
            return clean_emails

        return await asyncio.to_thread(_fetch)

    async def fetch_since(self, since_date: datetime) -> List[CleanEmail]:
        if not self.is_connected:
            raise RuntimeError("AppleMail connection not established. Call connect() first.")

        def _fetch():
            search_pattern = os.path.join(self.mail_dir, "**", "*.emlx")
            files = glob.glob(search_pattern, recursive=True)
            
            clean_emails = []
            for filepath in files:
                mtime = datetime.fromtimestamp(os.path.getmtime(filepath))
                if mtime < since_date:
                    continue
                    
                raw_bytes = self._read_emlx(filepath)
                if raw_bytes:
                    try:
                        clean_email = self._parse_message(raw_bytes)
                        if clean_email.sent_at.replace(tzinfo=None) >= since_date.replace(tzinfo=None):
                            clean_emails.append(clean_email)
                    except Exception as e:
                        print(f"Failed to parse email from {filepath}: {e}")
            clean_emails.sort(key=lambda x: x.sent_at, reverse=True)
            return clean_emails

        return await asyncio.to_thread(_fetch)
