# Jarvis Voice Assistant
# Local voice interface: STT (microphone) + TTS (speakers)

import asyncio
import threading
import queue
import time
import os
import sys
from typing import Optional, Callable, Dict, Any, List
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from loguru import logger

try:
    import whisper
    WHISPER_AVAILABLE = True
except ImportError:
    WHISPER_AVAILABLE = False
    logger.warning("openai-whisper non installato. STT non disponibile.")

try:
    import pyttsx3
    PYTTSX3_AVAILABLE = True
except ImportError:
    PYTTSX3_AVAILABLE = False
    logger.warning("pyttsx3 non installato. TTS non disponibile.")

try:
    from jarvis_voice import get_voice
    CLONED_VOICE_AVAILABLE = True
except ImportError:
    CLONED_VOICE_AVAILABLE = False
    logger.warning("jarvis_voice non trovato. Uso la voce di sistema.")

try:
    import pvporcupine
    import pyaudio
    PORCUPINE_AVAILABLE = True
except ImportError:
    PORCUPINE_AVAILABLE = False
    logger.debug("pvporcupine non installato. Wake word non disponibile.")

try:
    from openwakeword.model import Model
    OPENWAKEWORD_AVAILABLE = True
except ImportError:
    OPENWAKEWORD_AVAILABLE = False
    logger.debug("openwakeword non installato. Wake word alternativa non disponibile.")

try:
    import sounddevice as sd
    import numpy as np
    SOUNDDEVICE_AVAILABLE = True
    NUMPY_AVAILABLE = True
except ImportError:
    SOUNDDEVICE_AVAILABLE = False
    NUMPY_AVAILABLE = False
    logger.warning("sounddevice non installato. Input audio non disponibile.")

# Ensure numpy is available for type hints
if not NUMPY_AVAILABLE:
    try:
        import numpy as np
        NUMPY_AVAILABLE = True
    except ImportError:
        # Create dummy np for type hints
        class _DummyNP:
            ndarray = object
            float32 = float
            int16 = int
        np = _DummyNP()


class VoiceState(Enum):
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    ERROR = "error"


@dataclass
class VoiceConfig:
    """Voice assistant configuration."""
    # STT
    stt_model: str = "base"  # tiny, base, small, medium, large
    stt_language: str = "it"  # Italian
    stt_device: str = "cpu"  # cpu, cuda, mps

    # TTS
    tts_rate: int = 180  # words per minute
    tts_volume: float = 0.9  # 0.0 - 1.0
    tts_voice_id: Optional[str] = None  # None = default
    tts_use_cloned_voice: bool = True
    tts_max_speak_seconds: float = 120.0

    # ElevenLabs TTS
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    elevenlabs_model_id: str = "eleven_flash_v2"

    # Audio
    sample_rate: int = 16000
    channels: int = 1
    chunk_duration: float = 0.5  # seconds per chunk
    silence_threshold: float = 0.001  # RMS threshold for silence detection (lowered for MacBook mic)
    silence_duration: float = 1.5  # seconds of silence to stop recording
    max_recording_duration: float = 30.0  # max seconds per utterance

    # Wake word - SOLO "jarvis"
    wake_word_enabled: bool = False
    porcupine_access_key: str = ""  # Get from Picovoice Console (legacy)
    # OpenWakeWord (gratuito, open-source)
    openwakeword_model: str = "hey_jarvis"  # hey_jarvis, hey_mycroft, ok_nvidia, alexa, hey_google
    openwakeword_threshold: float = 0.3  # Detection threshold (lowered for better sensitivity)

    # Behavior
    auto_start: bool = True
    respond_to_telegram: bool = True  # Also process Telegram messages via voice


