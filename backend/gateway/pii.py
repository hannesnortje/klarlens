import re
import uuid
import logging
from typing import AsyncIterator, List, Dict, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from presidio_analyzer import AnalyzerEngine, RecognizerResult, PatternRecognizer, Pattern

from presidio_analyzer.nlp_engine import NlpEngineProvider

from config import settings
from lake.models import PIIMapping, CRMPIIMapping
from gateway.crypto import encrypt_str, decrypt_str

logger = logging.getLogger(__name__)

# Configure Presidio's spaCy models from settings (md default, lg optional)
PRESIDIO_CONFIG = {
    "nlp_engine_name": "spacy",
    "models": [
        {"lang_code": "en", "model_name": settings.pii_model_en},
        {"lang_code": "de", "model_name": settings.pii_model_de}
    ]
}

# Entities requested from the analyzer. PERSON/EMAIL/PHONE are NER+pattern
# based; IBAN_CODE is Presidio's built-in checksum-validated recognizer;
# LOCATION/ORGANIZATION come from spaCy NER; ADDRESS/TAX_ID are the custom
# German pattern recognizers registered below.
TARGET_ENTITIES = [
    "PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER",
    "IBAN_CODE", "LOCATION", "ORGANIZATION",
    "ADDRESS", "TAX_ID",
]

# German salutation/closing phrases the NER models persistently mistake for
# person names; they are never identifying, so masking them only adds noise.
PERSON_DENYLIST = {
    "damen und herren",
    "damen", "herren",
    "sehr geehrte", "sehr geehrter", "sehr geehrte damen und herren",
    "grüßen", "freundlichen grüßen", "mit freundlichen grüßen",
    "liebe grüße", "viele grüße", "beste grüße",
}

# Entity type -> friendly token label (kept short so [LABEL_n] tokens stay
# within the streaming rehydrator's partial-token window)
LABEL_MAP = {
    "PERSON": "PERSON",
    "EMAIL_ADDRESS": "EMAIL",
    "PHONE_NUMBER": "PHONE",
    "IBAN_CODE": "IBAN",
    "LOCATION": "LOC",
    "ORGANIZATION": "ORG",
    "ADDRESS": "ADDR",
    "TAX_ID": "TAXID",
}


def _build_custom_recognizers() -> List[PatternRecognizer]:
    """Deterministic pattern recognizers for German business-mail PII that
    spaCy NER does not cover: street addresses, postcode+city pairs, VAT IDs."""
    street_pattern = Pattern(
        name="de_street_address",
        regex=r"\b[A-ZÄÖÜ][\wäöüß\-]*(?:straße|strasse|str\.|weg|platz|allee|gasse|ring|damm|ufer)\s*\d+\s?[a-zA-Z]?\b",
        score=0.85,
    )
    postcode_city_pattern = Pattern(
        name="de_postcode_city",
        regex=r"\b\d{5}\s+[A-ZÄÖÜ][\wäöüß\-]+\b",
        score=0.7,
    )
    vat_pattern = Pattern(
        name="de_vat_id",
        regex=r"\bDE\s?\d{9}\b",
        score=0.9,
    )

    recognizers = []
    for lang in ("de", "en"):  # business mail mixes languages; register for both passes
        recognizers.append(PatternRecognizer(
            supported_entity="ADDRESS",
            name=f"de_address_recognizer_{lang}",
            patterns=[street_pattern, postcode_city_pattern],
            supported_language=lang,
        ))
        recognizers.append(PatternRecognizer(
            supported_entity="TAX_ID",
            name=f"de_vat_recognizer_{lang}",
            patterns=[vat_pattern],
            supported_language=lang,
        ))
    return recognizers

