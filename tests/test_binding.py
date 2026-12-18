"""Account isolation and loopback panel contract, using synthetic stores."""

import json
import asyncio
import importlib
import sys
import types
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from memory.binding import describe, owner_directory, read_core
from memory.core import Core, DEMO_FACTS
from memory.hooks.atoms import AtomStore
from panel import server


class BindingTests(unittest.TestCase):
    def test_plugin_hooks_and_dashboard_read_the_same_store(self):
        fake_api = types.ModuleType('astrbot.api')
        fake_api.logger = types.SimpleNamespace(
            info=lambda *a, **k: None, warning=lambda *a, **k: None,
            error=lambda *a, **k: None, debug=lambda *a, **k: None)
        events = types.ModuleType('astrbot.api.event')
        def decorator(*args, **kwargs):
            return lambda fn: fn
        events.filter = types.SimpleNamespace(EventMessageType=types.SimpleNamespace(ALL=0),
            event_message_type=decorator, on_llm_request=decorator, on_llm_response=decorator,
            command=decorator)
        events.AstrMessageEvent = object
        stars = types.ModuleType('astrbot.api.star')
        stars.Context = object
        stars.Star = type('Star', (), {'__init__': lambda self, context: None})
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {
            'astrbot.api': fake_api, 'astrbot.api.event': events, 'astrbot.api.star': stars,
        }), patch.object(sys, 'path', [str(Path(__file__).resolve().parents[2]), *sys.path]):
            stars.StarTools = types.SimpleNamespace(get_data_dir=lambda _: tmp)
            plugin = importlib.import_module('astrbot_plugin_companion.main')
            routes = {}
            context = types.SimpleNamespace(register_web_api=lambda k, f, methods, _: routes.update({k: (f, methods)}))
            msg = types.SimpleNamespace(get_sender_id=lambda: '10001', get_platform_id=lambda: 'test', is_private_chat=lambda: True,
                get_message_str=lambda: '我喜欢吃苹果', unified_msg_origin='test:private:10001',
                message_obj=types.SimpleNamespace(message_id='1', timestamp=1700000000))
            with patch.object(plugin, 'heartbeat_start', return_value=(None, threading.Event())):
                for ids, state in [('', 'unbound'), ('10001,20002', 'multiple'), ('10001', 'bound'), ('20002', 'bound')]:
                    app = plugin.CompanionPlugin(context, dict(owner_ids=ids, owner_platform_id='test', panel_enabled=False, demo_mode=False))
                    other = types.SimpleNamespace(**{**vars(msg), 'get_platform_id': lambda: 'other'})
                    asyncio.run(app.remember_reply(other, types.SimpleNamespace(completion_text='好的')))
                    if app.memory_core:
                        self.assertEqual(0, app.memory_core.count())
                    asyncio.run(app.remember_reply(msg, types.SimpleNamespace(completion_text='好的')))
                    route, methods = routes['/astrbot_plugin_companion/memory-binding']
                    data = asyncio.run(route())['data']
                    self.assertEqual(['GET'], methods)
                    self.assertEqual(state, data['binding']['status'])
                    self.assertEqual(ids == '10001', bool(data['binding']['last_write_at']))
                    self.assertFalse((Path(tmp) / 'exports/memory_export.json').exists())
                    if ids == '10001':
                        self.assertEqual(1, app.memory_core.count())
                    elif ids == '20002':
                        self.assertEqual(0, app.memory_core.count())
                    else:
                        self.assertFalse((Path(tmp) / 'memory').exists())
                    asyncio.run(app.terminate())

    def test_old_database_needs_permanent_attribution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = Core(root, demo=True)
            old.remember('synthetic legacy fact')
            with self.assertRaises(ValueError):
                owner_directory(root, 'new')
            new = Core(owner_directory(root, 'new', 'old'))
            self.assertEqual((None, []), read_core(new.db_path, rows=True))
            self.assertEqual(root, owner_directory(root, 'old'))
            self.assertNotEqual(root, owner_directory(root, 'new', 'new'))
            last, rows = read_core(old.db_path, rows=True)
            self.assertEqual(['synthetic legacy fact'], [row['text'] for row in rows])
            self.assertIsNone(last)
            self.assertEqual(len(DEMO_FACTS) + 1, old.count())

    def test_writes_appear_in_current_owner_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = Core(owner_directory(root, '12345'))
            b = Core(owner_directory(root, '67890'))
            atoms = AtomStore(a.db_path)
            with patch('memory.hooks.atoms.time.time', return_value=1700000000):
                self.assertTrue(atoms.remember('synthetic live fact', 'event1', 100))
            public = describe(('12345',), True, 'core', False, True)
            with patch.object(server, 'MEMORY_BINDING', public), patch.object(server, 'BOUND_DB', a.db_path):
                payload = server.build_memory(time.time())
                self.assertEqual(['synthetic live fact'], [i['text'] for i in payload['items']])
                self.assertEqual('***45', payload['binding']['owner_mask'])
                stamp = payload['binding']['last_write_at']
                self.assertNotIn('12345', json.dumps(payload['binding']))
                self.assertIsNone(atoms.remember('duplicate', 'event1', 101))
                self.assertEqual(stamp, read_core(a.db_path)[0])
            self.assertEqual((None, []), read_core(b.db_path, rows=True))

    def test_fail_closed_and_demo_ignore_existing_export(self):
        for ids, enabled, backend, external, demo, status, source in (
            ((), True, 'core', False, False, 'unbound', 'none'),
            (('a', 'b'), True, 'core', False, True, 'multiple', 'none'),
            (('a',), False, 'core', False, True, 'disabled', 'none'),
            ((), True, 'core', False, True, 'unbound', 'demo'),
            (('a',), True, 'http', False, False, 'external', 'external'),
        ):
            binding = describe(ids, enabled, backend, external, demo)
            with patch.object(server, 'MEMORY_BINDING', binding), patch.object(server, 'EXTERNAL_EXPORT', False):
                payload = server.build_memory(time.time())
                self.assertEqual((status, source), (binding['status'], payload['source']))
                self.assertIsNone(payload['binding']['last_write_at'])
                self.assertEqual(len(DEMO_FACTS) if demo and not ids else 0, len(payload['items']))

    def test_http_read_boundary(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'LOGS', Path(tmp)):
            with ThreadingHTTPServer(('127.0.0.1', 0), server.Handler) as srv:
                thread = threading.Thread(target=srv.serve_forever, daemon=True)
                thread.start()
                try:
                    for headers, status in [({}, 200), ({'Origin': 'https://example.invalid'}, 403),
                                            ({'Host': 'other.invalid'}, 403), ({'Forwarded': 'for=remote'}, 403)]:
                        conn = HTTPConnection(*srv.server_address, timeout=2)
                        try:
                            conn.request('GET', '/api/memory', headers=headers)
                            response = conn.getresponse()
                            self.assertEqual(status, response.status)
                            body = response.read()
                            if status == 200:
                                self.assertIn('binding', json.loads(body))
                        finally:
                            conn.close()
                finally:
                    srv.shutdown()
                    thread.join()
