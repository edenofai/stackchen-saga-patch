import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.tools import BaseTool

from stackchan.camera import CAMERA
from stackchan.settings import Tools
from stackchan.tools import (
    ALL_DEVICE_TOOLS,
    CAMERA_INSTRUCTIONS,
    GOODBYE_INSTRUCTIONS,
    HEAD,
    NATIVE_GESTURES,
    REGISTRY,
    SEARCH_INSTRUCTIONS,
    Toolbox,
    camera,
    emotion,
    head,
    search,
    system_prompt,
    tool_specs,
)


class ToolsArchitectureTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.device = SimpleNamespace(
            tools={HEAD, CAMERA, *NATIVE_GESTURES.values()},
            read=AsyncMock(return_value={"state": "done"}),
            rpc=AsyncMock(return_value={"moved": True}),
            send=AsyncMock(),
            note_activity=lambda: None,
            goodbye=False,
            camera=SimpleNamespace(take_photo=AsyncMock(return_value=b"jpeg-bytes")),
        )
        self.prompts = {"personality": "Test persona.", "system/spoken": "Speak plainly."}
        self.search = AsyncMock(return_value={"answer": "Sunny.", "sources": []})

    async def test_langchain_tools_are_native_base_tools(self):
        toolbox = Toolbox(self.device, self.prompts, self.search)
        bound = toolbox.langchain_tools()
        self.assertTrue(bound)
        self.assertTrue(all(isinstance(tool, BaseTool) for tool in bound))
        by_name = {tool.name: tool for tool in bound}
        self.assertEqual(
            list(by_name),
            ["show_emotion", "end_conversation", "search_web", "look", "nod", "shake_head", "take_photo"],
        )

        self.assertEqual(await by_name["show_emotion"].ainvoke({"emotion": "happy"}),
                         {"sent": "happy", "message": emotion.SUCCESS_MESSAGE.format(emotion="happy")})
        self.assertEqual(await by_name["look"].ainvoke({"yaw": -10, "pitch": 20}),
                         {"moved": True, "message": head.LOOK_SUCCESS_MESSAGE.format(yaw=-10, pitch=20)})
        photo_reply = await by_name["take_photo"].ainvoke({})
        self.assertTrue(photo_reply["success"])
        self.assertEqual(photo_reply["message"], camera.SUCCESS_MESSAGE)
        self.assertTrue(toolbox.ctx.latest_photo.startswith("data:image/jpeg;base64,"))
        self.assertEqual(await by_name["search_web"].ainvoke({"query": "weather"}),
                         {"answer": "Sunny.", "sources": [], "message": search.SUCCESS_MESSAGE})
        self.assertTrue((await by_name["end_conversation"].ainvoke({}))["success"])
        self.assertTrue(self.device.goodbye)

    async def test_grouped_gestures_toggle_controls_nod_and_shake_head(self):
        enabled = Tools(gestures=False)
        toolbox = Toolbox(self.device, self.prompts, self.search, enabled=enabled)
        names = [tool.name for tool in toolbox.langchain_tools()]
        self.assertNotIn("nod", names)
        self.assertNotIn("shake_head", names)
        self.assertIn("look", names)

        preview_names = [
            spec["name"] for spec in tool_specs(search=True, device_tools=ALL_DEVICE_TOOLS, enabled=enabled)
        ]
        self.assertNotIn("nod", preview_names)
        self.assertNotIn("shake_head", preview_names)
        self.assertIn("look", preview_names)

        for name in ("nod", "shake_head"):
            result, image = await toolbox.call(name, "{}")
            self.assertIn("error", result)
            self.assertIsNone(image)
        self.device.read.assert_not_awaited()

    async def test_disabled_tools_omit_instructions_and_reject_calls(self):
        enabled = Tools(search_web=False, take_photo=False, end_conversation=False)
        toolbox = Toolbox(self.device, self.prompts, self.search, enabled=enabled)
        names = [tool.name for tool in toolbox.langchain_tools()]
        self.assertEqual(names, ["show_emotion", "look", "nod", "shake_head"])

        prompt = toolbox.instructions(spoken=True)
        self.assertNotIn(SEARCH_INSTRUCTIONS, prompt)
        self.assertNotIn(CAMERA_INSTRUCTIONS, prompt)
        self.assertNotIn(GOODBYE_INSTRUCTIONS, prompt)
        self.assertEqual(prompt, "Test persona.\n\nSpeak plainly.")
        self.assertEqual(system_prompt(self.prompts, search=True, spoken=False, enabled=enabled), "Test persona.")

        for name, args in (("search_web", '{"query":"hi"}'), ("take_photo", "{}"), ("end_conversation", "{}")):
            result, _ = await toolbox.call(name, args)
            self.assertIn("error", result)
        self.search.assert_not_awaited()
        self.device.camera.take_photo.assert_not_awaited()
        self.assertFalse(self.device.goodbye)

    async def test_validation_errors_report_invalid_fields(self):
        toolbox = Toolbox(self.device, self.prompts, self.search)
        for name, args, expected in (
            ("look", '{"yaw": 0, "pitch": 99}', "pitch"),
            ("look", '{"yaw": true, "pitch": 20}', "yaw"),
            ("show_emotion", '{"emotion": "confused"}', "emotion"),
            ("nod", '{"speed": "fast"}', "speed"),
            ("search_web", '{"query": "   "}', "short, specific"),
            ("search_web", '{"query": "' + "x" * 401 + '"}', "short, specific"),
        ):
            with self.subTest(name=name, args=args):
                result, _ = await toolbox.call(name, args)
                self.assertIn("error", result)
                self.assertIn(expected, result["error"])
        self.device.rpc.assert_not_awaited()
        self.device.read.assert_not_awaited()
        self.device.send.assert_not_awaited()

    async def test_device_errors_return_structured_error_via_langchain_ainvoke(self):
        toolbox = Toolbox(self.device, self.prompts, self.search)
        look_tool = {t.name: t for t in toolbox.langchain_tools()}["look"]

        rejected = {"isError": True, "content": [{"type": "text", "text": "Move rejected"}]}
        self.device.rpc.return_value = rejected
        self.assertEqual(await look_tool.ainvoke({"yaw": 0, "pitch": 20}), rejected)

        self.device.rpc.side_effect = TimeoutError()
        self.assertEqual(
            await look_tool.ainvoke({"yaw": 0, "pitch": 20}),
            {"error": "Device did not acknowledge the requested action in time"},
        )

        self.device.rpc.side_effect = ValueError("bad angle")
        self.assertEqual(await look_tool.ainvoke({"yaw": 0, "pitch": 20}), {"error": "bad angle"})

        # CancelledError must still unwind cleanly on aborts.
        self.device.rpc.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await look_tool.ainvoke({"yaw": 0, "pitch": 20})

    def test_registry_settings_match_settings_model(self):
        self.assertEqual({entry.setting for entry in REGISTRY}, set(Tools.model_fields))

    def test_all_tools_disabled_produces_empty_toolset(self):
        disabled = Tools(**dict.fromkeys(Tools.model_fields, False))
        toolbox = Toolbox(self.device, self.prompts, self.search, enabled=disabled)
        self.assertEqual(toolbox.langchain_tools(), [])
        self.assertEqual(toolbox.specs(), [])
        self.assertEqual(tool_specs(search=True, device_tools=ALL_DEVICE_TOOLS, enabled=disabled), [])
        self.assertEqual(toolbox.instructions(spoken=True), "Test persona.\n\nSpeak plainly.")

    async def test_failed_take_photo_clears_previous_turns_photo(self):
        toolbox = Toolbox(self.device, self.prompts, self.search)
        photo_tool = {t.name: t for t in toolbox.langchain_tools()}["take_photo"]

        # Turn 1 succeeds and stores latest_photo.
        first = await photo_tool.ainvoke({})
        self.assertTrue(first["success"])
        self.assertIsNotNone(toolbox.ctx.latest_photo)

        # Duplicate call in the same turn preserves latest_photo.
        dup = await photo_tool.ainvoke({})
        self.assertIn("error", dup)
        self.assertIsNotNone(toolbox.ctx.latest_photo)

        # Turn 2 fails: stale Turn 1 photo must be cleared so middleware doesn't attach it to the error.
        toolbox.begin_turn()
        self.device.camera.take_photo.side_effect = TimeoutError()
        failed = await photo_tool.ainvoke({})
        self.assertIn("error", failed)
        self.assertIsNone(toolbox.ctx.latest_photo)


if __name__ == "__main__":
    unittest.main()
