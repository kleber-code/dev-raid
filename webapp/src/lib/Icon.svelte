<script>
  // Small stroke icons (24×24 paths), so no icon font or library is loaded.
  let { name, size = 20 } = $props();
  const P = {
    send: "M12 19V5M6 11l6-6 6 6",
    reply: "M9 14L4 9l5-5M4 9h10a6 6 0 0 1 6 6v3",
    mic: "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
    clip: "M20 11.5l-8.2 8.2a5 5 0 0 1-7.1-7.1l8.5-8.5a3.3 3.3 0 0 1 4.7 4.7l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4l7.8-7.8",
    x: "M6 6l12 12M18 6L6 18",
    back: "M15 5l-7 7 7 7",
    search: "M11 4a7 7 0 1 1 0 14 7 7 0 0 1 0-14zM20 20l-4-4",
    sun: "M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
    moon: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z",
    pulse: "M3 12h4l3-7 4 14 3-7h4",
    term: "M4 5h16v14H4zM7 9l3 3-3 3M12 15h5",
    check: "M5 12l5 5 9-10",
    rocket: "M12 3c3 2 5 6 4 11l-2 3h-4l-2-3c-1-5 1-9 4-11zM12 9a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3zM8 14l-3 3 1 3 3-2M16 14l3 3-1 3-3-2",
    alert: "M12 3l10 18H2zM12 10v5M12 18v.5",
    down: "M6 9l6 6 6-6",
    moonz: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z",
    chip: "M7 7h10v10H7z M10 3v4 M14 3v4 M10 17v4 M14 17v4 M3 10h4 M3 14h4 M17 10h4 M17 14h4",
    bolt: "M13 2L4 14h7l-1 8 9-12h-7z",
    log: "M6 4h9l3 3v13H6zM9 10h6M9 14h6M9 18h4",
    menu: "M4 7h16M4 12h16M4 17h16",
    file: "M6 3h8l4 4v14H6zM14 3v4h4",
    download: "M12 4v11M7 10l5 5 5-5M5 20h14",
    edit: "M4 20h4L19 9l-4-4L4 16zM13 7l4 4",
    agents: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 20a6 6 0 0 1 12 0M17 11a3 3 0 1 0-1.5-5.6M21 20a6 6 0 0 0-4.5-5.8",
    globe: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
    list: "M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01",
    ask: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17v.5",
    plug: "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
    tool: "M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z",
    stop: "M6 6h12v12H6z",
    pr: "M6 8a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM6 8v8M6 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 16V9a3 3 0 0 0-3-3h-3M14 3l-3 3 3 3",
    board: "M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v11h-4z",
    phone: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM11 18h2",
    bell: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0",
    diff: "M7 4v10M2 9h10M14 18h8M17 4l-4 16",
  };
</script>

<svg class="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={P[name] || ""} /></svg>
