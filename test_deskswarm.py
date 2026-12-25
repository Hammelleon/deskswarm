"""python -m unittest test_deskswarm (из корня проекта)."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

os.environ["DESKSWARM_LANG"] = "ru"  # тесты сверяют русские сообщения
sys.path.insert(0, str(Path(__file__).parent / "deskswarm"))
import agent
import client
from common import collect, fetch, request

KEY = "0123456789abcdef0123"


class Transfer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src, self.dst = Path(self.tmp.name, "src"), Path(self.tmp.name, "dst")
        (self.src / "папка" / "внутри").mkdir(parents=True)
        self.dst.mkdir()
        (self.src / "файл.bin").write_bytes(bytes(range(256)) * 20000)
        (self.src / "папка" / "внутри" / "a.txt").write_text("a")
        self.server = agent.Server(("127.0.0.1", 0), KEY, folder=lambda *_: self.dst, screen=lambda: (1920, 1080))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def put(self, files, key=KEY):
        return request("127.0.0.1", key, {"cmd": "put"}, files, port=self.server.server_address[1])

    def names(self):
        return sorted(p.relative_to(self.dst).as_posix() for p in self.dst.rglob("*") if p.is_file())

    def test_files_and_folders_without_overwrite(self):
        files = collect([self.src / "файл.bin", self.src / "папка"])
        self.put(files)
        self.put(files)
        self.assertEqual(self.names(), ["папка (2)/внутри/a.txt", "папка/внутри/a.txt", "файл (2).bin", "файл.bin"])
        self.assertEqual((self.dst / "файл.bin").read_bytes(), (self.src / "файл.bin").read_bytes())

    def test_wrong_key(self):
        with self.assertRaisesRegex(RuntimeError, "неверный ключ"):
            self.put(collect([self.src / "файл.bin"]), key="f" * 20)
        self.assertEqual(self.names(), [])

    def test_path_escape(self):
        for bad in ("../x", "a/../../x", "C:/x", "a\\..\\x", "/x", "con.txt", "x. "):
            with self.assertRaisesRegex(RuntimeError, "недопустимое имя"):
                self.put([(self.src / "файл.bin", bad)])
        self.assertEqual(self.names(), [])

    def test_pull_only_what_was_grabbed(self):
        port = self.server.server_address[1]
        self.server.grab = lambda fx, fy: [str(self.src / "файл.bin"), str(self.src / "папка")]
        self.assertEqual(fetch("127.0.0.1", KEY, self.dst, port=port), [])  # без захвата не отдаёт ничего
        self.assertEqual(request("127.0.0.1", KEY, {"cmd": "grab", "fx": 0.5, "fy": 0.5}, port=port)["count"], 2)
        fetch("127.0.0.1", KEY, self.dst, port=port)
        self.assertEqual(self.names(), ["папка/внутри/a.txt", "файл.bin"])
        self.assertEqual((self.dst / "файл.bin").read_bytes(), (self.src / "файл.bin").read_bytes())

    def test_info(self):
        info = request("127.0.0.1", KEY, {"cmd": "info"}, port=self.server.server_address[1])
        self.assertEqual((info["width"], info["height"]), (1920, 1080))


class Pairing(unittest.TestCase):
    def test_pin_goes_to_the_pending_request(self):
        calls = []

        def api(method, path, body=None):
            calls.append((path, body))
            if path == "/api/clients/list":
                return {"named_certs": [{"name": "x", "uuid": "old"}, {"name": "чужой", "uuid": "keep"}]}
            return {"pairings": [{"id": "a" * 32}]} if method == "GET" else {"status": True}

        self.assertTrue(agent.submit_pin("1234", "x", api=api))
        self.assertEqual([b for p, b in calls if p == "/api/clients/unpair"], [{"uuid": "old"}])
        self.assertEqual(calls[-1], ("/api/pin", {"pairing_id": "a" * 32, "pin": "1234", "name": "x"}))

    def test_nothing_pending(self):
        self.assertFalse(agent.submit_pin("1234", "x", api=lambda *a: {}, wait=0))


class Layout(unittest.TestCase):
    def test_grid_and_fit(self):
        self.assertEqual(client.tile_rects((0, 0, 3840, 2160), 4),
                         [(0, 0, 1920, 1080), (1920, 0, 1920, 1080), (0, 1080, 1920, 1080), (1920, 1080, 1920, 1080)])
        self.assertEqual(client.fit((0, 0, 1000, 1000), 16, 9), (0, 219, 1000, 562))


if __name__ == "__main__":
    unittest.main()
