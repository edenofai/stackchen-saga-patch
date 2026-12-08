"""The settings people choose, read from settings.json and checked by pydantic before the bridge starts.

The file sits in the working folder unless STACKCHAN_SETTINGS names another one. Run this module to rewrite
settings.schema.json after changing the models: uv run python -m stackchan.settings
"""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator


FILE = Path(os.environ.get("STACKCHAN_SETTINGS", "settings.json")).resolve()
SCHEMA_REF = "./settings.schema.json"
PATHS = {"prompts": "prompts", "models": "models", "memory": "memory.sqlite"}  # in the folder of settings.json

# What the console's dropdowns offer, also listed as examples in settings.schema.json so editors suggest them.
REALTIME_MODELS = ["gpt-realtime-2.1", "gpt-realtime-2.1-mini", "gpt-realtime-2"]
REALTIME_VOICES = ["marin", "cedar", "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse"]
ASR_MODELS = ["mlx-community/Qwen3-ASR-0.6B-8bit", "mlx-community/Qwen3-ASR-1.7B-8bit"]
TTS_MODELS = ["mlx-community/Kokoro-82M-bf16"]
# A Kokoro voice's first letter is the language it was trained for: af_bella, zf_xiaobei.
KOKORO_VOICES = """
    af_alloy af_aoede af_bella af_heart af_jessica af_kore af_nicole af_nova af_river af_sarah af_sky
    am_adam am_echo am_eric am_fenrir am_liam am_michael am_onyx am_puck am_santa
    bf_alice bf_emma bf_isabella bf_lily bm_daniel bm_fable bm_george bm_lewis
    zf_xiaobei zf_xiaoni zf_xiaoxiao zf_xiaoyi zm_yunjian zm_yunxi zm_yunxia zm_yunyang
    ef_dora em_alex em_santa ff_siwis if_sara im_nicola pf_dora pm_alex pm_santa""".split()


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Server(Section):
    host: str = Field(title="Listen address", description="0.0.0.0 accepts the robot on every LAN interface.")
    port: int = Field(title="Port", ge=1, le=65535,
                      description="HTTP and WebSocket port. The robot's OTA URL must use the same one.")


class Realtime(Section):
    model: str = Field(title="Model", description="OpenAI Realtime model.", examples=REALTIME_MODELS)
    voice: str = Field(title="Voice", description="The voice StackChan speaks with.", examples=REALTIME_VOICES)


class Local(Section):
    base_url: str = Field("http://127.0.0.1:1234/v1", title="Base URL",
                          description="The OpenAI-compatible API address, usually ending in /v1, such as "
                                      "http://127.0.0.1:1234/v1 for LM Studio or http://127.0.0.1:11434/v1 for "
                                      "Ollama. If the server needs a key, set LLM_API_KEY in .env.")
    model: str = Field(title="Model")
    reasoning: Literal["not supported", "none", "low", "medium", "high"] = Field(
        "low", title="Reasoning",
        description="How much the model thinks before it replies. Higher levels think longer. Choose not supported "
                    "for a server that rejects reasoning_effort.")
    web_search: Literal["duckduckgo", "tavily"] = Field(
        "duckduckgo", title="Web search",
        description="Search engine for Local mode. DuckDuckGo needs no API key; Tavily requires TAVILY_API_KEY in .env.")


class Speech(Section):
    asr: str = Field(title="Speech recognition (STT)", examples=ASR_MODELS,
                     description="Qwen3-ASR for MLX. 1.7B hears more accurately than 0.6B but takes longer. A new "
                                 "model loads when the bridge restarts, downloading into models/ the first time.")
    tts: str = Field(title="Speech synthesis (TTS)", description="Kokoro for MLX. A new model loads when the bridge "
                                                                 "restarts.", examples=TTS_MODELS)
    voice: str = Field(title="Voice", description="The Kokoro voice StackChan uses.",
                       examples=KOKORO_VOICES)
    show_speech_bubble: bool = Field(False, strict=True, title="Show speech bubble",
                                     description="Display sentences on the screen as Stackchan speaks.")

    @field_validator("voice")
    @classmethod
    def kokoro_voice_id(cls, voice):
        # Keep accepting unlisted voices from alternate Kokoro model packs.
        if not voice or voice[0] not in "abzefip":
            raise ValueError("Use a Kokoro voice ID such as af_bella")
        return voice


class Tools(Section):
    show_emotion: bool = Field(True, strict=True, title="Show emotion",
                               description="Change the expression on StackChan's screen.")
    look: bool = Field(True, strict=True, title="Look",
                       description="Turn StackChan's head to specific angles.")
    gestures: bool = Field(True, strict=True, title="Gestures",
                           description="Nod and shake StackChan's head.")
    take_photo: bool = Field(True, strict=True, title="Take photo",
                             description="Capture a photo with StackChan's camera.")
    search_web: bool = Field(True, strict=True, title="Web search",
                             description="Look up current public facts online.")
    end_conversation: bool = Field(True, strict=True, title="End conversation",
                                   description="End the session after StackChan says goodbye.")


