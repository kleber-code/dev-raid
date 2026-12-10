-- /dev/raid for Neovim (`devraid nvim`): channels on the left; a project opens straight into its agent (the crew's tmux
-- session: the leader's Claude, real colours), Alt+c cycles it to the leader "live" (its transcript: words, tool lines,
-- coloured diffs) and to the project's chat; #main and #deploy are a chat. Fast over ssh/mosh. Everything comes from
-- `devraid view` (the same view model as the TUI and the web app). Self-contained: no plugin manager, Neovim >= 0.10.

local RAID = vim.env.RAIDPOINT_BIN or "devraid"
local SOCKET = vim.env.RAIDPOINT_SOCKET or "tp"
local ns = vim.api.nvim_create_namespace("raid")

-- ---------------------------------------------------------------- look: dark, calm, coloured (Catppuccin Mocha)
local C = { base = "#1e1e2e", mantle = "#181825", crust = "#11111b", s0 = "#313244", s1 = "#45475a", ov = "#6c7086",
            sub = "#a6adc8", text = "#cdd6f4", blue = "#89b4fa", mauve = "#cba6f7", green = "#a6e3a1", yellow = "#f9e2af",
            red = "#f38ba8", peach = "#fab387", teal = "#94e2d5", pink = "#f5c2e7", sky = "#89dceb", lav = "#b4befe" }

vim.o.termguicolors = true
vim.cmd("highlight clear")
local function hl(g, o) vim.api.nvim_set_hl(0, g, o) end
hl("Normal", { fg = C.text, bg = C.base }); hl("NormalNC", { fg = C.text, bg = C.base })
hl("NormalFloat", { fg = C.text, bg = C.mantle }); hl("FloatBorder", { fg = C.s1, bg = C.mantle })
hl("WinSeparator", { fg = C.s0, bg = C.base }); hl("EndOfBuffer", { fg = C.base })
hl("StatusLine", { fg = C.sub, bg = C.mantle }); hl("StatusLineNC", { fg = C.ov, bg = C.mantle })
hl("CursorLine", { bg = C.s0 }); hl("Visual", { bg = C.s1 }); hl("Pmenu", { fg = C.text, bg = C.mantle })
hl("PmenuSel", { fg = C.base, bg = C.blue, bold = true }); hl("Search", { fg = C.base, bg = C.yellow })
hl("RaidSide", { fg = C.sub, bg = C.mantle }); hl("RaidSideSel", { fg = C.text, bg = C.s0, bold = true })
hl("RaidHead", { fg = C.ov, bg = C.mantle, bold = true }); hl("RaidBrand", { fg = C.mauve, bg = C.mantle, bold = true })
hl("RaidUnread", { fg = C.text, bg = C.mantle, bold = true }); hl("RaidDot", { fg = C.pink, bg = C.mantle })
-- status: red needs you · yellow waiting for you · green working · muted green idle · grey asleep
hl("RaidWork", { fg = C.green, bg = C.mantle, bold = true }); hl("RaidIdle", { fg = "#6f9a6c", bg = C.mantle })
hl("RaidSleep", { fg = C.ov, bg = C.mantle }); hl("RaidOff", { fg = C.red, bg = C.mantle })
hl("RaidWait", { fg = C.yellow, bg = C.mantle }); hl("RaidAttn", { fg = C.red, bg = C.mantle, bold = true })
hl("RaidTime", { fg = C.ov }); hl("RaidSys", { fg = C.ov, italic = true }); hl("RaidMention", { fg = C.blue, bold = true })
hl("RaidOk", { fg = C.green, bold = true }); hl("RaidBad", { fg = C.red, bold = true }); hl("RaidWarn", { fg = C.yellow, bold = true })
hl("RaidAll", { fg = C.peach, bold = true }); hl("RaidTag", { fg = C.sub, bg = C.s0, bold = true })
hl("RaidInput", { fg = C.text, bg = C.s0 }); hl("RaidPrompt", { fg = C.mauve, bg = C.s0, bold = true })
hl("RaidStatusCh", { fg = C.base, bg = C.mauve, bold = true }); hl("RaidStatusDim", { fg = C.ov, bg = C.mantle })
hl("RaidStatusWarn", { fg = C.base, bg = C.peach, bold = true })
hl("RaidTool", { fg = C.sub }); hl("RaidToolIcon", { fg = C.blue }); hl("RaidToolDiff", { fg = C.peach })
hl("RaidToolErr", { fg = C.red }); hl("RaidResult", { fg = C.ov }); hl("RaidAdd", { fg = C.green, bg = "#26332b" })
hl("RaidDel", { fg = C.red, bg = "#3a2630" }); hl("RaidHunk", { fg = C.blue }); hl("RaidCode", { fg = C.text, bg = C.crust })
hl("RaidQuestion", { fg = C.red, bold = true }); hl("RaidWorking", { fg = C.green, italic = true })
hl("RaidAsk", { fg = C.yellow, bg = "#3a3426", bold = true }); hl("RaidField", { fg = C.ov, bold = true })
hl("RaidReact", { fg = C.ov, italic = true }); hl("RaidInfo", { fg = C.blue, bold = true }); hl("Folded", { fg = C.sub })

vim.o.number = false; vim.o.relativenumber = false; vim.o.signcolumn = "no"; vim.o.showmode = false
vim.o.laststatus = 3; vim.o.mouse = "a"; vim.o.fillchars = "vert:│,eob: "; vim.o.cmdheight = 1
vim.o.shortmess = vim.o.shortmess .. "IcF"; vim.o.ruler = false; vim.o.showcmd = false; vim.o.swapfile = false
vim.g.mapleader = " "

-- ---------------------------------------------------------------- state
local S = { channels = {}, by_id = {}, cur = "_general", seen = {}, last = {}, chat = {}, term = {}, live = {},
            mode = {}, pending = 0, side_map = {}, side_win = nil, main_win = nil, in_win = nil, in_buf = nil }