class PIIGateway:
    """
    Handles reversible PII Anonymization using Microsoft Presidio (NER)
    and Symmetric Encryption (Fernet AES-256) for token mapping storage.
    """
    def __init__(self):
        # 1. Encryption is provided by the shared crypto helper (gateway.crypto),
        #    keyed from settings.aes_encryption_key.

        # 2. Initialize Presidio NLP Engine
        try:
            provider = NlpEngineProvider(nlp_configuration=PRESIDIO_CONFIG)
            nlp_engine = provider.create_engine()
            self.analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en", "de"])
            logger.info(
                "Presidio Analyzer loaded with models %s / %s.",
                settings.pii_model_en, settings.pii_model_de,
            )
        except Exception as e:
            logger.warning("Failed to load Presidio NLP Engine: %s. Falling back to default English Analyzer.", e)
            self.analyzer = AnalyzerEngine()

        # Register the deterministic German business-PII recognizers
        for recognizer in _build_custom_recognizers():
            try:
                self.analyzer.registry.add_recognizer(recognizer)
            except Exception as e:
                logger.warning("Failed to register custom recognizer %s: %s", recognizer.name, e)

    def encrypt(self, value: str) -> str:
        """Encrypt plain text value using Fernet AES-256."""
        return encrypt_str(value)

    def decrypt(self, token_value: str) -> str:
        """Decrypt token value back to plain text."""
        return decrypt_str(token_value)

    def _merge_results(self, results_de: List[RecognizerResult], results_en: List[RecognizerResult]) -> List[RecognizerResult]:
        """
        Merge analyzer outputs for German and English and resolve overlapping spans.
        """
        all_results = results_de + results_en
        # Sort by start position
        all_results.sort(key=lambda x: x.start)

        merged: List[RecognizerResult] = []
        for res in all_results:
            if not merged:
                merged.append(res)
                continue

            last = merged[-1]
            # Check for overlap
            if res.start < last.end:
                # Resolve overlap: prefer the LONGER span (masking "80539 München"
                # protects more than masking just "München"); tie → higher score.
                last_len = last.end - last.start
                res_len = res.end - res.start
                if res_len > last_len or (res_len == last_len and res.score > last.score):
                    merged[-1] = res
            else:
                merged.append(res)

        return merged

    def _detect(self, text: str) -> List[RecognizerResult]:
        """Analyze in both English and German (mixed business mail), merge overlaps,
        and return results sorted right-to-left for offset-safe replacement.

        LOCATION/ORGANIZATION are requested only from the German pass: the
        English model reads capitalised German nouns ("Betrag", "Sie") as
        proper nouns and floods the result with false LOC/ORG entities."""
        en_entities = [e for e in TARGET_ENTITIES if e not in ("LOCATION", "ORGANIZATION")]
        results_de = self.analyzer.analyze(text=text, language="de", entities=TARGET_ENTITIES)
        results_en = self.analyzer.analyze(text=text, language="en", entities=en_entities)

        def _is_person_false_positive(res: RecognizerResult) -> bool:
            if res.entity_type != "PERSON":
                return False
            span = text[res.start:res.end].strip()
            if span.lower() in PERSON_DENYLIST:
                return True
            # German formal pronouns capitalised mid-sentence ("senden Sie das
            # Angebot") routinely fool the NER; a span starting with one is
            # never a real name.
            first_word = span.split()[0].lower() if span.split() else ""
            return first_word in {"sie", "ihnen", "ihre", "ihrer", "ihrem", "wir", "uns"}

        merged_results = self._merge_results(results_de, results_en)
        merged_results = [r for r in merged_results if not _is_person_false_positive(r)]
        merged_results.sort(key=lambda x: x.start, reverse=True)
        return merged_results

    async def anonymize(self, text: str, record_id: uuid.UUID, db_session: AsyncSession, mapping_model=None) -> str:
        """
        Scan text for PII (PERSON, EMAIL_ADDRESS, PHONE_NUMBER).
        Replaces detected names with encrypted tokens and saves mapping to DB.
        """
        if not text.strip():
            return text

        if mapping_model is None:
            mapping_model = PIIMapping

        merged_results = self._detect(text)

        # Seed cache and counters from any existing mappings for this record, so
        # anonymising the same record twice (failure retry, or a second field
        # like the subject) reuses tokens instead of minting conflicting
        # duplicates ([PERSON_1] must never mean two different people).
        tokens_cache: Dict[Tuple[str, str], str] = {}  # (original_value, entity_label) -> token
        token_counters = {label: 1 for label in LABEL_MAP.values()}

        if mapping_model == PIIMapping:
            existing_stmt = select(mapping_model).where(mapping_model.email_id == record_id)
        else:
            existing_stmt = select(mapping_model).where(mapping_model.crm_deal_id == record_id)
        existing = (await db_session.execute(existing_stmt)).scalars().all()
        for m in existing:
            try:
                value = self.decrypt(m.encrypted_value)
            except Exception:
                continue
            tokens_cache[(value, m.entity_type)] = m.token
            try:
                idx = int(m.token.strip("[]").rsplit("_", 1)[1])
            except (ValueError, IndexError):
                continue
            token_counters[m.entity_type] = max(token_counters.get(m.entity_type, 1), idx + 1)

        new_mappings = []
        mutable_text = list(text)

        for res in merged_results:
            original_val = "".join(mutable_text[res.start:res.end])
            entity_label = LABEL_MAP.get(res.entity_type, "ENTITY")

            # Check if this exact text was already anonymized for this record
            cache_key = (original_val, entity_label)
            if cache_key in tokens_cache:
                token = tokens_cache[cache_key]
            else:
                count = token_counters.get(entity_label, 1)
                token = f"[{entity_label}_{count}]"
                token_counters[entity_label] = count + 1
                tokens_cache[cache_key] = token

                # Encrypt original value
                encrypted_val = self.encrypt(original_val)

                # Build DB Model dynamically
                mapping_args = {
                    "token": token,
                    "encrypted_value": encrypted_val,
                    "entity_type": entity_label
                }
                if mapping_model == PIIMapping:
                    mapping_args["email_id"] = record_id
                else:
                    mapping_args["crm_deal_id"] = record_id

                mapping = mapping_model(**mapping_args)
                new_mappings.append(mapping)

            # Replace character slice with token
            mutable_text[res.start:res.end] = list(token)

        # Write mappings to DB
        if new_mappings:
            db_session.add_all(new_mappings)
            await db_session.flush() # flush to generate IDs without committing transaction yet

        return "".join(mutable_text)

    async def deanonymize(self, text: str, record_id: uuid.UUID, db_session: AsyncSession, mapping_model=None) -> str:
        """
        Re-hydrate tokens in text back to original values by querying the mapping database table.
        """
        if not text:
            return text

        if mapping_model is None:
            mapping_model = PIIMapping

        # Query all token mappings for this record
        if mapping_model == PIIMapping:
            stmt = select(mapping_model).where(mapping_model.email_id == record_id)
        else:
            stmt = select(mapping_model).where(mapping_model.crm_deal_id == record_id)

        result = await db_session.execute(stmt)
        mappings = result.scalars().all()

        if not mappings:
            return text

        de_text = text
        # Replace tokens (order by length desc to avoid partial token replacement, e.g. [PERSON_10] before [PERSON_1])
        sorted_mappings = sorted(mappings, key=lambda x: len(x.token), reverse=True)

        for m in sorted_mappings:
            try:
                decrypted_val = self.decrypt(m.encrypted_value)
                de_text = de_text.replace(m.token, decrypted_val)
            except Exception as e:
                print(f"Failed to decrypt PII token {m.token} for record {record_id}: {e}")

        return de_text


