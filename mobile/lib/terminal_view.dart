import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:dartssh2/dartssh2.dart';
import 'package:flutter/material.dart';
import 'package:xterm/xterm.dart';
import 'ssh_link.dart';

/// O tmux do projeto, ao vivo, por SSH. Sair daqui só desliga a tela: a sessão continua no servidor.
class TerminalScreen extends StatefulWidget {
  final String project;
  const TerminalScreen(this.project, {super.key});
  @override
  State<TerminalScreen> createState() => _TerminalState();
}

class _TerminalState extends State<TerminalScreen> {
  final terminal = Terminal(maxLines: 5000);
  SSHSession? _session;
  bool _ctrl = false, _closed = false;
  double _font = 12;

  @override
  void initState() {
    super.initState();
    terminal.onOutput = (data) {
      var d = data;
      if (_ctrl && d.length == 1) {
        final c = d.toLowerCase().codeUnitAt(0);
        if (c >= 97 && c <= 122) d = String.fromCharCode(c - 96);
        setState(() => _ctrl = false);
      }
      _send(d);
    };
    terminal.onResize = (w, h, pw, ph) => _session?.resizeTerminal(w, h, pw, ph);
    WidgetsBinding.instance.addPostFrameCallback((_) => _open());
  }

  Future<void> _open() async {
    setState(() => _closed = false);
    try {
      final s = await SshLink.I.terminal(widget.project, terminal.viewWidth, terminal.viewHeight);
      if (!mounted) return s.close();
      _session = s;
      for (final stream in [s.stdout, s.stderr]) {
        stream.cast<List<int>>().transform(const Utf8Decoder(allowMalformed: true)).listen(terminal.write);
      }
      unawaited(s.done.whenComplete(() {
        if (mounted && _session == s) _ended('\r\n[sessão encerrada]\r\n');
      }));
    } catch (e) {
      if (mounted) _ended('\r\nnão conectou: $e\r\n');
    }
  }

  void _ended(String why) {
    _session = null;
    terminal.write(why);
    setState(() => _closed = true);
  }

  void _send(String d) => _session?.write(Uint8List.fromList(utf8.encode(d)));

  @override
  void dispose() {
    final s = _session;
    _session = null;
    s?.close();
    super.dispose();
  }

  Widget _key(String label, VoidCallback tap, {bool on = false}) => Padding(
        padding: const EdgeInsets.only(right: 6),
        child: OutlinedButton(
          onPressed: tap,
          style: OutlinedButton.styleFrom(minimumSize: const Size(46, 42), padding: const EdgeInsets.symmetric(horizontal: 10), backgroundColor: on ? Colors.orange.withValues(alpha: 0.3) : null),
          child: Text(label),
        ),
      );

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: Text(widget.project), toolbarHeight: 44, actions: [
          if (_closed) IconButton(tooltip: 'Reconectar', onPressed: _open, icon: const Icon(Icons.refresh)),
          IconButton(tooltip: 'Letra menor', onPressed: () => setState(() => _font = (_font - 1).clamp(7, 22)), icon: const Icon(Icons.text_decrease)),
          IconButton(tooltip: 'Letra maior', onPressed: () => setState(() => _font = (_font + 1).clamp(7, 22)), icon: const Icon(Icons.text_increase)),
        ]),
        body: SafeArea(
          child: Column(children: [
            Expanded(child: TerminalView(terminal, autofocus: true, deleteDetection: true, textStyle: TerminalStyle(fontSize: _font))),
            SizedBox(
              height: 46,
              child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 6), children: [
                _key('ESC', () => _send('\x1b')),
                _key('TAB', () => _send('\t')),
                _key('⇧TAB', () => _send('\x1b[Z')),
                _key('CTRL', () => setState(() => _ctrl = !_ctrl), on: _ctrl),
                _key('^C', () => _send('\x03')),
                _key('↑', () => terminal.keyInput(TerminalKey.arrowUp)),
                _key('↓', () => terminal.keyInput(TerminalKey.arrowDown)),
                _key('←', () => terminal.keyInput(TerminalKey.arrowLeft)),
                _key('→', () => terminal.keyInput(TerminalKey.arrowRight)),
                _key('tmux', () => _send('\x01')), // prefixo do tmux do /dev/raid (Ctrl+A)
                _key('zoom', () => _send('\x01z')),
                _key('painel', () => _send('\x01o')),
                _key('rolar', () => _send('\x01[')),
              ]),
            ),
          ]),
        ),
      );
}
