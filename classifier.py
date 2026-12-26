# Jarvis Collaboration Classifier
# Detects YouTube collaboration/sponsorship proposals in emails

import re
from typing import Dict, Any, List, Tuple
from dataclasses import dataclass

from loguru import logger


@dataclass
class ClassificationResult:
    """Result of email classification."""
    is_collaboration: bool
    confidence: float
    matched_keywords: List[str]
    category: str  # "collaboration", "sponsorship", "partnership", "other"
    reason: str


class CollaborationClassifier:
    """Rule-based classifier for YouTube collaboration proposals."""

    # Keywords by category (Italian + English)
    KEYWORDS = {
        "collaboration": [
            "collaborazione", "collaboration", "collab", "lavorare insieme",
            "work together", "partnership", "partner", "collaborare",
            "feat", "featuring", "guest", "ospite", "intervista", "interview"
        ],
        "sponsorship": [
            "sponsor", "sponsorship", "sponsorizzazione", "sponsorizzato",
            "sponsored", "pubblicità", "advertising", "promozione", "promotion",
            "brand deal", "branddeal", "affiliazione", "affiliate",
            "codice sconto", "discount code", "referral"
        ],
        "partnership": [
            "partnership", "partner", "collaborazione commerciale",
            "business proposal", "proposta commerciale", "accordo",
            "agreement", "contratto", "contract", "media kit", "mediakit"
        ],
        "youtube_specific": [
            "canale youtube", "youtube channel", "tuo canale", "your channel",
            "video", "video sponsorizzato", "sponsored video", "shoutout",
            "menzione", "mention", "description", "descrizione",
            "link in bio", "link in descrizione", "pinned comment"
        ]
    }

    # Negative keywords (reduce false positives)
    NEGATIVE_KEYWORDS = [
        "unsubscribe", "disiscrivi", "newsletter", "marketing",
        "spam", "promozionale", "promotional", "automatico", "automated",
        "noreply", "no-reply", "donotreply", "google", "youtube team",
        "security", "sicurezza", "verifica", "verification", "password",
        "fattura", "invoice", "ricevuta", "receipt", "ordine", "order",
        "spedizione", "shipping", "tracking", "consegna", "delivery"
    ]

    # Sender patterns that are likely legitimate
    TRUSTED_DOMAINS = [
        "gmail.com", "outlook.com", "yahoo.com", "hotmail.com",
        "icloud.com", "proton.me", "protonmail.com"
    ]

    def __init__(self, threshold: float = 0.5):
        self.threshold = threshold
        self._compile_patterns()

    def _compile_patterns(self) -> None:
        """Pre-compile regex patterns for performance."""
        self.compiled_keywords = {}
        for category, words in self.KEYWORDS.items():
            # Word boundaries for whole word matching
            pattern = r"\b(" + "|".join(re.escape(w) for w in words) + r")\b"
            self.compiled_keywords[category] = re.compile(pattern, re.IGNORECASE)

        self.negative_pattern = re.compile(
            r"\b(" + "|".join(re.escape(w) for w in self.NEGATIVE_KEYWORDS) + r")\b",
            re.IGNORECASE
        )

    def classify(self, email: Dict[str, Any]) -> ClassificationResult:
        """Classify an email for collaboration potential."""
        # Combine searchable text
        text_parts = [
            email.get("subject", ""),
            email.get("snippet", ""),
            email.get("body", "")[:2000],  # Limit body length
            email.get("from", "")
        ]
        full_text = " ".join(text_parts).lower()

        # Check negative keywords first (fast reject)
        negative_matches = self.negative_pattern.findall(full_text)
        if negative_matches:
            logger.debug(f"🔴 Negative keywords found: {negative_matches[:5]}")
            # Don't hard reject, just reduce confidence

        # Score each category
        category_scores = {}
        all_matches = []

        for category, pattern in self.compiled_keywords.items():
            matches = pattern.findall(full_text)
            if matches:
                # Unique matches, weighted by category importance
                unique_matches = list(set(matches))
                weight = self._category_weight(category)
                score = len(unique_matches) * weight
                category_scores[category] = score
                all_matches.extend([f"{category}:{m}" for m in unique_matches])
                logger.debug(f"🟢 {category}: {unique_matches} (score: {score:.2f})")

        # Calculate total confidence
        total_score = sum(category_scores.values())

        # Boost if from personal email domain (not corporate/newsletter)
        sender = email.get("from", "").lower()
        domain_boost = 0.1 if any(d in sender for d in self.TRUSTED_DOMAINS) else 0

        # Reduce if many negative keywords
        negative_penalty = min(len(negative_matches) * 0.15, 0.5)

        confidence = min(total_score + domain_boost - negative_penalty, 1.0)

        # Determine primary category
        primary_category = max(category_scores, key=category_scores.get) if category_scores else "other"

        is_collab = confidence >= self.threshold

        reason = self._build_reason(category_scores, negative_matches, domain_boost, confidence)

        result = ClassificationResult(
            is_collaboration=is_collab,
            confidence=round(confidence, 2),
            matched_keywords=[m.split(":", 1)[1] for m in all_matches],
            category=primary_category,
            reason=reason
        )

        logger.info(f"📊 Classificazione: {'✅ COLLAB' if is_collab else '❌ NO'} "
                    f"(confidence: {confidence:.2f}, cat: {primary_category})")
        return result

    def _category_weight(self, category: str) -> float:
        """Weight categories by importance."""
        weights = {
            "sponsorship": 0.35,      # High value - direct money
            "collaboration": 0.30,    # Core feature
            "partnership": 0.25,      # Business oriented
            "youtube_specific": 0.20  # Context booster
        }
        return weights.get(category, 0.1)

    def _build_reason(
        self,
        scores: Dict[str, float],
        negatives: List[str],
        domain_boost: float,
        confidence: float
    ) -> str:
        """Build human-readable reason."""
        parts = []
        if scores:
            top_cat = max(scores, key=scores.get)
            parts.append(f"Categoria principale: {top_cat} ({scores[top_cat]:.2f})")
        if negatives:
            parts.append(f"Keyword negative: {len(negatives)}")
        if domain_boost:
            parts.append("Dominio mittente personale (+boost)")
        parts.append(f"Confidenza finale: {confidence:.2f} (soglia: {self.threshold})")
        return " | ".join(parts)


