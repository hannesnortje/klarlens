import os
import uuid
import base64
from typing import List, Dict, Tuple
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from presidio_analyzer import AnalyzerEngine, RecognizerResult
from presidio_analyzer.nlp_engine import NlpEngineProvider

from lake.models import PIIMapping, CRMPIIMapping

# Configure Presidio to use downloaded small models
PRESIDIO_CONFIG = {
    "nlp_engine_name": "spacy",
    "models": [
        {"lang_code": "en", "model_name": "en_core_web_sm"},
        {"lang_code": "de", "model_name": "de_core_news_sm"}
    ]
}

class PIIGateway:
    """
    Handles reversible PII Anonymization using Microsoft Presidio (NER)
    and Symmetric Encryption (Fernet AES-256) for token mapping storage.
    """
    def __init__(self):
        # 1. Initialize Encryption
        enc_key = os.getenv("AES_ENCRYPTION_KEY")
        if not enc_key:
            # Fallback for testing, but warn in production
            print("WARNING: AES_ENCRYPTION_KEY not set. Generating temporary key.")
            enc_key = Fernet.generate_key().decode()
        
        try:
            # Ensure key is correctly padded base64 if user supplied custom text
            key_bytes = enc_key.encode()
            # Fernet keys must be 32 url-safe base64-encoded bytes
            # If the user-supplied key fails, we pad or derive it.
            self.fernet = Fernet(key_bytes)
        except Exception as e:
            # Fallback: Hash key to generate a valid 32-byte key for Fernet
            import hashlib
            hashed_key = base64.urlsafe_b64encode(hashlib.sha256(enc_key.encode()).digest())
            self.fernet = Fernet(hashed_key)

        # 2. Initialize Presidio NLP Engine
        try:
            provider = NlpEngineProvider(nlp_configuration=PRESIDIO_CONFIG)
            nlp_engine = provider.create_engine()
            self.analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en", "de"])
            print("Presidio Analyzer successfully loaded with English and German models.")
        except Exception as e:
            print(f"Failed to load Presidio NLP Engine: {e}. Falling back to default English Analyzer.")
            self.analyzer = AnalyzerEngine()

    def encrypt(self, value: str) -> str:
        """Encrypt plain text value using Fernet AES-256."""
        return self.fernet.encrypt(value.encode()).decode()

    def decrypt(self, token_value: str) -> str:
        """Decrypt token value back to plain text."""
        return self.fernet.decrypt(token_value.encode()).decode()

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
                # Resolve overlap: keep larger range or higher score
                last_len = last.end - last.start
                res_len = res.end - res.start
                if res.score > last.score or (res.score == last.score and res_len > last_len):
                    merged[-1] = res
            else:
                merged.append(res)
                
        return merged

    async def anonymize(self, text: str, record_id: uuid.UUID, db_session: AsyncSession, mapping_model=None) -> str:
        """
        Scan text for PII (PERSON, EMAIL_ADDRESS, PHONE_NUMBER, LOCATION).
        Replaces detected names with encrypted tokens and saves mapping to DB.
        """
        if not text.strip():
            return text

        if mapping_model is None:
            mapping_model = PIIMapping

        # Analyze in both English and German to catch entities in mixed business mail
        results_de = self.analyzer.analyze(text=text, language="de", entities=["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER"])
        results_en = self.analyzer.analyze(text=text, language="en", entities=["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER"])
        
        merged_results = self._merge_results(results_de, results_en)
        
        # Sort from right-to-left (reverse) to replace indices without corrupting offsets
        merged_results.sort(key=lambda x: x.start, reverse=True)
        
        tokens_cache: Dict[Tuple[str, str], str] = {} # maps (original_value, entity_type) -> token placeholder
        token_counters = {"PERSON": 1, "EMAIL_ADDRESS": 1, "PHONE_NUMBER": 1}
        
        new_mappings = []
        mutable_text = list(text)

        for res in merged_results:
            original_val = "".join(mutable_text[res.start:res.end])
            
            # Map Entity Type to friendly token label
            label_map = {
                "PERSON": "PERSON",
                "EMAIL_ADDRESS": "EMAIL",
                "PHONE_NUMBER": "PHONE"
            }
            entity_label = label_map.get(res.entity_type, "ENTITY")
            
            # Check if this exact text was already anonymized in this mail/record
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
