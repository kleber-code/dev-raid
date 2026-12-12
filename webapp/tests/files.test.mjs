// node --test webapp/tests  — attachment sizes and the file lines of a message still being sent.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.location = { pathname: "/raid/" };
const { fileHref, mediaKind, sizeText, withNames } = await import("../src/lib/files.js");

test("an attachment's address follows the page's prefix", () => {
  assert.equal(fileHref("/api/file?id=a%2Fb.pdf"), "/raid/api/file?id=a%2Fb.pdf");
});

test("sizes read short", () => {
  assert.equal(sizeText(12), "12 B");
  assert.equal(sizeText(2048), "2 KB");
  assert.equal(sizeText(3 * 1024 * 1024 + 500000), "3.5 MB");
});

test("file lines show the file's name, not the server path", () => {
  assert.equal(withNames("look\n[file] /srv/p/.raid/uploads/20261212-101500-report.pdf\n[image] /srv/p/.raid/uploads/20261212-101501-2-shot.png"),
    "look\n📎 report.pdf\n📎 shot.png");
});

test("video and audio play in the chat", () => {
  assert.equal(mediaKind("a.MP4"), "video");
  assert.equal(mediaKind("a.opus"), "audio");
  assert.equal(mediaKind("a.pdf"), null);
});
