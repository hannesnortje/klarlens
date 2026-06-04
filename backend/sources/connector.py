import abc
import imaplib
import email
import asyncio
from datetime import datetime
from typing import List, Dict, Any, Optional
import mailparser
from email_reply_parser import EmailReplyParser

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
