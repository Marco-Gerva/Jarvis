# Jarvis Local LLM
# Handles Q&A about emails using freellmapi (OpenAI-compatible gateway, free tier)

import json
import re
from typing import Dict, Any, Optional, List
from dataclasses import dataclass

from openai import OpenAI
from loguru import logger
from config import get_settings


@dataclass
class LLMResponse:
    """Response from local LLM."""
    answer: str
    model: str
    tokens_used: int
    success: bool
    error: Optional[str] = None
    tool_calls: Optional[List[Dict]] = None
    message: Optional[Dict] = None


class LocalLLM:
    """Wrapper for freellmapi OpenAI-compatible gateway for email Q&A.

    Uses freellmapi as a unified gateway that automatically routes to
    free-tier models across Groq, OpenRouter, NVIDIA NIM, Mistral, etc.
    """

    def __init__(self, provider: str = "auto"):
        """Initialize the freellmapi client.

        Args:
            provider: Provider to use. "auto" cycles through free-tier models.
                     Specific providers: "groq", "openrouter", "nim", "mistral", etc.
                     When using freellmapi, just specify "auto" and use the
                     unified endpoint + API key.
        """
        self.settings = get_settings()

        # freellmapi configuration
        # Tuo endpoint: http://localhost:3001
        # Chiave unificata: freellmapi-d72c0fbee5eefda3a5525594ad115acaaa055543de8cae3a
        # Modello: auto (freellmapi gestisce il fallback gratuito)

        self.base_url = getattr(self.settings, 'freellm_api_base_url', "http://localhost:3001/v1")
        self.api_key = getattr(self.settings, 'freellm_api_key', "freellmapi-d72c0fbee5eefda3a5525594ad115acaaa055543de8cae3a")
        self.model = getattr(self.settings, 'freellm_model', "auto")

        # Single OpenAI-compatible client pointing to freellmapi
        self.client = OpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
        )
        self.model_name = self.model

        logger.success(f"✅ freellmapi client inizializzato")
        logger.info(f"   Base URL: {self.base_url}")
        logger.info(f"   API Key: {self.api_key[:20]}...")
        logger.info(f"   Modello: {self.model_name}")

    def _verify_model(self) -> None:
        """Check if model is available via freellmapi gateway."""
        try:
            # freellmapi supporta list-models endpoint
            models = self.client.models.list()
            model_names = [m.id for m in models.data] if hasattr(models, 'data') else []

            # "auto" means freellmapi handles model selection
            if self.model == "auto" or self.model in model_names:
                logger.success(f"✅ Modello {self.model} disponibile via freellmapi")
            else:
                logger.warning(f"⚠️ Modello {self.model} non trovato nella gateway")
                logger.info(f"   freellmapi router controllerà il fallback gratuito")
        except Exception as e:
            # Errore nel connettersi a freellmapi, non Ollama
            logger.error(f"❌ Errore connessione freellmapi: {e}")
            logger.info("   Verifica che freellmapi sia in esecuzione: http://localhost:3001")

    def _build_prompt(self, question: str, email: Dict[str, Any]) -> str:
        """Build prompt for email Q&A."""
        # Extract key email fields
        subject = email.get("subject", "Senza oggetto")
        sender = email.get("from", "Sconosciuto")
        body = email.get("body", "")[:3000]  # Limit context
        snippet = email.get("snippet", "")

        prompt = f"""Sei Jarvis, un assistente AI che analizza email di proposte di collaborazione YouTube.
Rispondi in italiano, in modo conciso e utile.

EMAIL DA ANALIZZARE:
- Mittente: {sender}
- Oggetto: {subject}
- Anteprima: {snippet}
- Corpo completo:
{body}

DOMANDA DELL'UTENTE: {question}

ISTRUZIONI:
- Rispondi basandoti SOLO sulle informazioni nell'email sopra
- Se l'informazione non c'è, dillo chiaramente: "L'email non contiene questa informazione"
- Sii specifico: cita numeri, nomi, dettagli concreti dall'email
- Massimo 3-4 frasi
- Tono professionale ma amichevole

RISPOSTA:"""

        return prompt

    def ask(self, question: str, email: Dict[str, Any]) -> LLMResponse:
        """Ask a question about the email using local LLM."""
        if not question or not question.strip():
            return LLMResponse(
                answer="❓ Domanda vuota.",
                model=self.model,
                tokens_used=0,
                success=False,
                error="Empty question"
            )

        prompt = self._build_prompt(question.strip(), email)

        try:
            logger.debug(f"🤖 Query LLM: {question[:50]}...")

            response = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,  # Lower = more factual
                top_p=0.9,
                max_tokens=500,  # Max tokens in response
            )

            answer = response.choices[0].message.content or ""
            answer = answer.strip()
            tokens = response.usage.total_tokens if response.usage else 0

            logger.success(f"✅ Risposta LLM ({tokens} token): {answer[:80]}...")

            return LLMResponse(
                answer=answer,
                model=self.model,
                tokens_used=tokens,
                success=True
            )

        except Exception as e:
            logger.error(f"❌ Errore chat LLM: {e}")
            return LLMResponse(
                answer=f"❌ Errore nell'elaborazione: {str(e)[:100]}",
                model=self.model,
                tokens_used=0,
                success=False,
                error=str(e)
            )

    def summarize_email(self, email: Dict[str, Any]) -> LLMResponse:
        """Generate a summary of the collaboration email."""
        return self.ask("Riassumi in 3 punti chiave questa proposta di collaborazione.", email)

    def extract_key_info(self, email: Dict[str, Any]) -> LLMResponse:
        """Extract structured info: budget, requirements, contact, deadlines."""
        return self.ask(
            "Estrai: budget offerto, cosa richiedono (video, post, link), "
            "contatti/referenti, scadenze o tempistiche. Se manca info, scrivi 'Non specificato'.",
            email
        )

    def chat(self, messages: List[Dict[str, str]], options: Optional[Dict] = None, tools: Optional[List[Dict]] = None) -> LLMResponse:
        """
        Chat with conversation history and optional function calling.

        Args:
            messages: List of {"role": "system|user|assistant", "content": "..."}
            options: Optional Ollama options (temperature, top_p, num_predict)
            tools: Optional list of tool definitions for function calling

        Returns:
            LLMResponse with answer and optional tool_calls
        """
        if not messages:
            return LLMResponse(
                answer="❓ Nessun messaggio.",
                model=self.model,
                tokens_used=0,
                success=False,
                error="Empty messages"
            )

        # Default options
        default_options = {
            "temperature": 0.7,  # More conversational
            "top_p": 0.9,
            "num_predict": 800,
        }
        if options:
            default_options.update(options)

        try:
            logger.debug(f"🤖 Chat LLM: {len(messages)} messaggi, tools={len(tools) if tools else 0}")

            # OpenAI-compatible API format
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=default_options.get("temperature", 0.7),
                top_p=default_options.get("top_p", 0.9),
                max_tokens=default_options.get("num_predict", 800),
                tools=tools
            )

            msg = response.choices[0].message
            answer = msg.content or ""
            answer = answer.strip()
            tokens = response.usage.total_tokens if response.usage else 0

            # Handle tool calls - OpenAI format
            tool_calls = []
            if msg.tool_calls:
                for tc in msg.tool_calls:
                    tool_calls.append({
                        "id": tc.id,
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments
                        }
                    })

            # Fallback: check if content contains JSON tool calls (some models output as text)
            if not tool_calls and answer:
                import re
                # Try to extract JSON tool calls from content
                json_matches = re.findall(r'\{\s*"name"\s*:\s*"[^"]+"\s*,\s*"parameters"\s*:\s*\{[^}]*\}\s*\}', answer)
                if json_matches:
                    logger.debug(f"Found JSON tool calls in content: {json_matches}")
                    tool_calls = []
                    for match in json_matches:
                        try:
                            tc = json.loads(match)
                            # Normalize: convert parameters -> arguments for consistency
                            if "parameters" in tc.get("function", {}):
                                tc["function"]["arguments"] = tc["function"].pop("parameters")
                            tool_calls.append({"function": tc["function"]})
                        except:
                            pass
                    # Remove the tool call JSON from answer to avoid leaking it to user
                    answer = re.sub(r'\{\s*"name"\s*:\s*"[^"]+"\s*,\s*"parameters"\s*:\s*\{[^}]*\}\s*\}', '', answer).strip()

            # Handle tool calls (both native and extracted from content)
            if tool_calls:
                logger.success(f"✅ Tool calls: {[tc['function']['name'] for tc in tool_calls]}")
                # Return tool calls for the caller to execute - empty answer to avoid JSON leak
                return LLMResponse(
                    answer="",
                    model=self.model,
                    tokens_used=tokens,
                    success=True,
                    tool_calls=tool_calls,
                    message=msg
                )

            logger.success(f"✅ Risposta chat ({tokens} token): {answer[:80]}...")

            return LLMResponse(
                answer=answer,
                model=self.model,
                tokens_used=tokens,
                success=True,
                message=msg
            )

        except Exception as e:
            logger.error(f"❌ Errore chat LLM: {e}")
            return LLMResponse(
                answer=f"❌ Errore nell'elaborazione: {str(e)[:100]}",
                model=self.model,
                tokens_used=0,
                success=False,
                error=str(e)
            )