class Settings(Section):
    """StackChan bridge settings. Secrets stay in .env."""

    model_config = ConfigDict(extra="forbid", title="StackChan settings",
                              json_schema_extra=lambda schema: schema["properties"].update(
                                  {"$schema": {"type": "string"}}))

    server: Server = Field(title="Server", description="Applies when the bridge restarts.")
    realtime: Realtime = Field(title="OpenAI Realtime", description="Used without --local.")
    local: Local = Field(title="Local agent", description="Used with --local: a model on an OpenAI-compatible server.")
    speech: Speech = Field(title="Local speech", description="Used with --local: Qwen3-ASR listens, Kokoro speaks.")
    tools: Tools = Field(default_factory=Tools, title="Tools",
                         description="Enable or disable StackChan's tools. Applies from the next conversation.")
    _root: Path = PrivateAttr(default_factory=Path.cwd)

    def path(self, name):
        """prompts, models or memory, in the folder of settings.json."""
        return self._root / PATHS[name]

    def apply(self, new):
        """Run with new, a saved edit. Each setting is read where it is used, so it applies from its next use: the
        next sentence or conversation. The server and the speech models keep their values until a restart."""
        self.realtime, self.local, self.tools = new.realtime, new.local, new.tools
        self.speech = new.speech.model_copy(update={"asr": self.speech.asr, "tts": self.speech.tts})


class SettingsError(Exception):
    pass


class Invalid(Exception):
    """A rejected edit; errors are [{"path": "server.port", "message": ...}]."""

    def __init__(self, errors):
        super().__init__("; ".join(f"{e['path']}: {e['message']}" if e["path"] else e["message"] for e in errors))
        self.errors = errors


class Conflict(Exception):
    """The file changed since the editor read it."""


def etag(text):
    return '"' + hashlib.sha1(text.encode("utf-8")).hexdigest() + '"'


def write_atomic(file, text):
    """Replace file in one step, so a crash never leaves half a file."""
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=file.parent, prefix=f".{file.name}.",
                                     delete=False) as temp:
        temp.write(text)
    os.replace(temp.name, file)


def problems(error):
    return [{"path": ".".join(str(part) for part in item["loc"]), "message": item["msg"].removeprefix("Value error, ")}
            for item in error.errors()]


def settings_data(data):
    if not isinstance(data, dict):
        return data
    data = {key: value for key, value in data.items() if key != "$schema"}
    speech = data.get("speech")
    if isinstance(speech, dict) and "voices" in speech:
        speech = speech.copy()
        voices = speech.pop("voices")
        if isinstance(voices, dict) and "english" in voices:
            speech.setdefault("voice", voices["english"])  # English was also the fallback voice.
        data["speech"] = speech
    return data


def validate(data):
    try:
        return Settings.model_validate(settings_data(data))
    except ValidationError as exc:
        raise Invalid(problems(exc)) from None


def load(file=FILE):
    file = Path(file)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SettingsError(f"{file} is missing. Run the bridge from the project folder, or set STACKCHAN_SETTINGS.")
    except json.JSONDecodeError as exc:
        raise SettingsError(f"{file} is not valid JSON: {exc}") from None
    try:
        settings = validate(data)
    except Invalid as exc:
        raise SettingsError(f"{file} has invalid settings: {exc}") from None
    settings._root = file.parent
    return settings


def dumps(value, depth=0):
    """JSON with two-space indents, keeping lists and empty objects on one line."""
    if isinstance(value, dict) and value:
        pad = "  " * (depth + 1)
        items = (f"{pad}{json.dumps(key, ensure_ascii=False)}: {dumps(item, depth + 1)}" for key, item in value.items())
        return "{\n" + ",\n".join(items) + "\n" + "  " * depth + "}"
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def schema():
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **Settings.model_json_schema()}


class SettingsFile:
    """settings.json as the admin page edits it: checked by the models, guarded by an ETag, replaced atomically."""

    def __init__(self, file=FILE):
        self.file = Path(file)

    def read(self):
        """Return (settings without $schema, ETag)."""
        text = self.file.read_text(encoding="utf-8")
        data = json.loads(text)
        try:
            data = validate(data).model_dump(mode="json")  # include defaults when editing an older file
        except Invalid:
            data = settings_data(data)  # keep invalid values visible so they can be corrected in the console
        return data, etag(text)

    def save(self, data, if_match):
        """Validate and write data in canonical form; return the new ETag."""
        settings = validate(data)
        text = self.file.read_text(encoding="utf-8")
        if if_match != etag(text):
            raise Conflict()
        try:
            ref = json.loads(text).get("$schema", SCHEMA_REF)
        except (json.JSONDecodeError, AttributeError):
            ref = SCHEMA_REF
        text = dumps({"$schema": ref, **settings.model_dump(mode="json")}) + "\n"
        write_atomic(self.file, text)
        return etag(text)


if __name__ == "__main__":
    target = FILE.with_name("settings.schema.json")
    target.write_text(json.dumps(schema(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {target}")
else:
    try:
        settings = load()
    except SettingsError as exc:
        raise SystemExit(f"stackchan: {exc}") from None
