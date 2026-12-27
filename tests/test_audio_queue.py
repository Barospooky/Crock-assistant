"""Exercise the microphone callback without starting Qt or audio devices."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest


def load_callback():
    source = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source.read_text(encoding="utf-8-sig"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "JarvisLive")
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_enqueue_mic_audio")
    namespace = {"focus": SimpleNamespace(enabled=lambda: False)}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
    return namespace["_enqueue_mic_audio"]


class AudioQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_scheduled_burst_keeps_latest_audio_without_callback_errors(self):
        callback = load_callback()
        queue = asyncio.Queue(maxsize=2)
        owner = SimpleNamespace(out_queue=queue)
        loop = asyncio.get_running_loop()
        errors = []
        old_handler = loop.get_exception_handler()
        loop.set_exception_handler(lambda loop, context: errors.append(context))
        try:
            for value in range(100):
                loop.call_soon_threadsafe(callback, owner, queue, value)
            await asyncio.sleep(0)
            self.assertEqual(errors, [])
            self.assertEqual(queue.qsize(), 2)
            self.assertEqual([queue.get_nowait(), queue.get_nowait()], [98, 99])
            callback(owner, queue, 100)
            self.assertEqual(queue.get_nowait(), 100)
        finally:
            loop.set_exception_handler(old_handler)

    async def test_old_session_callback_is_discarded(self):
        callback = load_callback()
        old_queue = asyncio.Queue(maxsize=1)
        new_queue = asyncio.Queue(maxsize=1)
        callback(SimpleNamespace(out_queue=new_queue), old_queue, b"old audio")
        self.assertTrue(old_queue.empty())
        self.assertTrue(new_queue.empty())
        callback(SimpleNamespace(out_queue=None), None, b"closed")


if __name__ == "__main__":
    unittest.main()
