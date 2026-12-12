"""Local backend: WebRTC VAD -> Qwen3-ASR -> LangChain agent on an OpenAI-compatible server -> Kokoro."""

import asyncio
import contextlib
import logging
import time

from aiohttp import ClientError
from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from openai import APIError

from .. import llm
from ..battery import LEVEL_PLACEHOLDER, fill_battery_level
from ..prompts import stamped
from ..settings import settings
from ..status import row
from ..tools import Toolbox
from . import agent, search
from .sentences import Sentences
from .speech import model_name
from .vad import RATE, Endpointer


STEPS = 12  # agent graph steps per reply: about five model calls with tool rounds between them
# The firmware sleeps once it has been idle this many seconds with no session open. A robot away this long has
# (on battery) slept, and its next connection, from a tap or the wake word, starts a new, blank conversation.
SLEEP = 300
MODEL_CHECK = 10  # seconds Home reuses the server's answer about the model


def loaded(seconds):
    return None if seconds is None else f"Loaded in {seconds:.1f}s"


class Local:
    mic_rate = RATE  # the endpointer's rate, which Qwen3-ASR also expects
    visemes = True  # Kokoro times every phoneme, so the robot's mouth can follow the words

    def __init__(self, speech, prompts, memory_path):
        self.speech, self.prompts, self.memory_path = speech, prompts, memory_path
        self.stack = contextlib.AsyncExitStack()
        self.search = self.search_provider = None  # the search callable, and the provider it actually uses
        self.search_setting = None  # the web_search setting self.search was made for
        # When Home last asked the server, about which (url, model), and the row it showed.
        self.model_check = (float("-inf"), None, None)

    def current_search(self):
        """The web search settings.local names now, made again once it changes."""
        if settings.local.web_search != self.search_setting:
            self.search_setting = settings.local.web_search
            self.search, self.search_provider = search.make_search(self.search_setting)
        return self.search

    async def start(self):
        self.memory = await self.stack.enter_async_context(AsyncSqliteSaver.from_conn_string(str(self.memory_path)))
        # Per robot: how many conversations it has started, and when it was last connected.
        await self.memory.conn.execute(
            "CREATE TABLE IF NOT EXISTS robots (device TEXT PRIMARY KEY, wakes INTEGER NOT NULL, seen REAL NOT NULL)")
        await self.speech.load()

    async def stop(self):
        await self.stack.aclose()

    async def battery_speech(self, instructions, facts, level):
        instructions += (f"\nWrite {LEVEL_PLACEHOLDER} exactly once in the opening sentence in place of the whole "
                         f"battery percentage, including the unit. Example: I only have {LEVEL_PLACEHOLDER} battery left.")
        async with agent.chat_model(settings.local) as chat:
            reply = await chat.ainvoke([SystemMessage(instructions), HumanMessage(facts)])  # no history or tools
        line = fill_battery_level(level, reply.text.strip())
        pcm, _ = await self.speech.synthesize(line, "english", mouth_cues=False)
        return line, pcm

    async def describe(self):
        """The rows Home shows about this backend."""
        if settings.tools.search_web:
            self.current_search()
            fallback = self.search_provider != self.search_setting  # Tavily chosen without its key
            search_row = row("Web search", search.LABELS[self.search_provider],
                             "TAVILY_API_KEY is not set in .env" if fallback else None, problem=fallback)
        else:
            search_row = row("Web search", "Disabled")
        return [row("Mode", "Local"), await self.model_row(),
                row("Speech recognition", model_name(settings.speech.asr), loaded(self.speech.ready.get("asr"))),
                row("Speech synthesis", model_name(settings.speech.tts), loaded(self.speech.ready.get("tts"))),
                search_row]

    async def model_row(self):
        """The language model and whether its server lists it, asked at most every MODEL_CHECK seconds."""
        url, model = settings.local.base_url, settings.local.model
        asked, asked_about, cached = self.model_check
        if asked_about == (url, model) and time.monotonic() - asked < MODEL_CHECK:
            return cached
        listed = await llm.models(url)
        if listed is None:
            found = row("Language model", model, f"No answer from {url}", problem=True)
        elif model in listed:
            found = row("Language model", model, url)
        else:
            found = row("Language model", model, f"{url} doesn't list it", problem=True)
        self.model_check = (time.monotonic(), (url, model), found)
        return found

    async def session(self, device):
        local = settings.local
        logging.info("Device %s connected to local speech with %s", device.id, local.model)
        thread = await self.wake(device.id)
        try:
            async with agent.chat_model(local) as chat:
                await Conversation(self, device, thread, chat).run()
        finally:
            await self.leave(device.id)

    async def wake(self, device_id):
        """Return the robot's conversation thread: a new, blank one if it has been away long enough to sleep."""
        async with self.memory.lock:
            async with self.memory.conn.execute("SELECT wakes, seen FROM robots WHERE device = ?",
                                                (device_id,)) as rows:
                wakes, seen = await rows.fetchone() or (0, 0.0)
            if time.time() - seen >= SLEEP:
                wakes += 1
                logging.info("Starting conversation %d with device %s", wakes, device_id)
            await self.memory.conn.execute("INSERT OR REPLACE INTO robots VALUES (?, ?, ?)",
                                           (device_id, wakes, time.time()))
            await self.memory.conn.commit()
        return f"{device_id}#{wakes}"

    async def leave(self, device_id):
        """The firmware's sleep countdown starts when the session ends."""
        async with self.memory.lock:
            await self.memory.conn.execute("UPDATE robots SET seen = ? WHERE device = ?", (time.time(), device_id))
            await self.memory.conn.commit()