class VoiceAssistant:
    """Local voice interface for Jarvis."""

    def __init__(self, config: VoiceConfig, message_handler: Callable[[str, Dict], str], llm: Optional['LocalLLM'] = None):
        self.config = config
        self.message_handler = message_handler  # Function to process text -> response (legacy)
        self.llm = llm  # LocalLLM instance for chat with history
        self.state = VoiceState.IDLE
        self.running = False

        # Audio queue for recording
        self.audio_queue: queue.Queue = queue.Queue()
        self.recording_thread: Optional[threading.Thread] = None
        self.processing_thread: Optional[threading.Thread] = None

        # Models
        self.whisper_model = None
        self.tts_engine = None
        self._cloned_voice = None
        self.porcupine = None
        self.openwakeword_model = None
        self.audio_stream = None

        # Conversation state
        self._interrupted = False
        self._tts_finished = False

        # Context for Q&A (shared with Telegram)
        self.context: Dict[str, Any] = {}

        # Conversation history for voice chat
        self._conversation_history: List[Dict[str, str]] = []

        # Callbacks
        self.on_state_change: Optional[Callable[[VoiceState], None]] = None
        self.on_transcription: Optional[Callable[[str], None]] = None
        self.on_response: Optional[Callable[[str], None]] = None

        logger.info("🎤 Voice Assistant inizializzato")

    def initialize(self) -> bool:
        """Initialize all components."""
        success = True

        # Initialize Whisper (STT)
        if WHISPER_AVAILABLE:
            try:
                logger.info(f"📥 Caricamento Whisper model: {self.config.stt_model}...")
                self.whisper_model = whisper.load_model(
                    self.config.stt_model,
                    device=self.config.stt_device
                )
                logger.success(f"✅ Whisper {self.config.stt_model} caricato")
            except Exception as e:
                logger.error(f"❌ Errore caricamento Whisper: {e}")
                success = False
        else:
            logger.warning("⚠️ Whisper non disponibile - STT disabilitato")
            success = False

        if CLONED_VOICE_AVAILABLE and self.config.tts_use_cloned_voice:
            try:
                self._cloned_voice = get_voice()
                self._cloned_voice.start()
                logger.success("✅ TTS con voce clonata inizializzato")
            except Exception as e:
                logger.error(f"❌ Errore voce clonata, uso la voce di sistema: {e}")
                self._cloned_voice = None

        # Initialize pyttsx3 (TTS) - only when the cloned voice is not in use
        if self._cloned_voice is None and PYTTSX3_AVAILABLE:
            try:
                self.tts_engine = pyttsx3.init()
                self.tts_engine.setProperty('rate', self.config.tts_rate)
                self.tts_engine.setProperty('volume', self.config.tts_volume)

                # List voices and try to find Italian MALE (natural, JARVIS-like)
                voices = self.tts_engine.getProperty('voices')
                italian_luca = None
                italian_male = None
                italian_any = None
                for voice in voices:
                    if self.config.tts_voice_id and voice.id == self.config.tts_voice_id:
                        self.tts_engine.setProperty('voice', voice.id)
                        break
                    # Try to find Italian voice
                    if any(lang in voice.name.lower() for lang in ['italian', 'italia', 'it_']):
                        italian_any = voice
                        name_lower = voice.name.lower()
                        # Prefer Luca (natural male voice)
                        if 'luca' in name_lower:
                            italian_luca = voice
                        # Then other natural male voices
                        elif any(name in name_lower for name in ['diego', 'paolo']):
                            italian_male = voice
                        # Last resort: novelty voices
                        elif any(name in name_lower for name in ['eddy', 'reed', 'rocko']):
                            italian_male = voice

                # Priority: Luca > other natural males > novelty > any Italian
                if italian_luca:
                    self.tts_engine.setProperty('voice', italian_luca.id)
                    logger.info(f"🗣️ Voce italiana (JARVIS-like): {italian_luca.name}")
                elif italian_male:
                    self.tts_engine.setProperty('voice', italian_male.id)
                    logger.info(f"🗣️ Voce italiana maschile: {italian_male.name}")
                elif italian_any:
                    self.tts_engine.setProperty('voice', italian_any.id)
                    logger.info(f"🗣️ Voce italiana: {italian_any.name}")

                logger.success("✅ TTS engine inizializzato")
            except Exception as e:
                logger.error(f"❌ Errore inizializzazione TTS: {e}")
                success = False
        elif self._cloned_voice is None:
            logger.warning("⚠️ pyttsx3 non disponibile - TTS disabilitato")
            success = False

        # Initialize Wake Word (OpenWakeWord - gratuito, open-source)
        if self.config.wake_word_enabled:
            if OPENWAKEWORD_AVAILABLE:
                try:
                    logger.info(f"📥 Caricamento OpenWakeWord model: {self.config.openwakeword_model}...")
                    self.openwakeword_model = Model(
                        wakeword_models=[self.config.openwakeword_model],
                        inference_framework="onnx"
                    )
                    logger.success(f"✅ Wake word '{self.config.openwakeword_model}' attiva (threshold: {self.config.openwakeword_threshold})")
                except Exception as e:
                    logger.error(f"❌ Errore OpenWakeWord: {e}")
            elif PORCUPINE_AVAILABLE:
                # Fallback to Porcupine if available
                try:
                    if self.config.porcupine_access_key:
                        self.porcupine = pvporcupine.create(
                            access_key=self.config.porcupine_access_key,
                            keywords=["jarvis"]
                        )
                        logger.success("✅ Wake word 'Jarvis' attiva (Porcupine fallback)")
                    else:
                        logger.warning("⚠️ Porcupine access key mancante - wake word disabilitata")
                except Exception as e:
                    logger.error(f"❌ Errore wake word Porcupine: {e}")
            else:
                logger.warning("⚠️ Nessun motore wake word disponibile")

        # Check audio input
        if not SOUNDDEVICE_AVAILABLE:
            logger.error("❌ sounddevice non disponibile - input audio non funzionerà")
            success = False

        return success

    def set_context(self, context: Dict[str, Any]) -> None:
        """Update shared context (e.g., last email from Telegram)."""
        self.context = context

    def _set_state(self, state: VoiceState) -> None:
        """Update state and trigger callback."""
        self.state = state
        if self.on_state_change:
            try:
                self.on_state_change(state)
            except Exception:
                pass
        logger.debug(f"🎤 State: {state.value}")

    def _find_microphone_device(self) -> Optional[int]:
        """Find a suitable microphone input device.

        Tries to find a device with 'MacBook' in the name first,
        then falls back to any device with input channels available.
        Returns device index or None if no suitable device found.
        """
        # First try: look for MacBook-named devices (original behavior)
        for i, dev in enumerate(sd.query_devices()):
            if 'MacBook' in dev['name'] and dev['max_input_channels'] > 0:
                logger.info(f"🎙️ Using MacBook microphone: {dev['name']} (device {i})")
                return i

        # Fallback: use any available input device
        for i, dev in enumerate(sd.query_devices()):
            if dev['max_input_channels'] > 0:
                logger.info(f"🎙️ Using fallback microphone: {dev['name']} (device {i})")
                return i

        logger.warning("⚠️ No microphone input device found")
        return None

    # ============================================================
    # AUDIO RECORDING
    # ============================================================

    def _audio_callback(self, indata, frames, time_info, status):
        """Callback for sounddevice input stream."""
        if status:
            logger.warning(f"Audio status: {status}")
        if self.state == VoiceState.LISTENING:
            self.audio_queue.put(indata.copy())

    def start_listening(self) -> None:
        """Start recording from microphone."""
        if self.state != VoiceState.IDLE:
            return

        self._set_state(VoiceState.LISTENING)
        self.audio_queue = queue.Queue()

        try:
            self.audio_stream = sd.InputStream(
                samplerate=self.config.sample_rate,
                channels=self.config.channels,
                dtype='float32',
                callback=self._audio_callback,
                blocksize=int(self.config.sample_rate * self.config.chunk_duration)
            )
            self.audio_stream.start()
            logger.info("🎙️ In ascolto... (parla ora)")
        except Exception as e:
            logger.error(f"❌ Errore avvio registrazione: {e}")
            self._set_state(VoiceState.ERROR)

    def stop_listening(self) -> Optional[np.ndarray]:
        """Stop recording and return audio data."""
        if self.audio_stream:
            self.audio_stream.stop()
            self.audio_stream.close()
            self.audio_stream = None

        # Collect all queued audio
        audio_chunks = []
        while not self.audio_queue.empty():
            audio_chunks.append(self.audio_queue.get())

        if audio_chunks:
            audio_data = np.concatenate(audio_chunks, axis=0)
            return audio_data.flatten()
        return None

    def record_with_silence_detection(self) -> Optional[np.ndarray]:
        """Record until silence detected or max duration reached."""
        self.start_listening()

        audio_buffer = []
        silent_chunks = 0
        max_silent_chunks = int(self.config.silence_duration / self.config.chunk_duration)
        max_chunks = int(self.config.max_recording_duration / self.config.chunk_duration)
        chunk_count = 0

        try:
            while self.state == VoiceState.LISTENING and chunk_count < max_chunks:
                try:
                    chunk = self.audio_queue.get(timeout=1.0)
                    audio_buffer.append(chunk.flatten())

                    # Check RMS for silence detection
                    rms = np.sqrt(np.mean(chunk**2))
                    if rms < self.config.silence_threshold:
                        silent_chunks += 1
                        if silent_chunks >= max_silent_chunks:
                            logger.info("🔇 Silenzio rilevato - fine registrazione")
                            break
                    else:
                        silent_chunks = 0

                    chunk_count += 1
                except queue.Empty:
                    continue
        finally:
            audio_data = self.stop_listening()

        if audio_buffer:
            return np.concatenate(audio_buffer)
        return audio_data

    # ============================================================
    # SPEECH-TO-TEXT (Whisper)
    # ============================================================

    def transcribe(self, audio_data: np.ndarray) -> str:
        """Transcribe audio using Whisper."""
        if self.whisper_model is None:
            return ""

        self._set_state(VoiceState.PROCESSING)

        try:
            # Whisper expects float32 [-1, 1]
            if audio_data.dtype != np.float32:
                audio_data = audio_data.astype(np.float32)

            # Normalize
            if np.max(np.abs(audio_data)) > 0:
                audio_data = audio_data / np.max(np.abs(audio_data))

            logger.info("🧠 Trascrizione in corso...")
            result = self.whisper_model.transcribe(
                audio_data,
                language=self.config.stt_language,
                fp16=False  # Use fp32 for CPU
            )

            text = result.get("text", "").strip()
            logger.info(f"📝 Trascrizione: '{text}'")

            if self.on_transcription:
                self.on_transcription(text)

            return text
        except Exception as e:
            logger.error(f"❌ Errore trascrizione: {e}")
            return ""
        finally:
            self._set_state(VoiceState.IDLE)

    # ============================================================
    # TEXT-TO-SPEECH (pyttsx3)
    # ============================================================

    def speak(self, text: str) -> None:
        """Speak text using TTS."""
        if not text.strip():
            return

        # Check if ElevenLabs TTS is configured
        if self.config.elevenlabs_api_key and self.config.elevenlabs_voice_id:
            self._speak_elevenlabs(text)
            return

        self._set_state(VoiceState.SPEAKING)

        try:
            logger.info(f"🔊 Parlando: '{text[:100]}...'")
            if self._cloned_voice is not None:
                self._cloned_voice.speak(text, block=True)
            else:
                self.tts_engine.say(text)
                self.tts_engine.runAndWait()
        except Exception as e:
            logger.error(f"❌ Errore TTS: {e}")
        finally:
            self._set_state(VoiceState.IDLE)

            if self.on_response:
                self.on_response(text)

    def _speak_elevenlabs(self, text: str) -> None:
        """Speak text using ElevenLabs TTS API."""
        import aiohttp

        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.config.elevenlabs_voice_id}"

        payload = {
            "text": text,
            "model_id": self.config.elevenlabs_model_id,
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.5
            }
        }

        headers = {
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
            "xi-api-key": self.config.elevenlabs_api_key
        }

        async def _speak():
            async with aiohttp.ClientSession() as session:
                try:
                    async with session.post(url, json=payload, headers=headers) as response:
                        if response.status == 200:
                            audio_content = await response.read()
                            # Play the audio using simpleaudio or subprocess
                            import tempfile
                            import os
                            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                                f.write(audio_content)
                                tmp_path = f.name
                            # Try to play using available method
                            try:
                                import simpleaudio as sa
                                wave_obj = sa.WaveObject.from_wave_file(tmp_path)
                                play_obj = wave_obj.play()
                                play_obj.wait_done()
                            except ImportError:
                                # Fallback: just save the file
                                logger.info(f"📁 Audio saved to {tmp_path} (simpleaudio not available)")
                            finally:
                                try:
                                    os.unlink(tmp_path)
                                except:
                                    pass
                        else:
                            logger.error(f"❌ ElevenLabs API error: {response.status}")
                            # Fall back to pyttsx3
                            if self.tts_engine is not None and self._cloned_voice is None:
                                self.tts_engine.say(text)
                                self.tts_engine.runAndWait()
                except aiohttp.ClientError as e:
                    logger.error(f"❌ Errore connessione ElevenLabs: {e}")
                    # Fall back to pyttsx3
                    if self.tts_engine is not None and self._cloned_voice is None:
                        try:
                            self.tts_engine.say(text)
                            self.tts_engine.runAndWait()
                        except Exception:
                            pass

        import asyncio
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # If we're already in an async context, create task
                asyncio.ensure_future(_speak())
            else:
                loop.run_until_complete(_speak())
        except RuntimeError:
            # No event loop, create one
            new_loop = asyncio.new_event_loop()
            try:
                new_loop.run_until_complete(_speak())
            finally:
                new_loop.close()
        except Exception as e:
            logger.error(f"❌ Errore ElevenLabs TTS: {e}")
            # Fall back to pyttsx3
            if self.tts_engine is not None and self._cloned_voice is None:
                try:
                    self.tts_engine.say(text)
                    self.tts_engine.runAndWait()
                except Exception:
                    pass

    # ============================================================
    # MAIN VOICE LOOP
    # ============================================================

    def process_voice_command(self, text: str) -> str:
        """Process voice command through message handler - runs in background thread."""
        if not text.strip():
            return "Non ho capito. Puoi ripetere?"

        try:
            # Use LLM chat with history if available, fallback to message_handler
            if self.llm:
                # Add user message to history
                self._conversation_history.append({"role": "user", "content": text})

                # Build messages: system + email context + history
                messages = [
                    {"role": "system", "content": "Sei Jarvis, un assistente AI avanzato. Rispondi in italiano, in modo conciso e utile. Tono professionale ma amichevole."}
                ]

                # Add email context if available
                if self.context and self.context.get("subject"):
                    email_prompt = f"""Contesto email corrente:
- Mittente: {self.context.get('from', 'Sconosciuto')}
- Oggetto: {self.context.get('subject', 'Senza oggetto')}
- Anteprima: {self.context.get('snippet', '')}
"""
                    messages.append({"role": "system", "content": email_prompt})

                # Add conversation history
                messages.extend(self._conversation_history)

                # Run LLM in separate thread to avoid blocking voice loop
                import threading
                result = {"response": None, "error": None}

                def run_llm():
                    try:
                        result["response"] = self.llm.chat(messages)
                    except Exception as e:
                        result["error"] = e

                llm_thread = threading.Thread(target=run_llm, daemon=True)
                llm_thread.start()
                llm_thread.join(timeout=60)

                if result["error"]:
                    raise result["error"]
                response = result["response"]

                if response.success:
                    # Add assistant response to history
                    self._conversation_history.append({"role": "assistant", "content": response.answer})
                    return response.answer
                else:
                    return f"⚠️ {response.error or 'Errore sconosciuto'}"
            else:
                # Fallback to legacy handler
                response = self.message_handler(text, self.context)
                return response
        except Exception as e:
            logger.error(f"❌ Errore elaborazione comando: {e}")
            return "Si è verificato un errore. Riprova."

    def _reset_conversation_history(self):
        """Reset conversation history (called on new interaction or exit)."""
        self._conversation_history = []

    def voice_loop(self) -> None:
        """Main voice interaction loop (runs in thread)."""
        logger.info("🔄 Voice loop avviato")

        # Start audio stream for continuous wake word detection (non-callback for direct read)
        if self.config.wake_word_enabled and (self.openwakeword_model or self.porcupine):
            try:
                device_idx = self._find_microphone_device()
                if device_idx is None:
                    logger.error("❌ Nessun dispositivo microfono disponibile - voice disabilitato")
                    self._set_state(VoiceState.ERROR)
                    return

                self.audio_stream = sd.InputStream(
                    device=device_idx,
                    samplerate=self.config.sample_rate,
                    channels=self.config.channels,
                    dtype='int16',
                    blocksize=1280
                )
                self.audio_stream.start()
                logger.info("🎙️ Audio stream avviato per wake word detection")
            except PermissionError as e:
                logger.error(f"❌ Permessi microfono negati: {e}")
                logger.error("   Su macOS: Vai su System Preferences > Security & Privacy > Privacy > Microphone")
                logger.error("   e concedi l'accesso a Python o al terminale usato per lanciare Jarvis")
                self._set_state(VoiceState.ERROR)
                return
            except Exception as e:
                logger.error(f"❌ Errore avvio audio stream: {e}")
                self._set_state(VoiceState.ERROR)
                return

        while self.running:
            try:
                if self.config.wake_word_enabled and (self.openwakeword_model or self.porcupine):
                    self._listen_for_wake_word()
                else:
                    time.sleep(0.5)
            except Exception as e:
                logger.error(f"❌ Errore voice loop: {e}")
                time.sleep(1)

    def _listen_for_wake_word(self) -> None:
        """Listen for wake word using OpenWakeWord (primary) or Porcupine (fallback)."""
        # OpenWakeWord path
        if self.openwakeword_model and self.audio_stream:
            self._listen_openwakeword()
        # Porcupine fallback path
        elif self.porcupine and self.audio_stream:
            self._listen_porcupine()

    def _listen_openwakeword(self) -> None:
        """Listen for wake word using OpenWakeWord."""
        try:
            # Read audio chunk (OpenWakeWord expects 1280 samples at 16kHz = 80ms)
            chunk_size = 1280
            data = self.audio_stream.read(chunk_size)
            if isinstance(data, tuple):
                pcm = data[0]  # sounddevice returns (data, overflowed) tuple
            else:
                pcm = data
            # sounddevice.read() with dtype='int16' returns numpy array with shape (1280, 1) for mono
            if isinstance(pcm, bytes):
                pcm = np.frombuffer(pcm, dtype=np.int16)
            elif not isinstance(pcm, np.ndarray):
                pcm = np.array(pcm, dtype=np.int16)

            # CRITICAL: Flatten from (1280, 1) to (1280,) for OpenWakeWord
            if pcm.ndim > 1:
                pcm = pcm.flatten()
            if len(pcm) != chunk_size:
                return  # Skip incomplete chunks

            # Predict directly with int16 (OpenWakeWord handles preprocessing)
            prediction = self.openwakeword_model.predict(pcm)

            # Check if wake word detected - only log when detected
            score = prediction.get(self.config.openwakeword_model, 0)
            if score >= self.config.openwakeword_threshold:
                logger.info(f"🎯 Wake word '{self.config.openwakeword_model}' rilevata! (score: {score:.2f})")
                self._handle_voice_interaction()
        except Exception as e:
            logger.debug(f"OpenWakeWord error: {e}")

    def _listen_porcupine(self) -> None:
        """Listen for wake word using Porcupine (fallback)."""
        if not self.porcupine or not self.audio_stream:
            return

        try:
            pcm = self.audio_stream.read(self.porcupine.frame_length)
            if isinstance(pcm, tuple):
                pcm = pcm[0]
            if isinstance(pcm, bytes):
                pcm = np.frombuffer(pcm, dtype=np.int16)
            elif not isinstance(pcm, np.ndarray):
                pcm = np.array(pcm, dtype=np.int16)
            if pcm.ndim > 1:
                pcm = pcm.flatten()
            keyword_index = self.porcupine.process(pcm)

            if keyword_index >= 0:
                logger.info("🎯 Wake word 'Jarvis' rilevata!")
                self._handle_voice_interaction()
        except Exception:
            pass

    def _handle_voice_interaction(self) -> None:
        """Handle continuous voice conversation with interruption support.

        Stays in conversation mode until:
        - 10 seconds of total silence (no speech detected)
        - User says exit command (stop, ferma, basta, esci, chiudi)
        - Error occurs
        """
        logger.info("🎤 Avvio conversazione continua...")

        # Reset conversation history for new interaction
        self._reset_conversation_history()

        # Initial acknowledgment - Italian formal
        self._speak_interruptible("Mi dica, signore")

        # Track last activity time for 10s inactivity timeout
        import time
        last_activity_time = time.time()
        INACTIVITY_TIMEOUT = 10.0  # seconds

        while self.running and self.state != VoiceState.ERROR:
            try:
                # Check inactivity timeout
                if time.time() - last_activity_time > INACTIVITY_TIMEOUT:
                    logger.info("⏱️ Timeout inattività (10s) - esco dalla conversazione")
                    self._speak_interruptible("A disposizione, signore")
                    break

                # ─── LISTEN PHASE ───
                self._set_state(VoiceState.LISTENING)
                audio = self._record_until_silence()

                if audio is None or len(audio) == 0:
                    logger.debug("Nessun audio rilevato, continuo ad ascoltare...")
                    continue

                # ─── TRANSCRIBE PHASE ───
                self._set_state(VoiceState.PROCESSING)
                text = self.transcribe(audio)

                if not text or len(text.strip()) < 2:
                    logger.debug("Trascrizione vuota o troppo corta")
                    continue

                # Update activity timestamp on successful transcription
                last_activity_time = time.time()
                logger.info(f"👤 Utente: {text}")

                # Check for exit commands
                if any(cmd in text.lower() for cmd in ["basta", "esci", "stop", "chiudi", "ferma", "fermati"]):
                    self._speak_interruptible("Alla prossima, signore")
                    break

                # ─── PROCESS & RESPOND ───
                self._set_state(VoiceState.PROCESSING)
                response = self.process_voice_command(text)
                logger.info(f"🤖 Jarvis: {response}")

                # Update activity timestamp after response
                last_activity_time = time.time()

                # ─── SPEAK WITH INTERRUPTION SUPPORT ───
                self._set_state(VoiceState.SPEAKING)
                interrupted = self._speak_interruptible(response)

                if interrupted:
                    logger.info("🔴 Interrotto dall'utente, torno in ascolto...")
                    # Brief pause to avoid re-triggering on own voice tail
                    time.sleep(0.3)
                    last_activity_time = time.time()  # Reset on interruption
                    continue

                # Brief pause before next listen cycle
                time.sleep(0.2)

            except Exception as e:
                logger.error(f"❌ Errore nel loop conversazione: {e}")
                time.sleep(0.5)

        logger.info("🔚 Conversazione terminata")
        self._reset_conversation_history()
        self._set_state(VoiceState.IDLE)

    def _speak_interruptible(self, text: str) -> bool:
        """
        Speak text with interruption support.
        Returns True if interrupted by user speech, False if completed normally.
        """
        if (self.tts_engine is None and self._cloned_voice is None) or not text.strip():
            return False

        if self._cloned_voice is not None:
            return self._speak_interruptible_cloned(text)

        self._interrupted = False
        self._tts_finished = False

        def on_word(name, location, length):
            if self._interrupted:
                self.tts_engine.stop()

        def on_end(name, completed):
            self._tts_finished = True

        # Connect callbacks
        self.tts_engine.connect('started-word', on_word)
        self.tts_engine.connect('finished-utterance', on_end)

        def tts_thread():
            try:
                self._set_state(VoiceState.SPEAKING)
                self.tts_engine.say(text)
                self.tts_engine.runAndWait()
            except Exception as e:
                logger.error(f"TTS error: {e}")
            finally:
                self._tts_finished = True

        # Run TTS in thread so we can monitor for interruption
        tts_t = threading.Thread(target=tts_thread, daemon=True)
        tts_t.start()

        # Monitor for user speech interruption
        chunk_duration = 0.1
        start_time = time.time()

        while not self._tts_finished and self.running:
            if self._detect_user_speech():
                logger.info("Interruzione rilevata durante TTS")
                self._interrupted = True
                self.tts_engine.stop()
                tts_t.join(timeout=1.0)
                # Disconnect callbacks
                try:
                    self.tts_engine.disconnect('started-word', on_word)
                    self.tts_engine.disconnect('finished-utterance', on_end)
                except:
                    pass
                return True

            time.sleep(chunk_duration)

            if time.time() - start_time > 30:
                logger.warning("TTS timeout")
                self.tts_engine.stop()
                break

        tts_t.join(timeout=1.0)

        # Disconnect callbacks
        try:
            self.tts_engine.disconnect('started-word', on_word)
            self.tts_engine.disconnect('finished-utterance', on_end)
        except:
            pass

        return self._interrupted

    def _speak_interruptible_cloned(self, text: str) -> bool:
        self._interrupted = False
        self._tts_finished = False
        self._set_state(VoiceState.SPEAKING)

        def on_done():
            self._tts_finished = True

        self._cloned_voice.speak(text, on_finish=on_done)

        start_time = time.time()
        while not self._tts_finished and self.running:
            if self._detect_user_speech():
                logger.info("Interruzione rilevata durante TTS")
                self._interrupted = True
                self._cloned_voice.stop()
                return True

            time.sleep(0.1)

            if time.time() - start_time > self.config.tts_max_speak_seconds:
                logger.warning("TTS timeout")
                self._cloned_voice.stop()
                break

        return self._interrupted

    def _detect_user_speech(self) -> bool:
        """Quick VAD check - returns True if user is speaking."""
        if not self.audio_stream:
            return False

        try:
            chunk_size = int(self.config.sample_rate * 0.1)  # 100ms = 1600 samples
            data = self.audio_stream.read(chunk_size, exception_on_overflow=False)
            if isinstance(data, tuple):
                audio_chunk = data[0]
            else:
                audio_chunk = data
            if isinstance(audio_chunk, bytes):
                audio_chunk = np.frombuffer(audio_chunk, dtype=np.int16)
            elif not isinstance(audio_chunk, np.ndarray):
                audio_chunk = np.array(audio_chunk, dtype=np.int16)
            if audio_chunk.ndim > 1:
                audio_chunk = audio_chunk.flatten()
            audio_chunk = audio_chunk.astype(np.float32) / 32768.0

            rms = np.sqrt(np.mean(audio_chunk ** 2))
            return rms > self.config.silence_threshold * 1.5
        except:
            return False

    def _record_until_silence(self) -> Optional[np.ndarray]:
        """Record audio until silence detected (end of speech)."""
        self._set_state(VoiceState.LISTENING)

        audio_buffer = []
        silent_chunks = 0
        chunk_duration = 0.08  # 80ms = 1280 samples at 16kHz
        max_silent_chunks = int(self.config.silence_duration / chunk_duration)
        max_chunks = int(self.config.max_recording_duration / chunk_duration)
        chunk_count = 0

        try:
            # Use existing audio_stream (already started in voice_loop)
            if not self.audio_stream:
                logger.error("No audio stream available for recording")
                return None

            while self.running and chunk_count < max_chunks:
                try:
                    # Read 1280 samples (80ms) directly
                    data = self.audio_stream.read(1280)
                    if isinstance(data, tuple):
                        chunk = data[0]
                    else:
                        chunk = data

                    if isinstance(chunk, bytes):
                        chunk = np.frombuffer(chunk, dtype=np.int16)
                    elif not isinstance(chunk, np.ndarray):
                        chunk = np.array(chunk, dtype=np.int16)

                    # Convert to float32 for Whisper
                    chunk_float = chunk.astype(np.float32) / 32768.0
                    audio_buffer.append(chunk_float.flatten())

                    # VAD - check RMS on float32
                    rms = np.sqrt(np.mean(chunk_float ** 2))
                    if rms < self.config.silence_threshold:
                        silent_chunks += 1
                        if silent_chunks >= max_silent_chunks:
                            logger.debug("Silenzio rilevato - fine frase")
                            break
                    else:
                        silent_chunks = 0

                    chunk_count += 1

                except Exception as e:
                    logger.debug(f"Read error: {e}")
                    continue

        finally:
            # Don't stop the stream - wake word loop needs it!
            pass

        if audio_buffer:
            return np.concatenate(audio_buffer)
        return None

    # ============================================================
    # PUBLIC API
    # ============================================================

    def start(self) -> bool:
        """Start voice assistant."""
        if self.running:
            return True

        if not self.initialize():
            logger.error("❌ Inizializzazione fallita")
            return False

        self.running = True

        # Start voice loop in background thread
        self.processing_thread = threading.Thread(target=self.voice_loop, daemon=True)
        self.processing_thread.start()

        logger.info("🎤 Voice Assistant: ATTIVO (wake word + hotkey)")
        return True

    def stop(self) -> None:
        """Stop voice assistant."""
        self.running = False

        if self.audio_stream:
            self.audio_stream.stop()
            self.audio_stream.close()

        if self.tts_engine:
            self.tts_engine.stop()

        if self._cloned_voice is not None:
            self._cloned_voice.stop()

        if self.porcupine:
            self.porcupine.delete()

        if self.openwakeword_model:
            # OpenWakeWord model cleanup (if needed)
            self.openwakeword_model = None

        logger.info("🛑 Voice Assistant fermato")

    def trigger_listen(self) -> None:
        """Manually trigger a listen-speak cycle (for hotkey binding)."""
        if self.state == VoiceState.IDLE:
            threading.Thread(target=self._handle_voice_interaction, daemon=True).start()


