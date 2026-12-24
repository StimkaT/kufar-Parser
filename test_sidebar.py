import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class SidebarTests(unittest.IsolatedAsyncioTestCase):
    async def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, "LAYOUT_PATH", Path(tmp) / "folders.json"):
            initial = await app.sidebar()
            self.assertEqual(initial.folders, [])
            state = app.Sidebar(collapsed=True, folders=[
                app.Folder(name="Авто", folded=True, ids=["b", "a"]),
                app.Folder(name="", ids=["c"])])
            saved = await app.save_sidebar(state)
            self.assertEqual(await app.sidebar(), saved)
            with self.assertRaises(app.HTTPException) as stale:
                await app.save_sidebar(initial)
            self.assertEqual(stale.exception.status_code, 409)
            self.assertEqual(await app.sidebar(), saved)

    async def test_duplicate_and_test_profile(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, "LAYOUT_PATH", Path(tmp) / "folders.json"):
            for ids in (["test"], ["b", "b"], ["a"]):
                layout = app.Sidebar(folders=[app.Folder(name="А", ids=["a"]), app.Folder(name="", ids=ids)])
                with self.assertRaises(app.HTTPException) as err:
                    await app.save_sidebar(layout)
                self.assertEqual(err.exception.status_code, 400)
            self.assertFalse(app.LAYOUT_PATH.exists())
