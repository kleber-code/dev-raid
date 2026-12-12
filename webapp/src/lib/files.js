// Files in the chat: the address of an attachment, sizes, and the message lines a sent file leaves ("[image] /path").
import { base } from "./api.js";

export const MAX_UPLOAD = 500 * 1024 * 1024;
// what the chat plays in place (the browser asks for pieces of it: Range)
export const mediaKind = name => /\.(mp4|m4v|webm|mov|mkv)$/i.test(name) ? "video" : /\.(mp3|m4a|ogg|opus|wav|flac|aac)$/i.test(name) ? "audio" : null;
export const fileHref = url => base + String(url).replace(/^\//, "");       // works behind /raid/ and on the app host
export const sizeText = n => n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${Math.round(n / 1024)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;

const LINE = /^\[(?:image|file)\] \/.*\/(?:\d{8}-\d{6}-(?:\d{1,2}-)?)?([^/]+)$/;
// a message still on its way: the file lines read as names, not as server paths
export const withNames = text => String(text).split("\n").map(l => { const m = l.trim().match(LINE); return m ? "📎 " + m[1] : l; }).join("\n");