# Convenience function for main.py integration
def create_qa_handler(llm: LocalLLM):
    """Create a handler function compatible with TelegramBot.set_message_handler."""
    def handler(question: str, email_context: Dict[str, Any], history: Optional[List[Dict]] = None) -> str:
        # Build messages with history + current question
        messages = [
            {"role": "system", "content": """Sei Jarvis, un assistente AI avanzato. Rispondi in italiano, in modo conciso e utile. Tono professionale ma amichevole. Usa gli strumenti disponibili quando necessario.

REGOLE IMPORTANTI:
- NON iniziare MAI la risposta con "JARVIS:", "jarvis:", "Jarvis:" o qualsiasi variante
- L'interfaccia aggiunge automaticamente il prefisso "JARVIS:" - tu rispondi SOLO il contenuto"""}
        ]

        # If email context provided, inject as system context
        if email_context and email_context.get("subject"):
            email_prompt = f"""Contesto email corrente:
- Mittente: {email_context.get('from', 'Sconosciuto')}
- Oggetto: {email_context.get('subject', 'Senza oggetto')}
- Anteprima: {email_context.get('snippet', '')}
"""
            messages.append({"role": "system", "content": email_prompt})

        if history:
            messages.extend(history)

        messages.append({"role": "user", "content": question})

        # Get tools for function calling
        from tools.registry import get_registry
        registry = get_registry()
        tools = registry.to_openai_format()

        # Handle function calling loop
        max_iterations = 3
        fallback_used = False
        for _ in range(max_iterations):
            response = llm.chat(messages, tools=tools)

            if not response.success:
                return f"⚠️ {response.error or 'Errore sconosciuto'}"

            # Check for tool calls
            if response.tool_calls:
                # Add assistant message with tool_calls
                assistant_msg = {"role": "assistant", "content": "", "tool_calls": []}
                for tc in response.tool_calls:
                    assistant_msg["tool_calls"].append({
                        "id": tc.get("id", f"call_{len(assistant_msg['tool_calls'])+1}"),
                        "type": "function",
                        "function": tc["function"]
                    })
                messages.append(assistant_msg)

                # Execute each tool call
                for tc in response.tool_calls:
                    tool_name = tc["function"]["name"]
                    tool_args = tc["function"]["arguments"]

                    try:
                        tool_result = registry.execute(tool_name, tool_args)
                        tool_result_str = json.dumps(tool_result) if not isinstance(tool_result, str) else tool_result
                    except Exception as e:
                        tool_result_str = json.dumps({"error": str(e)})

                    # Add tool result to messages
                    messages.append({
                        "role": "tool",
                        "content": tool_result_str,
                        "name": tool_name,
                        "tool_call_id": tc.get("id", f"call_1")
                    })

                # Clear fallback flag on successful native tool calls
                fallback_used = False

                # Continue loop to let LLM generate final response
                continue
            else:
                # No tool calls, return final answer
                return response.answer if response.success else f"⚠️ {response.error or 'Errore sconosciuto'}"

        # Max iterations reached
        return "⚠️ Troppe iterazioni, riprova."
    return handler