# ============================================================
# HOTKEY SUPPORT (macOS/Linux)
# ============================================================

class HotkeyListener:
    """Global hotkey listener for push-to-talk."""

    def __init__(self, voice_assistant: VoiceAssistant, hotkey: str = "f13"):
        self.voice = voice_assistant
        self.hotkey = hotkey
        self.running = False
        self.listener_thread = None

    def start(self) -> None:
        """Start listening for hotkey."""
        self.running = True
        self.listener_thread = threading.Thread(target=self._listen, daemon=True)
        self.listener_thread.start()
        logger.info(f"⌨️ Hotkey listener avviato: {self.hotkey}")

    def stop(self) -> None:
        self.running = False

    def _listen(self) -> None:
        """Platform-specific hotkey listening."""
        system = sys.platform

        if system == "darwin":  # macOS
            self._listen_macos()
        elif system.startswith("linux"):
            self._listen_linux()
        else:
            logger.warning(f"Hotkey non supportato su {system}")

    def _listen_macos(self) -> None:
        """Listen for hotkey on macOS using Quartz."""
        try:
            from Quartz import (
                CGEventTapCreate, kCGEventKeyDown, kCGHeadInsertEventTap,
                CGEventGetIntegerValueField, kCGKeyboardEventKeycode,
                CFMachPortCreateRunLoopSource, CFRunLoopAddSource, CFRunLoopGetCurrent,
                kCFRunLoopCommonModes, CGEventTapEnable
            )

            # Key codes: F13=105, F14=107, F15=113, F16=106, F17=64, F18=79, F19=80
            keycode_map = {"f13": 105, "f14": 107, "f15": 113, "f16": 106, "f17": 64, "f18": 79, "f19": 80}
            target_keycode = keycode_map.get(self.hotkey.lower(), 105)

            def callback(proxy, event_type, event, refcon):
                keycode = CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode)
                if keycode == target_keycode:
                    refcon.trigger_listen()
                return event

            tap = CGEventTapCreate(
                0, kCGHeadInsertEventTap, 0,
                1 << kCGEventKeyDown, callback, self.voice
            )

            if tap:
                run_loop_source = CFMachPortCreateRunLoopSource(None, tap, 0)
                CFRunLoopAddSource(CFRunLoopGetCurrent(), run_loop_source, kCFRunLoopCommonModes)
                CGEventTapEnable(tap, True)
                logger.info("✅ Hotkey macOS attivo")

                # Keep running
                import CoreFoundation
                while self.running:
                    CoreFoundation.CFRunLoopRunInMode(kCFRunLoopCommonModes, 0.1, False)
        except Exception as e:
            logger.error(f"❌ Errore hotkey macOS: {e}")

    def _listen_linux(self) -> None:
        """Listen for hotkey on Linux using pynput or evdev."""
        try:
            from pynput import keyboard

            key_map = {"f13": keyboard.Key.f13, "f14": keyboard.Key.f14,
                       "f15": keyboard.Key.f15, "f16": keyboard.Key.f16}
            target_key = key_map.get(self.hotkey.lower(), keyboard.Key.f13)

            def on_press(key):
                if key == target_key:
                    self.voice.trigger_listen()

            with keyboard.Listener(on_press=on_press) as listener:
                while self.running:
                    time.sleep(0.1)
                listener.stop()
        except Exception as e:
            logger.error(f"❌ Errore hotkey Linux: {e}")


# ============================================================
# STANDALONE TEST
# ============================================================

def dummy_handler(text: str, context: Dict) -> str:
    """Dummy handler for testing."""
    return f"Hai detto: {text}"


async def main():
    """Test function."""
    config = VoiceConfig(
        stt_model="base",
        stt_language="it",
        wake_word_enabled=False,
    )

    va = VoiceAssistant(config, dummy_handler)

    # Set up state callback for visual feedback
    def on_state(state):
        icons = {"idle": "🔘", "listening": "🔴", "processing": "🧠", "speaking": "🔊", "error": "❌"}
        print(f"\r{icons.get(state.value, '❓')} Stato: {state.value}", end="", flush=True)

    va.on_state_change = on_state

    if va.start():
        print("\n🎤 Voice Assistant pronto!")
        print("Premi Ctrl+C per uscire")
        print("Chiama va.trigger_listen() per testare (o usa hotkey F13)")

        # Test manual trigger after 2 seconds
        await asyncio.sleep(2)
        va.trigger_listen()

        try:
            while True:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            print("\n🛑 Arresto...")
        finally:
            va.stop()


if __name__ == "__main__":
    asyncio.run(main())