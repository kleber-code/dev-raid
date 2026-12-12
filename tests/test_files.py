"""Files in the chat: upload any allowed type in any channel, serve only what is in an uploads folder, show it as
attachments, files sent by agents, generated images (OpenRouter mocked) and the phone's side."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import base64, io, json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, files, llm, phone, tools, web   # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
PDF = b"%PDF-1.4\n%test\n"


class Base(unittest.TestCase):
    def setUp(self):
        for f in core.DATA.glob("phone.*"): f.unlink()
        for f in core.TEAMDIR.glob("*.jsonl"): f.unlink()
        self.dir = Path(tempfile.mkdtemp(prefix="devraid-test-proj-", dir=core.DATA)).resolve()
        core.update_projects(lambda db: db.__setitem__("alpha", {"dir": str(self.dir), "alias": "al"}))
        os.environ.pop("TMUX_PANE", None)


class Http(Base):
    def setUp(self):
        super().setUp()
        phone._HITS.clear()
        p = mock.patch.object(web, "check_session", lambda cookie, cfg, cached=True: "ok" if cookie == "sid=admin" else "login")
        p.start(); self.addCleanup(p.stop)
        self.srv = web.make_server(0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_port}"

    def req(self, path, data=None, headers=None):
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k): return None
        r = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        try:
            with urllib.request.build_opener(NoRedirect).open(r, timeout=20) as res: return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as e:
            with e: return e.code, dict(e.headers), e.read()

    def upload(self, project, name, raw, headers=None, path="/api/upload"):
        h = {"Cookie": "sid=admin", "X-Raid": "1", "Content-Type": "application/octet-stream"} if headers is None else headers
        code, _, body = self.req(f"{path}?project={quote(project)}&name={quote(name)}", raw, h)
        return code, json.loads(body or b"{}")

    def get(self, url, headers={"Cookie": "sid=admin"}):
        return self.req(url, headers=headers)

    def phone_headers(self):
        t = phone.claim(phone.create_code("t")["code"])["token"]
        return {"Authorization": "Bearer " + t, "Content-Type": "application/octet-stream"}

    def test_any_type_in_any_channel(self):
        code, r = self.upload("alpha", "Relatório final.pdf", PDF)
        self.assertEqual((code, r["kind"], r["type"], r["name"]), (200, "file", "pdf", "Relatorio-final.pdf"))
        self.assertEqual(Path(r["abs"]).parent, self.dir / ".raid" / "uploads")
        self.assertEqual(Path(r["abs"]).stat().st_mode & 0o111, 0)                    # never executable
        for ch in ("_general", "_deploy"):
            code, r = self.upload(ch, "notes.md", b"# hi")
            self.assertEqual(code, 200)
            self.assertEqual(Path(r["abs"]).parent, core.DATA.resolve() / "uploads" / ch)
            self.assertTrue(r["line"].startswith("[file] /"))
        self.assertEqual(self.upload("main", "a.bin", PNG)[1]["type"], "png")        # an image is told by its content

    def test_upload_refuses(self):
        for name in ("run.sh", "page.html", "x.svg", "noext", "a.exe"):
            self.assertEqual(self.upload("alpha", name, b"<script>")[0], 400, name)
        self.assertEqual(self.upload("alpha", "fake.png", b"<svg onload=1>")[0], 400)
        self.assertEqual(self.upload("alpha", "empty.txt", b"")[0], 400)
        self.assertEqual(self.upload("nope", "a.txt", b"x")[0], 400)
        self.assertEqual(self.upload("_nothing", "a.txt", b"x")[0], 400)
        self.assertEqual(self.upload("../../etc", "a.txt", b"x")[0], 400)
        self.assertEqual(self.upload("alpha", "a.txt", b"x", {"Content-Type": "application/octet-stream", "X-Raid": "1"})[0], 401)
        self.assertEqual(self.upload("alpha", "a.txt", b"x", {"Content-Type": "application/octet-stream", "Cookie": "sid=admin"})[0], 403)
        self.assertEqual(self.upload("alpha", "a.txt&raw=x", b"{}", {"Content-Type": "application/json", "X-Raid": "1",
                                                                  "Cookie": "sid=admin"})[0], 400)
        code, _, _ = self.req("/api/upload?project=alpha&name=a.txt&raw=x", b"{}", {"Content-Type": "application/json", "X-Raid": "1",
                                                                                     "Cookie": "sid=admin"})
        self.assertEqual(code, 400)
        with mock.patch.object(web, "MAX_UPLOAD", 10):
            self.assertEqual(self.upload("alpha", "a.txt", b"x" * 11)[0], 413)
        with mock.patch.object(files, "MAX_UPLOAD", 10):
            self.assertEqual(self.upload("alpha", "a.txt", b"x" * 11)[0], 400)
        self.assertFalse((self.dir / ".raid").exists())

    def test_a_big_upload_is_streamed(self):
        raw = os.urandom(3 * files.CHUNK + 7)
        with mock.patch.object(files, "save", side_effect=AssertionError("whole file in memory")):
            code, r = self.upload("alpha", "clip.mp4", raw)
            self.assertEqual((code, r["bytes"]), (200, len(raw)))
            self.assertEqual(Path(r["abs"]).read_bytes(), raw)
            code, r = self.upload("alpha", "clip.mp4", raw, self.phone_headers(), "/api/phone/upload")
            self.assertEqual((code, r["bytes"]), (200, len(raw)))
        self.assertEqual(list((self.dir / ".raid" / "uploads").glob(".up-*")), [])

    def test_the_disk_is_never_filled(self):
        with mock.patch.object(files, "MIN_FREE", 1 << 60):
            code, r = self.upload("alpha", "a.txt", b"x" * (2 * files.CHUNK))       # refused unread: the answer still arrives
            self.assertEqual(code, 400); self.assertIn("disk space", r["error"])
        self.assertFalse((self.dir / ".raid").exists())

    def test_a_cut_upload_leaves_nothing(self):
        with self.assertRaisesRegex(ValueError, "cut off"):
            files.save_stream("alpha", "a.txt", io.BytesIO(b"x" * 100), 200)
        self.assertEqual([f.name for f in (self.dir / ".raid" / "uploads").iterdir()], [".gitignore"])

    def test_json_stays_small(self):
        with mock.patch.object(files, "MAX_JSON_UPLOAD", 10):
            with self.assertRaisesRegex(ValueError, "25 MB"):
                files.save_base64("alpha", "a.txt", base64.b64encode(b"x" * 11).decode())
            self.assertEqual(self.upload("alpha", "a.txt", b"x" * 11)[0], 200)       # raw is not held to it

    def test_range(self):
        _, r = self.upload("alpha", "a.mp4", b"0123456789")
        auth = {"Cookie": "sid=admin"}
        for asked, code, body, span in (("bytes=2-4", 206, b"234", "bytes 2-4/10"), ("bytes=7-", 206, b"789", "bytes 7-9/10"),
                                        ("bytes=-3", 206, b"789", "bytes 7-9/10"), ("bytes=8-99", 206, b"89", "bytes 8-9/10"),
                                        ("bytes=0-1,4-5", 200, b"0123456789", None), ("lines=1-2", 200, b"0123456789", None)):
            got, h, data = self.get(r["url"], {**auth, "Range": asked})
            self.assertEqual((got, data, h.get("Content-Range"), h["Accept-Ranges"]), (code, body, span, "bytes"), asked)
        got, h, _ = self.get(r["url"], {**auth, "Range": "bytes=10-"})
        self.assertEqual((got, h["Content-Range"]), (416, "bytes */10"))
        self.assertEqual(self.get(r["url"], {"Range": "bytes=0-1"})[0], 401)

    def test_uploads_folder_behind_a_link_is_refused(self):
        outside = Path(tempfile.mkdtemp(prefix="devraid-test-out-"))
        (self.dir / ".raid").symlink_to(outside)
        self.assertEqual(self.upload("alpha", "a.txt", b"x")[0], 400)
        self.assertEqual(list(outside.iterdir()), [])                                # not even an empty folder

    def test_served_safely(self):
        _, img = self.upload("alpha", "shot.png", PNG)
        _, doc = self.upload("alpha", "spec.pdf", PDF)
        code, h, body = self.get(img["url"])
        self.assertEqual((code, body, h["Content-Type"]), (200, PNG, "image/png"))
        self.assertTrue(h["Content-Disposition"].startswith("inline"))
        self.assertEqual((h["X-Content-Type-Options"], h["Content-Security-Policy"]), ("nosniff", "default-src 'none'; sandbox"))
        code, h, body = self.get("/raid" + doc["url"])
        self.assertEqual((code, body), (200, PDF))
        self.assertEqual(h["Content-Disposition"], 'attachment; filename="spec.pdf"')
        self.assertIn("sandbox", h["Content-Security-Policy"])
        self.assertEqual(self.get(img["url"], {})[0], 401)
        self.assertEqual(self.get(img["url"], {"Authorization": "Bearer nope"})[0], 401)

    def test_nothing_else_is_served(self):
        self.upload("alpha", "a.txt", b"x")
        (self.dir / "secret.txt").write_text("secret")
        d = self.dir / ".raid" / "uploads"
        (d / "link.txt").symlink_to(self.dir / "secret.txt")
        (d / "sub").mkdir()
        for fid in ("alpha/../../secret.txt", "alpha/..", "alpha/.gitignore", "alpha/link.txt", "alpha/sub", "alpha/sub/x",
                    "alpha//etc/passwd", "/etc/passwd", "_general/../../projects.json", "nope/a.txt", "a.txt", ""):
            self.assertEqual(self.get("/api/file?id=" + quote(fid, safe=""))[0], 404, fid)

    def test_phone(self):
        ph = self.phone_headers()
        code, r = self.upload("alpha", "from-phone.png", PNG, ph, "/api/phone/upload")
        self.assertEqual((code, r["kind"]), (200, "image"))
        self.assertNotIn("abs", r)
        self.assertEqual(self.get(r["url"], {"Authorization": ph["Authorization"]})[2], PNG)
        data = json.dumps({"project": "general", "name": "a.pdf", "data": base64.b64encode(PDF).decode()}).encode()
        code, _, body = self.req("/api/phone/upload", data, {**ph, "Content-Type": "application/json"})
        self.assertEqual(code, 200)
        self.assertEqual(self.upload("alpha", "a.png", PNG, {"Content-Type": "application/octet-stream"}, "/api/phone/upload")[0], 401)
        self.assertEqual(self.upload("_root", "a.png", PNG, ph, "/api/phone/upload")[0], 400)   # not a phone's channel
        root = files.save("_root", "a.txt", b"x")
        self.assertEqual(self.get(root["url"], {"Authorization": ph["Authorization"]})[0], 404)
        core.team_post("alpha", core.HUMAN, "all", "look\n" + r["line"])
        msg = phone.messages("alpha")[-1]
        self.assertEqual([(a["kind"], a["name"], a["url"]) for a in msg["attachments"]], [("image", "from-phone.png", r["url"])])
        self.assertEqual(next(c for c in phone.channels() if c["id"] == "alpha")["last_text"], "look")


class Chat(Base):
    def test_feed_attachments(self):
        img, doc = files.save("alpha", "shot.png", PNG), files.save("alpha", "spec.pdf", PDF)
        core.team_post("alpha", core.HUMAN, "all", f"see these\n{img['line']}\n{doc['line']}")
        card = crew.feed("alpha")[-1]
        d = card["display"]
        self.assertEqual(d["text"], "see these")
        self.assertEqual([(a["kind"], a["name"], a["size"]) for a in d["attachments"]],
                         [("image", "shot.png", len(PNG)), ("file", "spec.pdf", len(PDF))])
        self.assertIn("[image] ", card["text"])                                      # agents still read the path

    def test_only_uploaded_files_become_attachments(self):
        (self.dir / "x.png").write_bytes(PNG)
        core.team_post("alpha", core.HUMAN, "all", f"[image] /etc/passwd\n[file] {self.dir}/x.png\n[file] {self.dir}/.raid/uploads/gone.pdf")
        d = crew.feed("alpha")[-1]["display"]
        self.assertNotIn("attachments", d)

    def test_report_and_mirror_keep_the_file(self):
        doc = files.save("alpha", "spec.pdf", PDF)
        core.team_post("alpha", "@al", "all", f"ACK\n{doc['line']}")
        for ch in ("alpha", crew.GENERAL):                                           # #main shows the project's copy too
            d = crew.feed(ch)[-1]["display"]
            self.assertEqual((d["kind"], len(d["attachments"])), ("text", 1))

    def test_team_post_files(self):
        (self.dir / "out.csv").write_text("a,b")
        with tempfile.NamedTemporaryFile(suffix=".png", dir="/tmp", delete=False) as t: t.write(PNG)
        self.addCleanup(os.unlink, t.name)
        r = tools.t_team_post({"project": "alpha", "to": "all", "text": "done", "files": [str(self.dir / "out.csv"), t.name]})
        self.assertIn("posted", r)
        d = crew.feed("alpha")[-1]["display"]
        self.assertEqual((d["text"], [a["kind"] for a in d["attachments"]]), ("done", ["file", "image"]))

    def test_agents_send_only_their_own_files(self):
        (self.dir / "ok.txt").write_text("x")
        (self.dir / "sneaky.txt").symlink_to("/etc/hostname")
        (self.dir / "key.pem").write_text("k")
        for bad in ("/etc/hostname", str(self.dir / "sneaky.txt"), str(self.dir / "key.pem"), str(self.dir), str(self.dir / "no.txt")):
            with self.assertRaises(ValueError, msg=bad): files.attach("alpha", [str(self.dir / "ok.txt"), bad])
        self.assertFalse((self.dir / ".raid").exists())                              # all or nothing
        token = core.CALLER.set("luna")
        try:
            with self.assertRaises(ValueError): files.attach("alpha", [str(self.dir / "ok.txt")])
        finally: core.CALLER.reset(token)


class Images(Base):
    def answer(self, message):
        return mock.patch.object(llm.OpenRouter, "_open", return_value=io.BytesIO(json.dumps({"choices": [{"message": message}]}).encode()))

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-test"}); p.start(); self.addCleanup(p.stop)
        self.good = {"images": [{"image_url": {"url": "data:image/png;base64," + base64.b64encode(PNG).decode()}}]}

    def test_tool_generates_and_posts(self):
        with self.answer(self.good) as m:
            r = tools.TOOLS["image_generate"][2]({"project": "alpha", "prompt": "a red fox"})
        body = m.call_args.args[2]
        self.assertEqual((body["modalities"], body["model"]), (["image", "text"], llm.IMAGE_MODEL))
        self.assertEqual(Path(r["path"]).read_bytes(), PNG)
        self.assertEqual(crew.feed("alpha")[-1]["display"]["attachments"][0]["kind"], "image")
        with self.answer(self.good):
            self.assertFalse(tools.t_image_generate({"project": "alpha", "prompt": "x", "post": False})["posted"])
        self.assertEqual(len(crew.feed("alpha")), 1)

    def test_slash_image(self):
        with self.answer(self.good):
            self.assertEqual(crew.chat(crew.GENERAL, "/image a red fox"), "image posted")
        card = crew.feed(crew.GENERAL)[-1]
        self.assertEqual((card["from"], card["display"]["text"]), ("you", "/image a red fox"))
        self.assertEqual(len(card["display"]["attachments"]), 1)
        with self.assertRaises(ValueError): crew.chat("alpha", "/image ")
        self.assertFalse(phone.plain_message("/image a fox"))                        # a phone runs no commands

    def test_bad_answers(self):
        for msg, text in (({"content": "I can't draw that"}, "no image"),
                          ({"images": [{"image_url": {"url": "https://example.com/a.png"}}]}, "no image"),
                          ({"images": [{"image_url": {"url": "data:image/png;base64," + base64.b64encode(b"<svg>").decode()}}]}, "png")):
            with self.answer(msg), self.assertRaisesRegex(ValueError, text):
                files.generate("alpha", "x")
        self.assertFalse((self.dir / ".raid").exists() and list((self.dir / ".raid" / "uploads").glob("*.png")))


if __name__ == "__main__":
    unittest.main()