# Test
if __name__ == "__main__":
    # Test email
    test_email = {
        "subject": "Proposta sponsorizzazione - Brand X per tuo canale YouTube",
        "from": "marketing@brandx.com",
        "snippet": "Offriamo 500€ per video dedicato + link in descrizione",
        "body": """Ciao Marco,

Ho visto il tuo canale e mi piace molto il tuo stile.
Vorremmo proporti una sponsorizzazione per il nostro nuovo prodotto "Brand X Pro".

Dettagli:
- Budget: 500€ per video dedicato (8-10 min)
- Requisiti: 1 video YouTube + 3 Stories Instagram + link in bio per 30 giorni
- Consegna: entro 3 settimane dall'accordo
- Referente: Sara Rossi, sara@brandx.com, +39 3XX XXXXXXX

Allego media kit e contratto bozza.

Cordiali saluti,
Team Marketing Brand X"""
    }

    llm = LocalLLM()

    test_questions = [
        "Chi ha mandato l'email?",
        "Qual è il budget proposto?",
        "Cosa richiedono esattamente?",
        "Chi è il referente e come contattarlo?",
        "Quali sono le scadenze?",
        "Riassumi la proposta in 3 punti"
    ]

    print("=" * 60)
    print("TEST LOCAL LLM Q&A")
    print("=" * 60)

    for q in test_questions:
        print(f"\n❓ {q}")
        resp = llm.ask(q, test_email)
        print(f"🤖 {resp.answer}")
        if not resp.success:
            print(f"   ⚠️ Errore: {resp.error}")