class Conversation:
    def __init__(self, backend, device, thread, chat):
        self.backend, self.device, self.chat = backend, device, chat
        backend.prompts.reload()  # prompts edited since the last conversation apply from this one
        enabled = settings.tools
        lookup = backend.current_search() if enabled.search_web else None
        self.toolbox = Toolbox(device, backend.prompts, lookup, enabled=enabled)
        self.photo = agent.Photo(self.toolbox.ctx)
        self.system = self.toolbox.instructions(spoken=True)
        self.summary = agent.summarizer(self.chat, backend.prompts["local/memory-summary"])
        # A conversation lasts until the robot sleeps, so it survives reconnects and bridge restarts. One message's
        # tool calls run together, though movements and the photo take turns, in order, in the Toolbox.
        self.config = {"configurable": {"thread_id": thread}, "recursion_limit": STEPS}
        self.vad = Endpointer()
        self.reply = None
        device.turn_busy = lambda: self.reply is not None or bool(self.vad.speech)

    def agent(self):
        return agent.build(self.chat, self.toolbox, self.photo, self.system, self.backend.memory, self.summary)

    async def run(self):
        discovery = asyncio.create_task(self.device.discover())
        try:
            async for kind, data in self.device.events():
                if kind == "listen":
                    self.vad.reset(manual=data == "manual")
                elif kind == "abort":
                    await self.cancel()
                elif kind == "wake":  # the wake word is the user's first line, so StackChan greets back
                    self.reply = asyncio.create_task(self.answer(data, time.perf_counter(), self.reply))
                elif not self.device.speaking:  # the mic is ignored while StackChan talks
                    utterance = self.vad.feed(data) if kind == "audio" else self.vad.flush()
                    if utterance or self.vad.speech:
                        self.device.note_activity()
                    if utterance:  # answer in order, even if the previous turn is still being transcribed
                        self.reply = asyncio.create_task(self.answer(utterance, time.perf_counter(), self.reply))
        finally:
            discovery.cancel()
            await asyncio.gather(discovery, return_exceptions=True)
            await self.cancel()

    async def cancel(self):
        if self.reply:
            self.reply.cancel()
            await asyncio.gather(self.reply, return_exceptions=True)
            self.reply = None
            await agent.close_interrupted_calls(self.agent(), self.config)
        await self.device.stop()

    async def answer(self, utterance, heard_at, previous=None):
        """Reply to an utterance's PCM, or to the words of the English wake word, which the robot recognized."""
        try:
            if previous:
                await asyncio.gather(previous, return_exceptions=True)
            if isinstance(utterance, str):
                text, language = utterance, "english"
            else:
                text, language = await self.backend.speech.transcribe(utterance)
                if not text:
                    return
                logging.info("Heard (%s, ASR %.2fs): %s", language or "?", time.perf_counter() - heard_at, text)
            await self.device.send("stt", text=text)
            await self.device.start_speaking()
            self.toolbox.begin_turn()
            voiced = asyncio.Queue()
            thinking = asyncio.create_task(self.think(text, language, voiced))
            try:
                spoken = []
                while (item := await voiced.get()) is not None:
                    sentence, pcm, cues = item
                    if not spoken:
                        logging.info("First audio %.2fs after speech ended", time.perf_counter() - heard_at)
                    spoken.append(sentence)
                    await self.toolbox.speaking()
                    if settings.speech.show_speech_bubble:
                        await self.device.send("tts", state="sentence_start", text=sentence)
                    await self.device.play(pcm, cues=cues)
                await thinking
            finally:  # wait for LangGraph to save what finished, so an abort can close the rest
                thinking.cancel()
                await asyncio.gather(thinking, return_exceptions=True)
            await self.device.play(b"", flush=True)
            if spoken:
                logging.info("Replied: %s", " ".join(spoken))
            await self.device.stop()
        except (APIError, ClientError, ConnectionError, TimeoutError) as exc:
            logging.warning("Language model request failed: %s", str(exc) or type(exc).__name__)
            await self.device.stop()
        except Exception:  # keep the session alive for the next turn
            logging.exception("Local reply failed")
            await self.device.stop()
        finally:
            if self.reply is asyncio.current_task():
                self.reply = None

    async def think(self, text, language, voiced):
        """Stream the agent's reply, voicing each sentence as soon as it is complete."""
        speech, lines = self.backend.speech, asyncio.Queue()

        async def voice():  # in its own task: LangGraph only starts a tool step once the stream is read again
            while (sentence := await lines.get()) is not None:
                pcm, cues = await speech.synthesize(sentence, language, mouth_cues=self.device.visemes)
                await voiced.put((sentence, pcm, cues))

        def say(sentences):
            for sentence in sentences:
                lines.put_nowait(sentence)

        voicer = asyncio.create_task(voice())
        try:
            sentences, message = Sentences(), None
            heard = HumanMessage(stamped(text, self.device.local_now()))
            async for chunk, meta in self.agent().astream({"messages": [heard]}, self.config, stream_mode="messages"):
                if meta.get("langgraph_node") != "model" or not isinstance(chunk, AIMessageChunk):
                    continue
                if chunk.id != message:  # a new model call after tools: finish the previous one's words
                    say(sentences.flush())
                    message = chunk.id
                say(sentences.feed(chunk.text))
                if chunk.tool_call_chunks:  # words before a tool call are complete: say them while it runs
                    say(sentences.flush())
            say(sentences.flush())
            lines.put_nowait(None)
            await voicer
        finally:
            voicer.cancel()
            voiced.put_nowait(None)