class EphemeralPIIScope:
    """In-memory anonymisation scope for a single request (e.g. one chat turn).

    All texts passed through one scope share a single token namespace, so the
    same person gets the same token in the user's question and every retrieved
    source — and two sources can never collide on [PERSON_1] meaning different
    people (which the per-email DB mappings cannot guarantee). The token→value
    map lives only in this object; nothing is written to the database.
    """

    # A trailing fragment that could still grow into a [TYPE_N] token
    _PARTIAL_TOKEN_RE = re.compile(r"\[[A-Z0-9_]{0,11}$")

    def __init__(self, gateway: PIIGateway):
        self._gateway = gateway
        self._value_to_token: Dict[Tuple[str, str], str] = {}
        self._token_to_value: Dict[str, str] = {}
        self._counters: Dict[str, int] = {label: 1 for label in LABEL_MAP.values()}

    def anonymize(self, text: str) -> str:
        if not text or not text.strip():
            return text

        mutable_text = list(text)
        for res in self._gateway._detect(text):
            original_val = "".join(mutable_text[res.start:res.end])
            entity_label = LABEL_MAP.get(res.entity_type, "ENTITY")

            cache_key = (original_val, entity_label)
            token = self._value_to_token.get(cache_key)
            if token is None:
                count = self._counters.get(entity_label, 1)
                token = f"[{entity_label}_{count}]"
                self._counters[entity_label] = count + 1
                self._value_to_token[cache_key] = token
                self._token_to_value[token] = original_val

            mutable_text[res.start:res.end] = list(token)

        return "".join(mutable_text)

    def deanonymize(self, text: str) -> str:
        if not text:
            return text
        # Longest tokens first so [PERSON_10] is never clobbered by [PERSON_1]
        for token in sorted(self._token_to_value, key=len, reverse=True):
            text = text.replace(token, self._token_to_value[token])
        return text

    async def rehydrate_stream(self, chunks: AsyncIterator[str]) -> AsyncIterator[str]:
        """Wrap an LLM token stream, replacing completed [TYPE_N] tokens with
        their original values as they appear. Only a trailing fragment that
        could still become a token (an unclosed '[…') is held back, so the
        user sees real names streaming live without placeholder flicker."""
        buffer = ""
        async for chunk in chunks:
            buffer += chunk or ""

            cut = len(buffer)
            open_idx = buffer.rfind("[")
            if open_idx != -1 and "]" not in buffer[open_idx:]:
                if self._PARTIAL_TOKEN_RE.fullmatch(buffer[open_idx:]):
                    cut = open_idx

            emit, buffer = buffer[:cut], buffer[cut:]
            if emit:
                yield self.deanonymize(emit)

        if buffer:
            yield self.deanonymize(buffer)
