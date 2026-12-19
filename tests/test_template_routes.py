"""The template editor routes require the dashboard administrator and hot-reload."""

import asyncio
import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class TemplateRouteTests(unittest.TestCase):
    def test_route_admin_check_save_and_reload(self):
        fake_api = types.ModuleType("astrbot.api")
        fake_api.logger = types.SimpleNamespace(
            info=lambda *a, **k: None, warning=lambda *a, **k: None,
            error=lambda *a, **k: None, debug=lambda *a, **k: None)
        events = types.ModuleType("astrbot.api.event")
        def decorator(*args, **kwargs):
            return lambda fn: fn
        events.filter = types.SimpleNamespace(
            EventMessageType=types.SimpleNamespace(ALL=0),
            event_message_type=decorator, on_llm_request=decorator,
            on_llm_response=decorator, command=decorator)
        events.AstrMessageEvent = object
        stars = types.ModuleType("astrbot.api.star")
        stars.Context = object
        stars.Star = type("Star", (), {"__init__": lambda self, context: setattr(self, "context", context)})
        web = types.ModuleType("astrbot.api.web")
        state = {"username": "admin", "plugin_name": "astrbot_plugin_companion", "body": None}
        async def _json():
            return state["body"]
        web.request = types.SimpleNamespace(json=_json, **{})
        tmp_ctx = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_ctx.cleanup)
        tmp = tmp_ctx.name
        sysmods = {"astrbot.api": fake_api, "astrbot.api.event": events,
                   "astrbot.api.star": stars, "astrbot.api.web": web}
        modules_patch = patch.dict(sys.modules, sysmods)
        modules_patch.start(); self.addCleanup(modules_patch.stop)
        path_patch = patch.object(sys, "path", [str(Path(__file__).resolve().parents[2]), *sys.path])
        path_patch.start(); self.addCleanup(path_patch.stop)
        if True:
            stars.StarTools = types.SimpleNamespace(get_data_dir=lambda _: tmp)
            plugin = importlib.import_module("astrbot_plugin_companion.main")
            routes = {}
            def register(route, handler, methods, desc):
                routes[(route, tuple(methods))] = handler
            context = types.SimpleNamespace(
                register_web_api=register,
                get_config=lambda: {"dashboard": {"username": "admin"}})
            app = plugin.CompanionPlugin(context, dict(
                enabled=False, memory_enabled=False, demo_mode=False, panel_enabled=False))
            route = "/astrbot_plugin_companion/templates"
            self.assertIn((route, ("GET",)), routes)
            self.assertIn((route, ("POST",)), routes)

            def call_get(username):
                state["username"] = username
                web.request.username = username
                web.request.plugin_name = "astrbot_plugin_companion"
                return asyncio.run(routes[(route, ("GET",))]())

            def call_post(payload, username="admin"):
                state["username"] = username
                state["body"] = payload
                web.request.username = username
                web.request.plugin_name = "astrbot_plugin_companion"
                return asyncio.run(routes[(route, ("POST",))]())

            self.assertEqual("error", call_get("someone")["status"])
            listed = call_get("admin")
            self.assertEqual("ok", listed["status"], listed)
            data = listed["data"]["files"]["example"]["data"]
            self.assertEqual("default", listed["data"]["files"]["example"]["source"])
            self.assertEqual("error", call_post({"action": "save", "name": "example",
                                                 "data": data}, username="someone")["status"])
            changed = dict(data, name="小夏")
            saved = call_post({"action": "save", "name": "example", "data": changed})
            self.assertEqual("ok", saved["status"], saved)
            self.assertEqual("小夏", app.templates["example"]["name"])
            self.assertEqual("小夏", app.profile["her_name"])
            listed = call_get("admin")
            self.assertEqual("user", listed["data"]["files"]["example"]["source"])
            self.assertEqual("小夏", listed["data"]["files"]["example"]["data"]["name"])
            bad = call_post({"action": "save", "name": "example", "data": dict(changed, age="很久")})
            self.assertEqual("error", bad["status"])
            self.assertEqual("小夏", app.templates["example"]["name"])
            reset = call_post({"action": "reset", "name": "example"})
            self.assertEqual("ok", reset["status"])
            self.assertNotEqual("小夏", app.templates["example"]["name"])
            self.assertEqual("error", call_post({"action": "other", "name": "example"})["status"])
            asyncio.run(app.terminate())


if __name__ == "__main__":
    unittest.main()

