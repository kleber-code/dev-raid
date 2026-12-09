# /dev/raid — installation.   make install PREFIX=/usr   |   make install PREFIX=$HOME/.local
PREFIX ?= /usr/local
DESTDIR ?=
LIBDIR  = $(DESTDIR)$(PREFIX)/lib/devraid
BINDIR  = $(DESTDIR)$(PREFIX)/bin
SHAREDIR = $(DESTDIR)$(PREFIX)/share
ICONS = 512 256 128 64 48 32 16
# GitHub commit this install corresponds to (the app compares it with main to offer updates).
# Empty (unknown) when not a clean git checkout: update tracking stays off instead of lying.
COMMIT ?= $(shell git diff --quiet HEAD 2>/dev/null && git rev-parse HEAD 2>/dev/null)
# when that commit was made (unix time): the updater never "updates" to a main that is older than this build
COMMIT_TIME ?= $(shell [ -n "$(COMMIT)" ] && git log -1 --format=%ct $(COMMIT) 2>/dev/null)

install:
	install -d $(LIBDIR)/bin $(LIBDIR)/raidpoint $(LIBDIR)/config $(BINDIR) $(SHAREDIR)/applications
	install -m755 bin/devraid bin/devraid-gui bin/raidpoint $(LIBDIR)/bin/
	install -m644 raidpoint/*.py $(LIBDIR)/raidpoint/
	install -d $(LIBDIR)/raidpoint/webui && install -m644 raidpoint/webui/* $(LIBDIR)/raidpoint/webui/
	install -d $(LIBDIR)/nvim && install -m644 nvim/* $(LIBDIR)/nvim/
	install -m644 config/* $(LIBDIR)/config/
	ln -sf ../lib/devraid/bin/devraid   $(BINDIR)/devraid
	rm -f $(BINDIR)/raidpoint $(BINDIR)/raid    # one command only: devraid (bin/raidpoint stays inside the install)
	sed 's|@BIN@|$(PREFIX)/bin|' desktop/br.com.satela.DevRaid.desktop > $(SHAREDIR)/applications/br.com.satela.DevRaid.desktop
	sed 's|@BIN@|$(PREFIX)/bin|' desktop/br.com.satela.DevRaid.Here.desktop > $(SHAREDIR)/applications/br.com.satela.DevRaid.Here.desktop
	chmod 644 $(SHAREDIR)/applications/br.com.satela.DevRaid.desktop $(SHAREDIR)/applications/br.com.satela.DevRaid.Here.desktop
	@# "terminal here" lists inode/directory only to show up in "Open with"; never let it become the
	@# folder opener: with no default set, pin the first real file manager found
	@if command -v xdg-mime >/dev/null 2>&1; then \
	  cur="$$(xdg-mime query default inode/directory 2>/dev/null)"; \
	  if [ -z "$$cur" ] || [ "$$cur" = br.com.satela.DevRaid.Here.desktop ]; then \
	    for fm in org.gnome.Nautilus thunar org.kde.dolphin nemo pcmanfm-qt pcmanfm caja; do \
	      for d in $${XDG_DATA_HOME:-$$HOME/.local/share} /usr/local/share /usr/share; do \
	        if [ -f "$$d/applications/$$fm.desktop" ]; then \
	          xdg-mime default $$fm.desktop inode/directory application/x-directory; break 2; fi; \
	      done; \
	    done; \
	  fi; \
	fi
	for s in $(ICONS); do \
	  install -Dm644 assets/icons/devraid-$$s.png $(SHAREDIR)/icons/hicolor/$${s}x$${s}/apps/devraid.png; done
	install -Dm644 assets/devraid.svg $(SHAREDIR)/icons/hicolor/scalable/apps/devraid.svg
	install -Dm644 assets/br.com.satela.DevRaid.metainfo.xml $(SHAREDIR)/metainfo/br.com.satela.DevRaid.metainfo.xml
	@if [ -n "$(COMMIT)" ]; then echo "$(COMMIT)" > $(LIBDIR)/COMMIT; else rm -f $(LIBDIR)/COMMIT; fi
	@if [ -n "$(COMMIT_TIME)" ]; then echo "$(COMMIT_TIME)" > $(LIBDIR)/COMMIT_TIME; else rm -f $(LIBDIR)/COMMIT_TIME; fi
	@echo "ok: $(PREFIX)/bin/devraid"

# server install: the CLI, hooks and MCP only (no GTK app, no desktop files)
install-headless:
	install -d $(LIBDIR)/bin $(LIBDIR)/raidpoint $(LIBDIR)/config $(BINDIR)
	rm -f $(LIBDIR)/bin/devraid-gui
	install -m755 bin/devraid bin/raidpoint $(LIBDIR)/bin/
	install -m644 raidpoint/*.py $(LIBDIR)/raidpoint/
	install -d $(LIBDIR)/raidpoint/webui && install -m644 raidpoint/webui/* $(LIBDIR)/raidpoint/webui/
	install -d $(LIBDIR)/nvim && install -m644 nvim/* $(LIBDIR)/nvim/
	install -m644 config/* $(LIBDIR)/config/
	ln -sf ../lib/devraid/bin/devraid   $(BINDIR)/devraid
	rm -f $(BINDIR)/raidpoint $(BINDIR)/raid    # one command only: devraid (bin/raidpoint stays inside the install)
	@if [ -n "$(COMMIT)" ]; then echo "$(COMMIT)" > $(LIBDIR)/COMMIT; else rm -f $(LIBDIR)/COMMIT; fi
	@if [ -n "$(COMMIT_TIME)" ]; then echo "$(COMMIT_TIME)" > $(LIBDIR)/COMMIT_TIME; else rm -f $(LIBDIR)/COMMIT_TIME; fi
	@echo "ok: $(PREFIX)/bin/devraid (server install)"

uninstall:
	rm -rf $(LIBDIR)
	rm -f $(BINDIR)/devraid $(BINDIR)/raidpoint $(BINDIR)/raid $(SHAREDIR)/applications/br.com.satela.DevRaid.desktop $(SHAREDIR)/applications/br.com.satela.DevRaid.Here.desktop
	rm -f $(SHAREDIR)/icons/hicolor/scalable/apps/devraid.svg $(SHAREDIR)/metainfo/br.com.satela.DevRaid.metainfo.xml
	for s in $(ICONS); do rm -f $(SHAREDIR)/icons/hicolor/$${s}x$${s}/apps/devraid.png; done

.PHONY: install install-headless uninstall
