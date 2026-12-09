-- /dev/raid for Neovim (`raidpoint nvim`): channels on the left; a project opens straight into its agent (the crew's tmux
-- session: the leader's Claude, real colours); #main and #deploy are a chat. Fast over ssh/mosh. Everything comes from
-- `raidpoint view` (the same view model as the TUI and the web app). Self-contained: no plugin manager, Neovim >= 0.10.

local RAID = vim.env.RAIDPOINT_BIN or "raidpoint"
local SOCKET = vim.env.RAIDPOINT_SOCKET or "tp"
local ns = vim.api.nvim_create_namespace("raid")

-- ---------------------------------------------------------------- look: dark, calm, coloured (Catppuccin Mocha)
local C = { base = "#1e1e2e", mantle = "#181825", crust = "#11111b", s0 = "#313244", s1 = "#45475a", ov = "#6c7086",
            sub = "#a6adc8", text = "#cdd6f4", blue = "#89b4fa", mauve = "#cba6f7", green = "#a6e3a1", yellow = "#f9e2af",
            red = "#f38ba8", peach = "#fab387", teal = "#94e2d5", pink = "#f5c2e7", sky = "#89dceb", lav = "#b4befe" }
local NICKS = { C.pink, C.mauve, C.blue, C.teal, C.green, C.yellow, C.peach, C.sky, C.lav, C.red }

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
hl("RaidWork", { fg = C.yellow, bg = C.mantle }); hl("RaidIdle", { fg = C.green, bg = C.mantle })
hl("RaidSleep", { fg = C.ov, bg = C.mantle }); hl("RaidOff", { fg = C.red, bg = C.mantle })
hl("RaidTime", { fg = C.ov }); hl("RaidSys", { fg = C.ov, italic = true }); hl("RaidMention", { fg = C.blue, bold = true })
hl("RaidOk", { fg = C.green, bold = true }); hl("RaidBad", { fg = C.red, bold = true }); hl("RaidWarn", { fg = C.yellow, bold = true })
hl("RaidInput", { fg = C.text, bg = C.s0 }); hl("RaidPrompt", { fg = C.mauve, bg = C.s0, bold = true })
hl("RaidStatusCh", { fg = C.base, bg = C.mauve, bold = true }); hl("RaidStatusDim", { fg = C.ov, bg = C.mantle })
hl("RaidStatusWarn", { fg = C.base, bg = C.peach, bold = true })

vim.o.number = false; vim.o.relativenumber = false; vim.o.signcolumn = "no"; vim.o.showmode = false
vim.o.laststatus = 3; vim.o.mouse = "a"; vim.o.fillchars = "vert:│,eob: "; vim.o.cmdheight = 1
vim.o.shortmess = vim.o.shortmess .. "IcF"; vim.o.ruler = false; vim.o.showcmd = false; vim.o.swapfile = false
vim.g.mapleader = " "

-- ---------------------------------------------------------------- state
local S = { channels = {}, by_id = {}, cur = "_general", seen = {}, last = {}, chat = {}, term = {},
            mode = {}, pending = 0, side_map = {}, side_win = nil, main_win = nil, in_win = nil, in_buf = nil }

local function nick_color(n)
  if n == "you" then return C.mauve end
  if n == "luna" or n == "suna" then return C.pink end
  local h = 0
  for i = 1, #n do h = (h * 31 + n:byte(i)) % 2147483647 end
  return NICKS[(h % #NICKS) + 1]
end
local nick_groups = {}
local function nick_hl(n)
  local g = nick_groups[n]
  if not g then g = "RaidNick" .. (#vim.tbl_keys(nick_groups) + 1); hl(g, { fg = nick_color(n), bold = true }); nick_groups[n] = g end
  return g
end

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
    return ({ working = { "◆", "RaidWork" }, idle = { "●", "RaidIdle" }, asleep = { "○", "RaidSleep" } })[c.leader] or { "·", "RaidSleep" }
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
    if c.id == S.cur then table.insert(marks, { n, 0, -1, "RaidSideSel", true })
    elseif unread then table.insert(marks, { n, 2 + #st[1] + 1, 2 + #st[1] + 1 + #name, "RaidUnread" }) end
    if unread then table.insert(marks, { n, #l - 3, -1, "RaidDot" }) end
  end
  section("CHANNELS"); for _, c in ipairs(S.channels) do if c.kind == "main" or c.kind == "deploy" then row(c) end end
  table.insert(lines, ""); section("PROJECTS"); for _, c in ipairs(S.channels) do if c.kind == "project" then row(c) end end
  table.insert(lines, ""); section("SUPER AGENTS"); for _, c in ipairs(S.channels) do if c.kind == "super" then row(c) end end
  table.insert(lines, ""); table.insert(lines, "  ␣␣ menu  ⏎ open  ? keys"); table.insert(marks, { #lines - 1, 0, -1, "RaidSleep" })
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
  S.chat[id] = b; S.last[id] = 0; S.chat_prev = S.chat_prev or {}; S.chat_prev[id] = nil
  return b
end

local function card_lines(c, prev)
  local t = os.date("%H:%M", math.floor(c.ts))
  local out, hls = {}, {}
  local typ, who = c.type, c.from or "?"
  local body = c.text or ""
  if typ == "system" then
    table.insert(out, "        ── " .. body:gsub("\n", " ")); table.insert(hls, { #out - 1, 0, -1, "RaidSys" })
    return out, hls
  end
  if typ == "result" or typ == "deploy" or typ == "task" then
    local st = c.status or ""
    local good = st == "completed" or st == "live" or st == "done"
    local bad = st == "failed" or st == "stalled" or st == "blocked"
    local icon, g = good and "✓" or (bad and "✗" or "…"), good and "RaidOk" or (bad and "RaidBad" or "RaidWarn")
    local first, rest = body:match("^([^\n]*)\n?(.*)$")
    table.insert(out, ""); table.insert(out, t .. "  " .. icon .. " " .. first)
    table.insert(hls, { #out - 1, 0, 5, "RaidTime" }); table.insert(hls, { #out - 1, 7, -1, g })
    for l in (rest or ""):gmatch("[^\n]+") do if #out < 9 then table.insert(out, "         " .. l); table.insert(hls, { #out - 1, 0, -1, "RaidSys" }) end end
    return out, hls
  end
  local same = prev and prev.from == who and (prev.type == "msg" or prev.type == "reply") and (c.ts - prev.ts) < 180
  if not same then
    table.insert(out, "")
    table.insert(out, who .. "  " .. t)
    table.insert(hls, { #out - 1, 0, #who, nick_hl(who) }); table.insert(hls, { #out - 1, #who + 2, -1, "RaidTime" })
  end
  for l in (body .. "\n"):gmatch("([^\n]*)\n") do
    table.insert(out, "  " .. l)
    local row = #out - 1
    for s, m in ("  " .. l):gmatch("()(@[%w%-_]+)") do table.insert(hls, { row, s - 1, s - 1 + #m, "RaidMention" }) end
  end
  return out, hls
end

local function append_cards(id, cards)
  local b = chat_buf(id)
  local lines, hls, base = {}, {}, vim.api.nvim_buf_line_count(b)
  if base == 1 and vim.api.nvim_buf_get_lines(b, 0, 1, false)[1] == "" then base = 0 end
  local prev = S.chat_prev[id]
  for _, c in ipairs(cards) do
    local l, h = card_lines(c, prev)
    for _, x in ipairs(h) do table.insert(hls, { x[1] + #lines, x[2], x[3], x[4] }) end
    vim.list_extend(lines, l); prev = c; S.last[id] = math.max(S.last[id] or 0, c.ts)
  end
  S.chat_prev[id] = prev
  if #lines == 0 then return end
  vim.bo[b].modifiable = true
  vim.api.nvim_buf_set_lines(b, base, -1, false, lines)
  vim.bo[b].modifiable = false
  for _, x in ipairs(hls) do
    local row = base + x[1]; local text = vim.api.nvim_buf_get_lines(b, row, row + 1, false)[1] or ""
    pcall(vim.api.nvim_buf_set_extmark, b, ns, row, x[2], { end_col = x[3] >= 0 and math.min(x[3], #text) or #text, hl_group = x[4] })
  end
  for _, w in ipairs(vim.fn.win_findbuf(b)) do                       -- follow the bottom, like a chat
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
local function term_buf(c)
  local b = S.term[c.id]
  if b and vim.api.nvim_buf_is_valid(b) then return b end
  b = vim.api.nvim_create_buf(false, false); S.term[c.id] = b
  vim.api.nvim_win_set_buf(S.main_win, b)
  local cmd = { "env", "-u", "TMUX", "tmux", "-L", SOCKET, "new-session", "-A", "-s", c.session, "-c", c.dir or "~" }
  if vim.fn.has("nvim-0.11") == 1 then vim.fn.jobstart(cmd, { term = true }) else vim.fn.termopen(cmd) end
  vim.bo[b].bufhidden = "hide"
  return b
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
vim.fn.prompt_setcallback(S.in_buf, function(text)
  text = vim.trim(text or "")
  if text == "" then return end
  local id = S.cur
  run({ "view", "say", id, text }, function(r)
    if r and r.result and r.result ~= "" and not r.ok then vim.notify(r.result, vim.log.levels.WARN)
    elseif r and r.result and #r.result > 0 and r.result:find("\n") then vim.notify(r.result) end
    load_feed(id)
  end)
end)

-- ---------------------------------------------------------------- opening channels
local function chan(id) return S.by_id[id] end
local function statusline() vim.cmd("redrawstatus") end

local function open(id, view)
  local c = chan(id); if not c then return end
  S.cur = id; S.seen[id] = os.time()
  view = view or S.mode[id] or (c.kind == "project" and "term" or "chat"); S.mode[id] = view
  if view == "term" and c.kind == "project" then
    input_show(false)
    local b = term_buf(c); vim.api.nvim_win_set_buf(S.main_win, b)
    vim.api.nvim_set_current_win(S.main_win); vim.cmd("startinsert")
  else
    local b = chat_buf(id); vim.api.nvim_win_set_buf(S.main_win, b)
    local w = S.main_win
    vim.wo[w].wrap = true; vim.wo[w].linebreak = true; vim.wo[w].breakindent = true; vim.wo[w].cursorline = false
    if (S.last[id] or 0) == 0 then load_feed(id) end
    input_show(true); vim.api.nvim_set_current_win(S.in_win); vim.cmd("startinsert!")
  end
  render_side(); statusline()
end

local function step(n)
  local ids = {}
  for _, c in ipairs(S.channels) do table.insert(ids, c.id) end
  for i, x in ipairs(ids) do if x == S.cur then return open(ids[((i - 1 + n) % #ids) + 1]) end end
  if ids[1] then open(ids[1]) end
end

local function toggle_view()
  local c = chan(S.cur); if not c or c.kind ~= "project" then return end
  open(S.cur, S.mode[S.cur] == "term" and "chat" or "term")
end

local function tmux_window(c, cmd, name)
  vim.system({ "tmux", "-L", SOCKET, "new-window", "-t", "=" .. c.session .. ":", "-n", name, "-c", c.dir or "~", cmd })
  open(c.id, "term")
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
    table.insert(items, 4, { label = "⇄ chat / agent of " .. c.name, run = toggle_view })
  end
  vim.ui.select(items, { prompt = " /dev/raid ", format_item = function(i) return i.label end }, function(i) if i then i.run() end end)
end

local function help()
  vim.notify(table.concat({
    "/dev/raid keys",
    "  Space Space / Alt+p   menu: projects, shell / agy / claude in a project",
    "  Enter (left list)     open        Alt+j / Alt+k  next / previous channel",
    "  Alt+c                 a project: its agent ⇄ its chat",
    "  Esc Esc               leave the agent terminal (then Ctrl+w h: the list)",
    "  in the agent: tmux keys (prefix Ctrl+a, n/p windows)   :q  quit",
  }, "\n"))
end

-- ---------------------------------------------------------------- status line
function _G.RaidStatus()
  local c = chan(S.cur) or { name = "main", kind = "main" }
  local where = c.kind == "project" and ((S.mode[S.cur] == "term") and "agent" or "chat") or c.kind
  local info = c.kind == "project" and ("leader " .. (c.leader or "?") .. ((c.workers or 0) > 0 and (" · " .. c.workers .. " workers") or "")) or ""
  local pend = S.pending > 0 and ("%#RaidStatusWarn# " .. S.pending .. " waiting for you %*") or ""
  return "%#RaidStatusCh# #" .. c.name .. " %#RaidStatusDim#  " .. where .. "  " .. info .. "%=" .. pend .. "%#RaidStatusDim#  " .. os.date("%H:%M") .. "  ␣␣ menu  ? keys "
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
map("n", "<2-LeftMouse>", function()
  local id = S.side_map[vim.api.nvim_win_get_cursor(0)[1]]; if id then open(id) end
end, { buffer = side_buf })
for _, m in ipairs({ "n", "t", "i" }) do
  map(m, "<A-p>", menu); map(m, "<A-j>", function() step(1) end); map(m, "<A-k>", function() step(-1) end)
  map(m, "<A-c>", toggle_view)
end
map("n", "<leader><leader>", menu); map("n", "?", help); map("n", "<Tab>", function() step(1) end); map("n", "<S-Tab>", function() step(-1) end)
map("t", "<Esc><Esc>", [[<C-\><C-n>]])
for i = 1, 9 do
  for _, m in ipairs({ "n", "t", "i" }) do map(m, "<A-" .. i .. ">", function() local c = S.channels[i]; if c then open(c.id) end end) end
end

vim.api.nvim_create_autocmd("VimResized", { callback = function()
  if S.side_win and vim.api.nvim_win_is_valid(S.side_win) then vim.api.nvim_win_set_width(S.side_win, 26) end
end })

run({ "view", "overview" }, function(d)
  S.channels = d.channels or {}; S.pending = d.pending or 0
  for _, c in ipairs(S.channels) do S.by_id[c.id] = c; S.seen[c.id] = c.last_ts or 0 end
  open("_general", "chat")
end)
local timer = vim.uv.new_timer()
timer:start(2500, 2500, vim.schedule_wrap(refresh))