def classify_email(email: Dict[str, Any], threshold: float = 0.5) -> ClassificationResult:
    """Convenience function for single email classification."""
    classifier = CollaborationClassifier(threshold=threshold)
    return classifier.classify(email)


def filter_collaboration_emails(
    emails: List[Dict[str, Any]],
    threshold: float = 0.5
) -> List[Tuple[Dict[str, Any], ClassificationResult]]:
    """Filter list of emails, returning only collaboration candidates with classification."""
    classifier = CollaborationClassifier(threshold=threshold)
    results = []

    for email in emails:
        result = classifier.classify(email)
        if result.is_collaboration:
            results.append((email, result))

    logger.info(f"📧 Filtrate {len(results)}/{len(emails)} email come collaborazioni")
    return results


# Test with sample data
if __name__ == "__main__":
    test_emails = [
        {
            "subject": "Proposta collaborazione YouTube - Sponsorizzazione video",
            "from": "marketing@brand.com",
            "snippet": "Ciao, vorremmo proporti una sponsorizzazione per il tuo canale...",
            "body": "Ciao Marco, abbiamo visto i tuoi video e vorremmo proporti una collaborazione..."
        },
        {
            "subject": "Newsletter settimanale - Novità YouTube",
            "from": "noreply@youtube.com",
            "snippet": "Le novità di questa settimana su YouTube...",
            "body": "Cara creator, ecco le novità della piattaforma..."
        },
        {
            "subject": "Partnership proposal for your channel",
            "from": "john.doe@gmail.com",
            "snippet": "Hi, I'd like to propose a brand deal for your YouTube channel...",
            "body": "Hi Marco, I represent a brand and we'd love to work with you..."
        },
        {
            "subject": "Fattura #1234 - Il tuo ordine Amazon",
            "from": "amazon@amazon.it",
            "snippet": "Grazie per il tuo ordine, ecco la fattura...",
            "body": "Gentile cliente, in allegato la fattura per il tuo recente acquisto..."
        }
    ]

    print("=" * 60)
    print("TEST CLASSIFICATORE")
    print("=" * 60)

    for i, email in enumerate(test_emails):
        result = classify_email(email)
        print(f"\n📧 Email {i+1}: {email['subject'][:50]}")
        print(f"   Da: {email['from']}")
        print(f"   Risultato: {'✅ COLLAB' if result.is_collaboration else '❌ NO'}")
        print(f"   Confidenza: {result.confidence}")
        print(f"   Categoria: {result.category}")
        print(f"   Keywords: {result.matched_keywords}")
        print(f"   Motivo: {result.reason}")