-- one colour per agent in every client: the slot rule of raidpoint/palette.py (docs/agent-colors.md), same pinned
-- answers (tests/test_palette.py). Temporary Catppuccin values, as in the web app, until Luna's agent-colors.json.
local FIXED = { human = "human", kleber = "human", you = "human", luna = "luna", suna = "luna", crew = "system", system = "system" }
local LEADERS = { raid = 0, satela = 2, scm = 4, ["suna-dev"] = 6, launcher = 8 }
-- from webapp/src/design/agent-colors.json (Luna's shared agent colours, dark theme)
local SLOT_COLORS = { ["agent-0"] = "#93b4ff", ["agent-1"] = "#ff9d8a", ["agent-2"] = "#7fd7a0", ["agent-3"] = "#e9c46a", ["agent-4"] = "#ffb27a", ["agent-5"] = "#74d3e8", ["agent-6"] = "#c4a6ff", ["agent-7"] = "#f19be6", ["agent-8"] = "#66d9c8", ["agent-9"] = "#c3d56b", ["agent-10"] = "#aeacff", ["agent-11"] = "#9fc3e6", ["human"] = "#f2f2ef", ["luna"] = "#ff8a33", ["system"] = "#aeaeaa" }
local function slot(n)
  local k = vim.trim(n or ""):gsub("^@+", ""):lower()
  if FIXED[k] then return FIXED[k] end
  if LEADERS[k] then return "agent-" .. LEADERS[k] end
  local h = 0x811c9dc5                                   -- FNV-1a 32; the multiply is split so doubles stay exact
  for i = 1, #k do
    h = bit.bxor(h, k:byte(i)) % 2 ^ 32
    h = ((h % 65536) * 0x01000193 + ((math.floor(h / 65536) * 0x01000193) % 65536) * 65536) % 2 ^ 32
  end
  return "agent-" .. (h % 12)
end
local function nick_hl(n)
  return "RaidNick_" .. slot(n):gsub("-", "_")
end
for k, color in pairs(SLOT_COLORS) do hl("RaidNick_" .. k:gsub("-", "_"), { fg = color, bold = true }) end
_G.RaidPalette = { slot = slot, hl = nick_hl }           -- for tests/test_palette.py

local function run(args, cb)
  local cmd = { RAID }; vim.list_extend(cmd, args)
  vim.system(cmd, { text = true }, function(o)
    vim.schedule(function()
      local ok, d = pcall(vim.json.decode, o.stdout or "")
      if ok then cb(d) elseif o.code ~= 0 then vim.notify("raid: " .. (o.stderr or ""):sub(1, 200), vim.log.levels.WARN) end
    end)
  end)
end

local function scratch(name)
  local b = vim.api.nvim_create_buf(false, true)
  vim.bo[b].bufhidden = "hide"; pcall(vim.api.nvim_buf_set_name, b, name)
  return b
end

-- ---------------------------------------------------------------- the sidebar
local side_buf = scratch("raid://channels")
vim.bo[side_buf].filetype = "raidside"

local function state_of(c)
  if c.kind == "project" then
    if c.leader == "asleep" or c.leader == "none" then return { c.leader == "asleep" and "○" or "·", "RaidSleep" } end
    if c.live == "question" then return { "!", "RaidAttn" } end
    if c.live == "working" or c.leader == "working" then return { "◆", "RaidWork" } end
    if c.live == "waiting" then return { "●", "RaidWait" } end
    return { "●", "RaidIdle" }
  elseif c.kind == "super" then
    if c.session_state == "running" then return { "◆", "RaidWork" } end
    return c.online and { "●", "RaidIdle" } or { "○", "RaidOff" }
  end
  return { "#", "RaidHead" }
end

local function render_side()
  local lines, marks, map = { "", "  /dev/raid", "" }, { { 1, 2, 11, "RaidBrand" } }, {}
  local function section(t) table.insert(lines, "  " .. t); table.insert(marks, { #lines - 1, 0, -1, "RaidHead" }) end
  local function row(c)
    local st = state_of(c)
    local unread = (c.last_ts or 0) > (S.seen[c.id] or 0) and c.id ~= S.cur
    local name = (c.kind == "super" and "@" or (c.kind == "project" and "" or "")) .. c.name
    local extra = (c.kind == "project" and (c.open or 0) > 0) and ("  " .. c.open) or ""
    local l = "  " .. st[1] .. " " .. name .. extra .. (unread and "  •" or "")
    table.insert(lines, l); local n = #lines - 1; map[n + 1] = c.id
    table.insert(marks, { n, 2, 2 + #st[1], st[2] })
    if c.id == S.cur and not S.inbox then table.insert(marks, { n, 0, -1, "RaidSideSel", true })
    elseif unread then table.insert(marks, { n, 2 + #st[1] + 1, 2 + #st[1] + 1 + #name, "RaidUnread" }) end
    if unread then table.insert(marks, { n, #l - 3, -1, "RaidDot" }) end
  end
  section("CHANNELS"); for _, c in ipairs(S.channels) do if c.kind == "main" or c.kind == "deploy" then row(c) end end
  table.insert(lines, "  ⎇ pull requests" .. ((S.prs and #S.prs > 0) and ("  " .. #S.prs) or "")); map[#lines] = "_prs"
  table.insert(marks, S.inbox and { #lines - 1, 0, -1, "RaidSideSel", true } or { #lines - 1, 2, 5, "RaidHead" })
  table.insert(lines, ""); section("PROJECTS"); for _, c in ipairs(S.channels) do if c.kind == "project" then row(c) end end
  table.insert(lines, ""); section("SUPER AGENTS"); for _, c in ipairs(S.channels) do if c.kind == "super" then row(c) end end
  table.insert(lines, ""); table.insert(lines, "  click to open · F2 menu"); table.insert(marks, { #lines - 1, 0, -1, "RaidSleep" })
  vim.bo[side_buf].modifiable = true
  vim.api.nvim_buf_set_lines(side_buf, 0, -1, false, lines)
  vim.bo[side_buf].modifiable = false
  vim.api.nvim_buf_clear_namespace(side_buf, ns, 0, -1)
  for _, m in ipairs(marks) do
    local opts = { end_col = m[3] >= 0 and math.min(m[3], #lines[m[1] + 1]) or #lines[m[1] + 1], hl_group = m[4] }
    if m[5] then opts = { line_hl_group = m[4] } end
    pcall(vim.api.nvim_buf_set_extmark, side_buf, ns, m[1], m[2], opts)
  end
  S.side_map = map
end

-- ---------------------------------------------------------------- chat buffers (Discord-like: grouped, spaced, coloured)
local function chat_buf(id)
  local b = S.chat[id]
  if b and vim.api.nvim_buf_is_valid(b) then return b end
  b = scratch("raid://" .. id); vim.bo[b].modifiable = false; vim.bo[b].filetype = "raidchat"
  vim.keymap.set("n", "<CR>", "<cmd>silent! normal! za<cr>", { buffer = b })     -- open / close a long message (as za)
  S.chat[id] = b; S.last[id] = 0; S.chat_prev = S.chat_prev or {}; S.chat_prev[id] = nil
  return b
end

local STATUS = { done = { "✓", "RaidOk" }, completed = { "✓", "RaidOk" }, failed = { "✗", "RaidBad" },
                 blocked = { "⚠", "RaidWarn" }, partial = { "⚠", "RaidWarn" }, ["need-decision"] = { "⚠", "RaidWarn" },
                 working = { "…", "RaidInfo" }, idle = { "○", "RaidTime" } }

local TEAM = { ["@all"] = true, ["@team"] = true, ["@crew"] = true }  -- they wake everyone (crew.chat)
local function team_mentions(l)                                       -- -> {{from, to}} byte columns
  local found = {}
  for s, m, e in l:gmatch("()(@%a+)()") do
    local after, before = l:sub(e, e), s > 1 and l:sub(s - 1, s - 1) or ""
    if TEAM[m:lower()] and not before:match("[%w_@]") and not after:match("[%w_]") then table.insert(found, { s - 1, e - 1 }) end
  end
  return found
end

-- one card -> lines, highlights, folds ({first, last, label}, rows in `out`). How it reads is c.display (crew.parse_message)
local function card_lines(c, prev)
  local t = os.date("%H:%M", math.floor(c.ts))
  local out, hls, folds = {}, {}, {}
  local typ, who = c.type, c.from or "?"
  local body = c.text or ""
  local d = c.display or { kind = "text" }
  local tag = c.via and ("[" .. (c.via_alias or c.via) .. "] ") or ""  -- mirrored to #main: where it was said
  local function tagged()
    if tag == "" then return end
    for i, l in ipairs(out) do
      local s = l:find(tag, 1, true)
      if s then table.insert(hls, { i - 1, s - 1, s + #tag - 2, "RaidTag" }); return end
    end
  end
  local function add(l, g, s, e) table.insert(out, l); if g then table.insert(hls, { #out - 1, s or 0, e or -1, g }) end end
  local function value(text, indent, g)                              -- a (multi-line) value under a header
    for l in (text .. "\n"):gmatch("([^\n]*)\n") do
      add(indent .. l, g)
      for s, m in (indent .. l):gmatch("()(@[%w%-_]+)") do table.insert(hls, { #out - 1, s - 1, s - 1 + #m, "RaidMention" }) end
    end
  end
  local function fold(text, label, indent, g)                        -- closed by default: Enter / za opens it
    local first = #out
    value(text, indent, g)
    table.insert(folds, { first, #out - 1, indent .. "▸ " .. label .. "  (Enter)" })
  end
  local function field(name, v, ask)
    if not v or v == "" then return end
    local first = #out
    local head, rest = v:match("^([^\n]*)\n?(.*)$")
    add("    " .. name .. ": " .. head, "RaidField", 4, 5 + #name)
    if rest ~= "" then value(rest, "      ") end
    if ask then for i = first, #out - 1 do table.insert(hls, { i, 4, -1, "RaidAsk" }) end end
  end
  local function header(extra)
    local icon = (c.icon and c.icon ~= "") and (c.icon .. " ") or ""
    add(""); add(icon .. who .. "  " .. t .. (extra or ""))
    local n = #icon + #who
    table.insert(hls, { #out - 1, 0, n, nick_hl(who) }); table.insert(hls, { #out - 1, n + 2, -1, "RaidTime" })
  end
  if typ == "system" then
    if d.collapsed then
      fold(body, "── " .. d.preview, "        ", "RaidSys")
    else
      add("        ── " .. body:gsub("\n", " "), "RaidSys")
    end
    return out, hls, folds
  end
  if typ == "progress" then                                          -- a super session at work: dimmed
    for l in body:gmatch("[^\n]+") do
      table.insert(out, (#out == 0 and (t .. "   ") or "        ") .. l); table.insert(hls, { #out - 1, 0, -1, "RaidSys" })
    end
    return out, hls, folds
  end
  if d.kind == "reaction" then                                       -- only when there is no message to hang it on
    add("        " .. who .. ": " .. d.word .. " " .. (d.text or ""), "RaidReact")
    return out, hls, folds
  end
  if d.kind == "report" or d.kind == "worker" then
    header()
    local st = STATUS[d.status] or { "…", "RaidWarn" }
    local title = d.kind == "worker" and ("Worker " .. d.worker .. " " .. d.status) or d.title or d.status
    if d.kind == "report" and d.title then title = d.status .. ": " .. title end
    add("  " .. st[1] .. " " .. tag .. title, st[2])
    if d.kind == "worker" then
      if d.summary ~= "" then value(d.summary, "    ") end
      field("PR", d.pr_url); field("Branch", d.branch .. (d.uncommitted and " (uncommitted changes!)" or "")); field("Next", d.next)
      local extra = vim.trim((d.task or "") .. "\n" .. (d.evidence or ""))
      if extra ~= "" then fold(extra, "task and checks", "    ", "RaidSys") end
    else
      if d.body and d.body ~= "" then value(d.body, "    ") end
      field("Did", d.did); field("Next", d.next); field("Need", d.need, true); field("Ref", d.ref)
      if d.ask and d.ask ~= "" then add("  ? " .. d.ask:gsub("\n", " "), "RaidAsk", 2) end
    end
    tagged()
    return out, hls, folds
  end
  local noticed = typ == "result" or typ == "deploy" or typ == "task"
  local same = not noticed and not d.collapsed and not d.highlight and prev and prev.from == who and prev.via == c.via
    and (prev.type == "msg" or prev.type == "reply") and (c.ts - prev.ts) < 180
  if noticed then
    local s = c.status or ""
    local good = s == "completed" or s == "live" or s == "done"
    local bad = s == "failed" or s == "stalled" or s == "blocked"
    local icon, g = good and "✓" or (bad and "✗" or "…"), good and "RaidOk" or (bad and "RaidBad" or "RaidWarn")
    local first, rest = body:match("^([^\n]*)\n?(.*)$")
    add(""); add(t .. "  " .. icon .. " " .. (d.collapsed and d.preview or first))
    table.insert(hls, { #out - 1, 0, 5, "RaidTime" }); table.insert(hls, { #out - 1, 7, -1, g })
    if d.collapsed then fold(body, "whole message", "         ", "RaidSys")
    else for l in (rest or ""):gmatch("[^\n]+") do if #out < 9 then add("         " .. l, "RaidSys") end end end
  else
    if not same then header() end
    if d.collapsed then fold(body, tag .. d.preview, "  ")
    else value(tag .. body, "  ", d.highlight == "question" and "RaidAsk" or nil) end
  end
  if d.collapsed and d.ask then add("  ? " .. d.ask:gsub("\n", " "), "RaidAsk", 2) end
  tagged()
  return out, hls, folds
end

-- long messages are manual folds (an expr fold does not update while you are typing in the message box)
local folds = {}                                                     -- buffer -> first line -> { last line, label }
function _G.RaidFoldText()
  local f = (folds[vim.api.nvim_get_current_buf()] or {})[vim.v.foldstart]
  return f and f[2] or vim.fn.getline(vim.v.foldstart)
end
local function apply_folds(b, w)                                     -- the ones this window does not have yet, closed
  vim.api.nvim_win_call(w, function()
    for first, f in pairs(folds[b] or {}) do
      if vim.fn.foldlevel(first) == 0 then vim.cmd(first .. "," .. f[1] .. "fold") end
    end
  end)
end

local function append_cards(id, cards)
  local b = chat_buf(id)
  local lines, hls, base = {}, {}, vim.api.nvim_buf_line_count(b)
  if base == 1 and vim.api.nvim_buf_get_lines(b, 0, 1, false)[1] == "" then base = 0 end
  local prev = S.chat_prev[id]
  local reacts = {}
  S.host = S.host or {}; folds[b] = folds[b] or {}
  for _, c in ipairs(cards) do
    local d = c.display or {}
    S.last[id] = math.max(S.last[id] or 0, c.ts)
    if d.kind == "reaction" and S.host[id] then                      -- dimmed, at the end of the message before it
      local note = "  ↳ " .. (c.via and ("[" .. (c.via_alias or c.via) .. "] ") or "") .. (d.word == "HEARTBEAT_OK" and "no news" or d.word) .. " " .. (c.from or "?")
      if d.text and d.text ~= "" then note = note .. ": " .. vim.fn.strcharpart(d.text, 0, 60) end
      table.insert(reacts, { S.host[id], note })
    else
      local l, h, f = card_lines(c, prev)
      for _, x in ipairs(h) do table.insert(hls, { x[1] + #lines, x[2], x[3], x[4] }) end
      for _, x in ipairs(f) do
        folds[b][base + #lines + x[1] + 1] = { base + #lines + x[2] + 1, x[3] }
      end
      if c.type ~= "system" and c.type ~= "progress" then            -- its first line that is not blank
        S.host[id] = base + #lines + (l[1] == "" and 1 or 0)
      end
      vim.list_extend(lines, l); prev = c
    end
  end
  S.chat_prev[id] = prev
  if #lines > 0 then
    vim.bo[b].modifiable = true
    vim.api.nvim_buf_set_lines(b, base, -1, false, lines)
    vim.bo[b].modifiable = false
  end
  for _, x in ipairs(hls) do
    local row = base + x[1]; local text = vim.api.nvim_buf_get_lines(b, row, row + 1, false)[1] or ""
    pcall(vim.api.nvim_buf_set_extmark, b, ns, row, math.min(x[2], #text), { end_col = x[3] >= 0 and math.min(x[3], #text) or #text, hl_group = x[4] })
  end
  for i, l in ipairs(lines) do
    for _, m in ipairs(team_mentions(l)) do
      pcall(vim.api.nvim_buf_set_extmark, b, ns, base + i - 1, m[1], { end_col = m[2], hl_group = "RaidAll", priority = 5000 })
    end
  end
  for _, r in ipairs(reacts) do
    pcall(vim.api.nvim_buf_set_extmark, b, ns, r[1], 0, { virt_text = { { r[2], "RaidReact" } }, virt_text_pos = "eol" })
  end
  if #lines == 0 then return end
  for _, w in ipairs(vim.fn.win_findbuf(b)) do                       -- follow the bottom, like a chat
    apply_folds(b, w)
    vim.api.nvim_win_set_cursor(w, { vim.api.nvim_buf_line_count(b), 0 })
  end
end

local function load_feed(id)
  run({ "view", "feed", id, tostring(S.last[id] or 0) }, function(cards)
    local fresh = {}
    for _, c in ipairs(cards) do if c.ts > (S.last[id] or 0) then table.insert(fresh, c) end end
    append_cards(id, fresh)
    if id == S.cur then S.seen[id] = os.time() end
  end)
end

-- ---------------------------------------------------------------- the agent terminal of a project (its crew session)
-- the main window may be gone (a :q in it, a plugin): put a new one to the right of the list instead of erroring
local function ensure_main()
  if S.main_win and vim.api.nvim_win_is_valid(S.main_win) then return S.main_win end
  if S.in_win and vim.api.nvim_win_is_valid(S.in_win) then pcall(vim.api.nvim_win_close, S.in_win, true) end   -- reopened below the new main
  S.in_win = nil
  if S.side_win and vim.api.nvim_win_is_valid(S.side_win) then
    vim.api.nvim_set_current_win(S.side_win); vim.cmd("rightbelow vnew")
    S.main_win = vim.api.nvim_get_current_win(); vim.api.nvim_win_set_width(S.side_win, 26)
  else
    vim.cmd("silent! only"); S.main_win = vim.api.nvim_get_current_win()
  end
  S.in_win = (S.in_win and vim.api.nvim_win_is_valid(S.in_win)) and S.in_win or nil
  return S.main_win
end

local function term_buf(c)
  local b = S.term[c.id]
  if b and vim.api.nvim_buf_is_valid(b) then return b end
  local w = ensure_main()
  b = vim.api.nvim_create_buf(false, false)
  vim.api.nvim_win_set_buf(w, b)
  local cmd = { "env", "-u", "TMUX", "tmux", "-L", SOCKET, "new-session", "-A", "-s", c.session, "-c", c.dir or "~" }
  -- the terminal starts in the CURRENT buffer: run it inside the main window, whatever window has the focus (a click on
  -- the left list used to start it in the list -> "requires unmodified buffer")
  vim.api.nvim_win_call(w, function()
    if vim.fn.has("nvim-0.11") == 1 then vim.fn.jobstart(cmd, { term = true }) else vim.fn.termopen(cmd) end
  end)
  vim.bo[b].bufhidden = "hide"; S.term[c.id] = b
  return b
end

-- ---------------------------------------------------------------- the leader live (its transcript: `devraid view live`)
local ICONS = { Read = "▤", Write = "✎", Edit = "✎", MultiEdit = "✎", NotebookEdit = "✎", Bash = "$", Grep = "⌕", Glob = "⌕",
                Task = "⚇", Agent = "⚇", WebFetch = "◍", WebSearch = "◍", TodoWrite = "☐", AskUserQuestion = "?" }
local function tool_icon(t) return ICONS[t] or ((t or ""):find("^mcp__") and "⌁" or "⚙") end
local function chan(id) return S.by_id[id] end

local function live_state(id)
  local L = S.live[id]
  if L and L.buf and vim.api.nvim_buf_is_valid(L.buf) then return L end
  local b = scratch("raid://live/" .. id); vim.bo[b].modifiable = false; vim.bo[b].filetype = "raidlive"
  L = { buf = b, offset = 0, transcript = nil, state = "none", details = {}, prev = nil, busy = false }
  S.live[id] = L
  vim.keymap.set("n", "<CR>", function()                              -- Enter on a tool line: its full detail in a float
    local d = L.details[vim.api.nvim_win_get_cursor(0)[1]]
    if not d or d == "" then return end
    local lines = vim.split(d, "\n", { plain = true })
    local fb = vim.api.nvim_create_buf(false, true); vim.api.nvim_buf_set_lines(fb, 0, -1, false, lines)
    for i, l in ipairs(lines) do
      local g = l:match("^@@") and "RaidHunk" or (l:match("^%+") and not l:match("^%+%+%+") and "RaidAdd") or (l:match("^%-") and not l:match("^%-%-%-") and "RaidDel")
      if g then pcall(vim.api.nvim_buf_set_extmark, fb, ns, i - 1, 0, { end_col = #l, hl_group = g }) end
    end
    vim.bo[fb].modifiable = false; vim.bo[fb].bufhidden = "wipe"
    local w = math.min(vim.o.columns - 8, 110); local h = math.min(#lines, vim.o.lines - 8)
    local win = vim.api.nvim_open_win(fb, true, { relative = "editor", width = w, height = math.max(h, 1), row = 3, col = math.floor((vim.o.columns - w) / 2),
                                                  border = "rounded", style = "minimal", title = " detail  q closes ", title_pos = "center" })
    vim.wo[win].wrap = false
    vim.keymap.set("n", "q", "<cmd>close<cr>", { buffer = fb }); vim.keymap.set("n", "<Esc>", "<cmd>close<cr>", { buffer = fb })
  end, { buffer = b })
  return L
end

-- one event -> lines + highlights (+ the detail shown by Enter, keyed by line)
local function event_lines(id, e, prev)
  local out, hls, det = {}, {}, {}
  local t = os.date("%H:%M", math.floor(e.ts or 0))
  local function add(l, g, s, en) table.insert(out, l); if g then table.insert(hls, { #out - 1, s or 0, en or -1, g }) end end
  if e.kind == "user" then
    if e.summary == "interrupted" then add("        ⏹ interrupted", "RaidBad"); return out, hls, det end
    add(""); add("you  " .. t); table.insert(hls, { #out - 1, 0, 3, nick_hl("you") }); table.insert(hls, { #out - 1, 5, -1, "RaidTime" })
    for l in ((e.text or "") .. "\n"):gmatch("([^\n]*)\n") do add("  " .. l) end
  elseif e.kind == "text" then
    local who = "@" .. ((chan(id) or {}).name or id)
    if not (prev and prev.kind ~= "user" and (e.ts - prev.ts) < 300) then
      add(""); add(who .. "  " .. t); table.insert(hls, { #out - 1, 0, #who, nick_hl(who) }); table.insert(hls, { #out - 1, #who + 2, -1, "RaidTime" })
    end
    local code = false
    for l in ((e.text or "") .. "\n"):gmatch("([^\n]*)\n") do
      if l:match("^```") then code = not code; add("  " .. l, "RaidSys")
      elseif code then add("  " .. l, "RaidCode")
      else add("  " .. l); for s, m in ("  " .. l):gmatch("()(`[^`]+`)") do table.insert(hls, { #out - 1, s - 1, s - 1 + #m, "RaidMention" }) end end
    end
  elseif e.kind == "tool" or e.kind == "diff" then
    local icon = tool_icon(e.tool)
    add("  " .. icon .. " " .. (e.summary or ""), e.kind == "diff" and "RaidToolDiff" or "RaidTool")
    table.insert(hls, { #out - 1, 2, 2 + #icon, "RaidToolIcon" })
    det[#out] = e.detail
    if e.kind == "diff" then
      local n = 0
      for l in ((e.detail or "") .. "\n"):gmatch("([^\n]*)\n") do
        if l ~= "" and not l:match("^%-%-%- ") and not l:match("^%+%+%+ ") then
          n = n + 1; if n > 12 then add("      … Enter: the whole diff", "RaidSys"); det[#out] = e.detail; break end
          local g = l:match("^@@") and "RaidHunk" or (l:match("^%+") and "RaidAdd") or (l:match("^%-") and "RaidDel") or "RaidResult"
          add("      " .. l, g, 6); det[#out] = e.detail
        end
      end
    end
  elseif e.kind == "tool_result" then
    local first = ((e.text or ""):match("^[^\n]*") or ""):sub(1, 160)
    if e.ok == false then
      add("      ✗ " .. first, "RaidToolErr")
      for l in (e.text or ""):gmatch("\n([^\n]*)") do if #out < 4 then add("        " .. l, "RaidToolErr") end end
    elseif first ~= "" then add("      ↳ " .. first .. ((e.summary or "") ~= "" and ("  (" .. e.summary .. ")") or ""), "RaidResult") end
    det[#out] = (e.detail ~= "" and e.detail) or e.text
  elseif e.kind == "question" then
    add(""); add("  ? " .. (e.text or ""):gsub("\n", " "), "RaidQuestion")
    for l in ((e.detail or "") .. "\n"):gmatch("([^\n]*)\n") do if l ~= "" then add("    " .. l, "RaidWarn") end end
  end
  return out, hls, det
end

local live_ns = vim.api.nvim_create_namespace("raid_live_status")
local function live_append(id, r)
  local L = live_state(id); local b = L.buf
  vim.bo[b].modifiable = true
  if r.reset then vim.api.nvim_buf_set_lines(b, 0, -1, false, {}); L.details = {}; L.prev = nil; vim.api.nvim_buf_clear_namespace(b, ns, 0, -1) end
  local base = vim.api.nvim_buf_line_count(b)
  if base == 1 and vim.api.nvim_buf_get_lines(b, 0, 1, false)[1] == "" then base = 0 end
  local lines, hls = {}, {}
  for _, e in ipairs(r.events or {}) do
    local l, h, d = event_lines(id, e, L.prev)
    for _, x in ipairs(h) do table.insert(hls, { x[1] + #lines, x[2], x[3], x[4] }) end
    for k, v in pairs(d) do L.details[base + #lines + k] = v end
    vim.list_extend(lines, l); if e.kind ~= "tool_result" then L.prev = e end
  end
  if r.reset and #lines == 0 then
    lines = { "", r.transcript and "  Nothing new in this conversation yet." or "  This leader has no conversation yet: write below to wake it." }
    hls = { { 1, 0, -1, "RaidSys" } }
  end
  if #lines > 0 then
    vim.api.nvim_buf_set_lines(b, base, -1, false, lines)
    for _, x in ipairs(hls) do
      local row = base + x[1]; local text = vim.api.nvim_buf_get_lines(b, row, row + 1, false)[1] or ""
      pcall(vim.api.nvim_buf_set_extmark, b, ns, row, math.min(x[2], #text), { end_col = x[3] >= 0 and math.min(x[3], #text) or #text, hl_group = x[4] })
    end
  end
  vim.bo[b].modifiable = false
  L.offset = r.offset or L.offset; L.transcript = r.transcript; L.state = r.state or "none"
  vim.api.nvim_buf_clear_namespace(b, live_ns, 0, -1)                -- the "working…" line under the last one
  local last = vim.api.nvim_buf_line_count(b) - 1
  local tail = ({ working = { "  ⋯ working  (Alt+e interrupts)", "RaidWorking" }, waiting = { "  ● waiting for your answer", "RaidWarn" },
                  question = { "  ! a question waits for you (Alt+c: its terminal)", "RaidQuestion" } })[L.state]
  if tail then pcall(vim.api.nvim_buf_set_extmark, b, live_ns, last, 0, { virt_lines = { { { "" } }, { tail } } }) end
  if #lines > 0 or r.reset then
    for _, w in ipairs(vim.fn.win_findbuf(b)) do vim.api.nvim_win_set_cursor(w, { vim.api.nvim_buf_line_count(b), 0 }) end
  end
  local c = chan(id); if c and L.state ~= "none" and c.live ~= L.state then c.live = L.state; render_side() end
end

local function load_live(id)
  local L = live_state(id)
  if L.busy then return end
  L.busy = true
  local args = { "view", "live", id, tostring(L.offset or 0) }
  if L.transcript then table.insert(args, L.transcript) end
  run(args, function(r) L.busy = false; if r then live_append(id, r) end end)
  vim.defer_fn(function() L.busy = false end, 8000)                  -- never stuck if a call fails
end

local function interrupt()
  local c = chan(S.cur); if not c or c.kind ~= "project" then return end
  run({ "view", "interrupt", c.id }, function(r)
    if r and r.ok then vim.notify("interrupted (Esc)") else vim.notify((r and r.error) or "could not interrupt", vim.log.levels.WARN) end
    if S.mode[c.id] == "live" then vim.defer_fn(function() load_live(c.id) end, 400) end
  end)
end

-- ---------------------------------------------------------------- the message box (chat views)
local function input_show(show)
  if show and not (S.in_win and vim.api.nvim_win_is_valid(S.in_win)) then
    vim.api.nvim_set_current_win(S.main_win)
    vim.cmd("belowright 1split"); S.in_win = vim.api.nvim_get_current_win()
    vim.api.nvim_win_set_buf(S.in_win, S.in_buf)
    vim.wo[S.in_win].winhighlight = "Normal:RaidInput,NormalNC:RaidInput"; vim.wo[S.in_win].winfixheight = true
    vim.api.nvim_set_current_win(S.main_win)
  elseif not show and S.in_win and vim.api.nvim_win_is_valid(S.in_win) then
    vim.api.nvim_win_close(S.in_win, true); S.in_win = nil
  end
end

S.in_buf = vim.api.nvim_create_buf(false, true)
vim.bo[S.in_buf].buftype = "prompt"; vim.bo[S.in_buf].bufhidden = "hide"
vim.fn.prompt_setprompt(S.in_buf, " › ")
local hint_ns = vim.api.nvim_create_namespace("raid_input_hint")
local function input_hint()                                           -- #main, nothing typed: who reads what
  vim.api.nvim_buf_clear_namespace(S.in_buf, hint_ns, 0, -1)
  local last = vim.api.nvim_buf_line_count(S.in_buf) - 1
  local typed = vim.api.nvim_buf_get_lines(S.in_buf, last, last + 1, false)[1] or ""
  if S.cur ~= "_general" or vim.trim(typed) ~= "›" and typed ~= "" then return end
  pcall(vim.api.nvim_buf_set_extmark, S.in_buf, hint_ns, last, 0,
    { virt_text = { { " No @ = Luna only · @name = that agent · @all = everyone", "RaidTime" } }, virt_text_pos = "eol" })
end
vim.api.nvim_create_autocmd({ "TextChanged", "TextChangedI" }, { buffer = S.in_buf, callback = input_hint })
vim.fn.prompt_setcallback(S.in_buf, function(text)
  vim.schedule(input_hint)
  text = vim.trim(text or "")
  if text == "" then return end
  local id = S.cur
  run({ "view", "say", id, text }, function(r)
    if r and r.result and r.result ~= "" and not r.ok then vim.notify(r.result, vim.log.levels.WARN)
    elseif r and r.result and #r.result > 0 and r.result:find("\n") then vim.notify(r.result) end
    load_feed(id)
    if S.mode[id] == "live" then vim.defer_fn(function() load_live(id) end, 800) end
  end)
end)

-- ---------------------------------------------------------------- opening channels
local function statusline() vim.cmd("redrawstatus") end

local function open(id, view)
  if id == "_prs" then return S.open_prs() end
  ensure_main()
  S.inbox = false
  local c = chan(id); if not c then return end
  S.cur = id; S.seen[id] = os.time()
  vim.schedule(input_hint)
  view = view or S.mode[id] or (c.kind == "project" and "term" or "chat"); S.mode[id] = view
  if view == "term" and c.kind == "project" then
    input_show(false)
    local b = term_buf(c); vim.api.nvim_win_set_buf(S.main_win, b)
    vim.api.nvim_set_current_win(S.main_win); vim.cmd("startinsert")
  elseif view == "live" and c.kind == "project" then
    local L = live_state(id); vim.api.nvim_win_set_buf(S.main_win, L.buf)
    local w = S.main_win
    vim.wo[w].wrap = true; vim.wo[w].linebreak = true; vim.wo[w].breakindent = true; vim.wo[w].cursorline = false
    if (L.offset or 0) == 0 then load_live(id) else vim.api.nvim_win_set_cursor(w, { vim.api.nvim_buf_line_count(L.buf), 0 }) end
    input_show(true); vim.api.nvim_set_current_win(S.in_win); vim.cmd("startinsert!")
  else
    local b = chat_buf(id); vim.api.nvim_win_set_buf(S.main_win, b)
    local w = S.main_win
    vim.wo[w].wrap = true; vim.wo[w].linebreak = true; vim.wo[w].breakindent = true; vim.wo[w].cursorline = false
    vim.wo[w].foldmethod = "manual"; vim.wo[w].foldtext = "v:lua.RaidFoldText()"
    vim.wo[w].foldminlines = 0; vim.wo[w].foldenable = true
    apply_folds(b, w)
    if (S.last[id] or 0) == 0 then load_feed(id) end
    input_show(true); vim.api.nvim_set_current_win(S.in_win); vim.cmd("startinsert!")
  end
  render_side(); statusline()
end

S.open = open

local function step(n)
  local ids = {}
  for _, c in ipairs(S.channels) do table.insert(ids, c.id) end
  for i, x in ipairs(ids) do if x == S.cur then return open(ids[((i - 1 + n) % #ids) + 1]) end end
  if ids[1] then open(ids[1]) end
end

local function toggle_view()                                          -- agent terminal -> live -> chat -> agent terminal
  local c = chan(S.cur); if not c or c.kind ~= "project" then return end
  open(S.cur, ({ term = "live", live = "chat", chat = "term" })[S.mode[S.cur] or "term"] or "term")
end

local function tmux_window(c, cmd, name)
  vim.system({ "tmux", "-L", SOCKET, "new-window", "-t", "=" .. c.session .. ":", "-n", name, "-c", c.dir or "~", cmd })
  open(c.id, "term")
end

-- a centered popup: big, numbered rows; 1-9 / Enter / click choose, Esc or q close (easier than vim.ui.select)
local function popup(title, items, opts)
  opts = opts or {}
  local lines, width, n = {}, #title + 4, 0
  for i, it in ipairs(items) do
    if not it.key then n = n + 1 end
    local key = it.key or (n <= 9 and tostring(n) or " ")
    local l = string.format("  %s  %s", key, it.label)
    table.insert(lines, l); width = math.max(width, vim.fn.strdisplaywidth(l) + 3)
  end
  local footer = opts.footer or " 1-9 / Enter / click choose · Esc close "
  width = math.min(math.max(width, vim.fn.strdisplaywidth(footer) + 4), vim.o.columns - 6)
  local height = math.min(#lines, vim.o.lines - 6)
  local b = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_lines(b, 0, -1, false, lines); vim.bo[b].modifiable = false
  local w = vim.api.nvim_open_win(b, true, { relative = "editor", style = "minimal", border = "rounded",
    width = width, height = height, row = math.floor((vim.o.lines - height) / 2) - 1, col = math.floor((vim.o.columns - width) / 2),
    title = " " .. title .. " ", title_pos = "center", footer = footer, footer_pos = "center" })
  vim.wo[w].cursorline = not opts.readonly; vim.wo[w].winhighlight = "Normal:NormalFloat,FloatBorder:FloatBorder,CursorLine:PmenuSel"
  for i = 1, #lines do pcall(vim.api.nvim_buf_set_extmark, b, ns, i - 1, 2, { end_col = 3, hl_group = "RaidMention" }) end
  vim.cmd("stopinsert")
  local function close() if vim.api.nvim_win_is_valid(w) then vim.api.nvim_win_close(w, true) end end
  local function choose(i) local it = items[i]; close(); if it and it.run then vim.schedule(it.run) end end
  local o = { buffer = b, nowait = true }
  for _, k in ipairs({ "<Esc>", "q", "<F1>", "<F2>" }) do vim.keymap.set("n", k, close, o) end
  vim.keymap.set("n", "<CR>", function() choose(vim.api.nvim_win_get_cursor(w)[1]) end, o)
  vim.keymap.set("n", "<LeftRelease>", function() choose(vim.api.nvim_win_get_cursor(w)[1]) end, o)
  local n = 0
  for i, it in ipairs(items) do
    if it.key then vim.keymap.set("n", it.key, function() choose(i) end, o)
    elseif n < 9 then n = n + 1; vim.keymap.set("n", tostring(n), function() choose(i) end, o) end
  end
  vim.api.nvim_create_autocmd("WinLeave", { buffer = b, once = true, callback = close })
end

-- ---------------------------------------------------------------- the pull request inbox (`devraid rpc`: /raid/prs)
local pr_buf = scratch("raid://pull-requests")
vim.bo[pr_buf].modifiable = false; vim.bo[pr_buf].filetype = "raidprs"
local PR = { rows = {}, busy = {}, state = "loading", loading = false }

local function one_line(s) return (tostring(s or ""):gsub("%c+", " ")) end
local function web_url(u) return type(u) == "string" and u:match("^https?://%S+$") end
local function pr_key(p) return p.project .. "#" .. p.number end
local function pr_name(p) return (p.alias or p.project) .. " #" .. p.number end

-- cb(code, answer): the same envelope the PC gets over ssh
local function rpc(path, body, cb)
  vim.system({ RAID, "rpc" }, { text = true, stdin = vim.json.encode({ path = path, body = body or vim.empty_dict() }) }, function(o)
    vim.schedule(function()
      local ok, d = pcall(vim.json.decode, o.stdout or "", { luanil = { object = true, array = true } })
      if ok and type(d) == "table" and d.json then cb(d.code, d.json) else cb(0, { error = one_line(o.stderr):sub(1, 200) }) end
    end)
  end)
end

local CI = { passed = { "✓", "RaidOk" }, failed = { "✗", "RaidBad" }, running = { "…", "RaidWarn" }, none = { "·", "RaidTime" } }
local RISK = { high = { "▲ HIGH  ", "RaidAttn" }, normal = { "● normal", "RaidWait" }, low = { "○ low   ", "RaidIdle" } }

local function render_prs()
  local lines, marks = { "", "  Pull requests" .. (S.prs and ("  " .. #S.prs .. " open") or ""),
    "  Enter details · a approve · f fix · r reject · o diff · R refresh · q back", "" }, {}
  table.insert(marks, { 1, 2, 15, "RaidHead" }); table.insert(marks, { 2, 0, -1, "RaidSys" })
  PR.rows = {}
  for _, p in ipairs(S.prs or {}) do
    local ci, risk = CI[p.ci] or CI.none, RISK[p.risk] or RISK.normal
    local tags = (p.deploys and "  [deploys to production]" or "") .. (p.draft and "  [draft]" or "") .. (PR.busy[pr_key(p)] and "  …sending" or "")
    local head = "  " .. ci[1] .. "  " .. risk[1] .. "  "
    local l = head .. one_line(pr_name(p)) .. "  " .. one_line(p.title) .. tags
    table.insert(lines, l); PR.rows[#lines] = p
    local n = #lines - 1
    table.insert(marks, { n, 2, 2 + #ci[1], ci[2] })
    table.insert(marks, { n, 4 + #ci[1], 4 + #ci[1] + #risk[1], risk[2] })
    if tags ~= "" then table.insert(marks, { n, #l - #tags, -1, "RaidWarn" }) end
  end
  if #(PR.failed or {}) > 0 and PR.state == "ok" then
    local names = {}
    for _, e in ipairs(PR.failed) do table.insert(names, one_line(type(e) == "table" and (e.alias or e.project) or e)) end
    table.insert(lines, ""); table.insert(lines, "  Could not read PRs of: " .. table.concat(names, ", "))
    table.insert(marks, { #lines - 1, 0, -1, "RaidSys" })
  end
  if PR.state == "missing" then table.insert(lines, "  Not available yet: this dev raid has no pull request inbox. Update it.")
  elseif PR.state == "error" then table.insert(lines, "  Could not load: " .. one_line(PR.error))
  elseif not S.prs then table.insert(lines, "  Loading…")
  elseif #S.prs == 0 then table.insert(lines, 5, "  No open pull requests") end
  local at = {}                                                      -- the cursor stays on the same PR after a refresh
  for _, w in ipairs(vim.fn.win_findbuf(pr_buf)) do
    local row = vim.api.nvim_win_get_cursor(w)[1]
    at[w] = { row = row, key = PR.shown and PR.shown[row] and pr_key(PR.shown[row]) }
  end
  vim.bo[pr_buf].modifiable = true
  vim.api.nvim_buf_set_lines(pr_buf, 0, -1, false, lines)
  vim.bo[pr_buf].modifiable = false
  vim.api.nvim_buf_clear_namespace(pr_buf, ns, 0, -1)
  for _, m in ipairs(marks) do
    pcall(vim.api.nvim_buf_set_extmark, pr_buf, ns, m[1], m[2], { end_col = m[3] >= 0 and m[3] or #lines[m[1] + 1], hl_group = m[4] })
  end
  PR.shown = PR.rows
  for w, a in pairs(at) do
    local row = a.key and nil or math.max(5, a.row)
    for r, p in pairs(PR.rows) do if pr_key(p) == a.key then row = r end end
    pcall(vim.api.nvim_win_set_cursor, w, { math.min(row or math.max(5, a.row), #lines), 0 })
  end
end

local function load_prs(done)
  if PR.loading then return end
  PR.loading = true
  rpc("/raid/prs", nil, function(code, r)
    PR.loading = false
    if code == 200 and r.prs then S.prs = r.prs; PR.failed = r.errors; PR.state = "ok"
    elseif code == 404 then S.prs = nil; PR.state = "missing"
    else PR.state = "error"; PR.error = r.erro or r.error or r.message or ("code " .. code) end
    render_prs(); render_side()
    if done then done() end
  end)
end

local function send_pr(p, action, comment)
  local k = pr_key(p)
  PR.busy[k] = true; render_prs()
  rpc("/raid/pr-action", { project = p.project, number = p.number, action = action, comment = comment or "" }, function(code, r)
    PR.busy[k] = nil
    local ok = code == 200 and r.ok == true
    vim.notify(r.message or r.erro or r.error or (ok and "done" or "it did not work"), ok and vim.log.levels.INFO or vim.log.levels.WARN)
    PR.loading = false; load_prs()
  end)
end

local function yes(question) return vim.fn.confirm(question, "&Yes\n&No", 2) == 1 end   -- No is the default

local function pr_action(p, action)
  if not p or PR.busy[pr_key(p)] then return end
  local name = one_line(pr_name(p)) .. " — " .. one_line(p.title)
  if action == "approve" then
    if p.draft then vim.notify("a draft cannot be approved", vim.log.levels.WARN); return end
    if p.ci == "failed" then vim.notify("the checks failed: it cannot be approved (f asks for a fix)", vim.log.levels.WARN); return end
    if not yes("Approve " .. name .. "?") then return end
    if p.deploys and not yes("This DEPLOYS TO PRODUCTION. Approve and deploy?") then return end
    send_pr(p, "approve")
  elseif action == "reject" then
    if yes("Reject " .. name .. "?") then send_pr(p, "reject") end
  elseif action == "fix" then
    vim.ui.input({ prompt = "What should be fixed in " .. one_line(pr_name(p)) .. "? " }, function(text)
      text = vim.trim(text or "")
      if text ~= "" then send_pr(p, "fix", text) end
    end)
  elseif action == "diff" then
    local url = web_url(p.diff_url) or web_url(p.url)
    if url then vim.ui.open(url) else vim.notify("this PR has no link", vim.log.levels.WARN) end
  end
end

local PR_KEYS = { a = "approve", f = "fix", r = "reject", o = "diff" }

local function pr_details(p)
  if not p then return end
  local lines = {}
  local function add(label, text)
    if not text or text == "" then return end
    table.insert(lines, label)
    for l in (tostring(text) .. "\n"):gmatch("([^\n]*)\n") do table.insert(lines, "  " .. l:gsub("\r", "")) end
    table.insert(lines, "")
  end
  add("Title", one_line(p.title))
  add("Summary", p.summary)
  local v = p.review or {}
  add("Review", (v.verdict == "approve" and "approve" or v.verdict == "changes_requested" and "changes asked" or "not reviewed yet")
    .. (v.by and v.by ~= "" and (" by " .. v.by) or "") .. (v.text and v.text ~= "" and ("\n" .. v.text) or ""))
  add("Risk: " .. one_line(p.risk or "normal"), p.risk_why)
  add("Checks", p.ci or "none")
  if p.deploys then add("⚠ Production", "Approving this deploys to production.") end
  add("Branch", one_line(p.branch) .. (p.author and ("  by " .. one_line(p.author)) or ""))
  add("Diff", web_url(p.diff_url)); add("GitHub", web_url(p.url))
  local b = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_lines(b, 0, -1, false, lines)
  for i, l in ipairs(lines) do
    if l:sub(1, 1) ~= " " and l ~= "" then pcall(vim.api.nvim_buf_set_extmark, b, ns, i - 1, 0, { end_col = #l, hl_group = "RaidMention" }) end
  end
  vim.bo[b].modifiable = false; vim.bo[b].bufhidden = "wipe"
  local width = math.max(20, math.min(vim.o.columns - 8, 92))
  local height = math.max(1, math.min(#lines, vim.o.lines - 8))
  local win = vim.api.nvim_open_win(b, true, { relative = "editor", width = width, height = height, row = 2,
    col = math.floor((vim.o.columns - width) / 2), border = "rounded", style = "minimal", title = " " .. one_line(pr_name(p)) .. " ",
    title_pos = "center", footer = " a approve · f fix · r reject · o diff · q close ", footer_pos = "center" })
  vim.wo[win].wrap = true; vim.wo[win].linebreak = true
  local function close() if vim.api.nvim_win_is_valid(win) then vim.api.nvim_win_close(win, true) end end
  local o = { buffer = b, nowait = true }
  vim.keymap.set("n", "q", close, o); vim.keymap.set("n", "<Esc>", close, o)
  for k, action in pairs(PR_KEYS) do
    vim.keymap.set("n", k, function() if action ~= "diff" then close() end; pr_action(p, action) end, o)
  end
end

local function open_prs()
  ensure_main()
  S.back = not S.inbox and S.cur or S.back
  S.inbox = true
  input_show(false)
  vim.api.nvim_set_current_win(S.main_win); vim.cmd("stopinsert")
  vim.api.nvim_win_set_buf(S.main_win, pr_buf)
  local w = S.main_win
  vim.wo[w].wrap = false; vim.wo[w].cursorline = true; vim.wo[w].foldenable = false
  render_prs(); load_prs()
  pcall(vim.api.nvim_win_set_cursor, w, { math.min(5, vim.api.nvim_buf_line_count(pr_buf)), 0 })
  render_side(); statusline()
end
S.open_prs = open_prs

do
  local o = { buffer = pr_buf, nowait = true }
  local function here() return PR.rows[vim.api.nvim_win_get_cursor(0)[1]] end
  vim.keymap.set("n", "<CR>", function() pr_details(here()) end, o)
  for k, action in pairs(PR_KEYS) do vim.keymap.set("n", k, function() pr_action(here(), action) end, o) end
  vim.keymap.set("n", "R", function() load_prs() end, o)
  vim.keymap.set("n", "q", function() S.open(S.back or "_general") end, o)
end

local function menu()
  local items = {}
  for _, c in ipairs(S.channels) do
    if c.kind == "project" then
      table.insert(items, { label = "◆ " .. c.name .. "  — open its agent", run = function() open(c.id, "term") end })
    end
  end
  for _, c in ipairs(S.channels) do
    if c.kind ~= "project" then table.insert(items, { label = "# " .. c.name, run = function() open(c.id, "chat") end }) end
  end
  local c = chan(S.cur)
  if c and c.kind == "project" then
    table.insert(items, 1, { label = "＋ shell in " .. c.name, run = function() tmux_window(c, os.getenv("SHELL") or "bash", "shell") end })
    table.insert(items, 2, { label = "＋ agy in " .. c.name, run = function() tmux_window(c, "agy", "agy") end })
    table.insert(items, 3, { label = "＋ claude in " .. c.name, run = function() tmux_window(c, "claude", "claude") end })
    table.insert(items, 4, { label = "◉ live: " .. c.name .. " working (its transcript)", run = function() open(c.id, "live") end })
    table.insert(items, 5, { label = "⇄ agent → live → chat of " .. c.name, run = toggle_view })
    table.insert(items, 6, { label = "⏹ interrupt the leader of " .. c.name .. " (Esc)", run = interrupt })
  end
  table.insert(items, 1, { key = "p", label = "⎇ Pull requests inbox" .. (S.prs and ("  (" .. #S.prs .. ")") or ""), run = S.open_prs })
  popup("dev raid", items)
end

local function help()
  local keys = {
    { key = "F1", label = "this help" },
    { key = "F2", label = "menu: open a project, shell / agy / claude, live, interrupt" },
    { key = "F3", label = "previous channel" }, { key = "F4", label = "next channel" },
    { key = "F5", label = "a project: agent terminal → live → chat" },
    { key = "F6", label = "interrupt the leader (sends Esc)" },
    { key = "F7", label = "pull requests: Enter details · a approve · f fix · r reject · o diff" },
    { key = "↵", label = "click (or Enter) on the left list: open that channel" },
    { key = "za", label = "Enter / za in the chat: open or close a long message" },
    { key = "⎋⎋", label = "Esc Esc: leave the agent terminal" },
    { key = "Alt", label = "Alt+1..9 jump to a channel · Alt+j / Alt+k next / previous" },
    { key = ":q", label = "quit dev raid" },
  }
  popup("keys", keys, { readonly = true, footer = " Esc close " })
end

-- ---------------------------------------------------------------- status line
function _G.RaidStatus()
  if S.inbox then
    return "%#RaidStatusCh# pull requests %#RaidStatusDim#  " .. (S.prs and (#S.prs .. " open") or "") .. "%=" .. os.date("%H:%M") .. "  %#RaidStatusCh# F1 %#RaidStatusDim# help %#RaidStatusCh# F2 %#RaidStatusDim# menu "
  end
  local c = chan(S.cur) or { name = "main", kind = "main" }
  local m = S.mode[S.cur] or "term"
  local where = c.kind == "project" and (m == "term" and "agent" or m == "live" and ("live" .. (S.live[S.cur] and S.live[S.cur].state ~= "none" and (" · " .. S.live[S.cur].state) or "")) or "chat") or c.kind
  local info = c.kind == "project" and ("leader " .. (c.leader or "?") .. ((c.workers or 0) > 0 and (" · " .. c.workers .. " workers") or "")) or ""
  local pend = S.pending > 0 and ("%#RaidStatusWarn# " .. S.pending .. " waiting for you %*") or ""
  return "%#RaidStatusCh# #" .. c.name .. " %#RaidStatusDim#  " .. where .. "  " .. info .. "%=" .. pend .. "%#RaidStatusDim#  " .. os.date("%H:%M") .. "  %#RaidStatusCh# F1 %#RaidStatusDim# help %#RaidStatusCh# F2 %#RaidStatusDim# menu %#RaidStatusCh# F3/F4 %#RaidStatusDim# channel %#RaidStatusCh# F5 %#RaidStatusDim# view "
end
vim.o.statusline = "%!v:lua.RaidStatus()"

-- ---------------------------------------------------------------- refresh
local function refresh()
  run({ "view", "overview" }, function(d)
    S.channels = d.channels or {}; S.by_id = {}; S.pending = d.pending or 0
    for _, c in ipairs(S.channels) do S.by_id[c.id] = c end
    render_side(); statusline()
  end)
  local c = chan(S.cur)
  if c and (S.mode[S.cur] == "chat" or c.kind ~= "project") then load_feed(S.cur) end
end

-- ---------------------------------------------------------------- layout and keys
vim.cmd("silent! only")
S.main_win = vim.api.nvim_get_current_win()
vim.cmd("topleft vertical 26split"); S.side_win = vim.api.nvim_get_current_win()
vim.api.nvim_win_set_buf(S.side_win, side_buf)
for k, v in pairs({ winfixwidth = true, cursorline = false, wrap = false, number = false, winhighlight = "Normal:RaidSide,NormalNC:RaidSide" }) do vim.wo[S.side_win][k] = v end

local map = vim.keymap.set
map("n", "<CR>", function()
  if vim.api.nvim_get_current_win() ~= S.side_win then return end
  local id = S.side_map[vim.api.nvim_win_get_cursor(0)[1]]; if id then open(id) end
end, { buffer = side_buf })
local function side_click()
  local m = vim.fn.getmousepos()
  if m.winid ~= S.side_win then return end
  local id = S.side_map[m.line]; if id then open(id) end
end
map("n", "<LeftRelease>", side_click, { buffer = side_buf })                -- ONE click opens a channel
map("n", "<2-LeftMouse>", side_click, { buffer = side_buf })
for _, m in ipairs({ "n", "t", "i" }) do                             -- simple keys that work while typing too
  map(m, "<F1>", help); map(m, "<F2>", menu); map(m, "<F3>", function() step(-1) end); map(m, "<F4>", function() step(1) end)
  map(m, "<F5>", toggle_view); map(m, "<F6>", interrupt); map(m, "<F7>", S.open_prs)
  map(m, "<A-p>", menu); map(m, "<A-j>", function() step(1) end); map(m, "<A-k>", function() step(-1) end)
  map(m, "<A-c>", toggle_view); map(m, "<A-e>", interrupt)
end
map("n", "<leader><leader>", menu); map("n", "?", help); map("n", "<Tab>", function() step(1) end); map("n", "<S-Tab>", function() step(-1) end)
map("t", "<Esc><Esc>", [[<C-\><C-n>]])
for i = 1, 9 do
  for _, m in ipairs({ "n", "t", "i" }) do map(m, "<A-" .. i .. ">", function() local c = S.channels[i]; if c then open(c.id) end end) end
end

vim.api.nvim_create_autocmd("QuitPre", { callback = function() vim.cmd("silent! qa!") end })   -- any :q quits dev raid
vim.api.nvim_create_autocmd("VimResized", { callback = function()
  if S.side_win and vim.api.nvim_win_is_valid(S.side_win) then vim.api.nvim_win_set_width(S.side_win, 26) end
end })

run({ "view", "overview" }, function(d)
  S.channels = d.channels or {}; S.pending = d.pending or 0
  for _, c in ipairs(S.channels) do S.by_id[c.id] = c; S.seen[c.id] = c.last_ts or 0 end
  open("_general", "chat")
end)
S.load_prs = load_prs
S.load_prs()
local pr_timer = vim.uv.new_timer()                                  -- the inbox: every 15 s open, every minute otherwise
local pr_tick = 0
pr_timer:start(15000, 15000, vim.schedule_wrap(function()
  pr_tick = pr_tick + 1
  if S.inbox or pr_tick % 4 == 0 then S.load_prs() end
end))
local timer = vim.uv.new_timer()
timer:start(2500, 2500, vim.schedule_wrap(refresh))
local live_timer = vim.uv.new_timer()                                -- the live view: every second while it is open
live_timer:start(1000, 1000, vim.schedule_wrap(function()
  if S.mode[S.cur] == "live" and (chan(S.cur) or {}).kind == "project" then load_live(S.cur) end
end))
