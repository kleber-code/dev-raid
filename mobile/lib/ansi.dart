import 'package:flutter/painting.dart';

const _base = <Color>[
  Color(0xFF1D252C), Color(0xFFFF5F56), Color(0xFF2FE068), Color(0xFFFFB020), Color(0xFF58B0FF), Color(0xFFD38CFF), Color(0xFF4FD6D6), Color(0xFFC9D1D9), //
  Color(0xFF7D8A96), Color(0xFFFF7B72), Color(0xFF6BFF95), Color(0xFFFFD166), Color(0xFF8CC8FF), Color(0xFFE2B3FF), Color(0xFF7FEAEA), Color(0xFFFFFFFF),
];

/// Cor da paleta de 256 do terminal.
Color ansi256(int n) {
  if (n < 16) return _base[n.clamp(0, 15)];
  if (n < 232) {
    final c = n - 16;
    int v(int x) => x == 0 ? 0 : 55 + 40 * x;
    return Color.fromARGB(255, v(c ~/ 36), v((c ~/ 6) % 6), v(c % 6));
  }
  final g = 8 + 10 * (n - 232).clamp(0, 23);
  return Color.fromARGB(255, g, g, g);
}

final _esc = RegExp('\x1b(?:\\[([0-9;:]*)([A-Za-z])|\\][^\x07\x1b]*(?:\x07|\x1b\\\\)|[()][A-Za-z0-9]|.)|[\x0e\x0f]');

/// Texto de terminal com códigos de cor (o que o `tmux capture-pane -e` devolve) -> trechos coloridos.
List<TextSpan> ansiSpans(String text, {required Color fg}) {
  final out = <TextSpan>[];
  Color? f, b;
  var bold = false, dim = false, italic = false, under = false, rev = false;

  void push(String s) {
    if (s.isEmpty) return;
    var c = f ?? fg;
    Color? bg = b;
    if (rev) {
      final t = bg ?? const Color(0xFF0A0F14);
      bg = c;
      c = t;
    }
    if (dim) c = c.withValues(alpha: 0.6);
    out.add(TextSpan(
        text: s,
        style: TextStyle(
            color: c,
            backgroundColor: bg,
            fontWeight: bold ? FontWeight.w700 : null,
            fontStyle: italic ? FontStyle.italic : null,
            decoration: under ? TextDecoration.underline : null)));
  }

  var at = 0;
  for (final m in _esc.allMatches(text)) {
    push(text.substring(at, m.start));
    at = m.end;
    if (m.group(2) != 'm') continue; // só cores e estilo; o resto (cursor, links) é descartado
    final p = (m.group(1) ?? '').split(RegExp('[;:]')).map((x) => int.tryParse(x) ?? 0).toList();
    if (p.isEmpty) p.add(0);
    for (var i = 0; i < p.length; i++) {
      final c = p[i];
      if (c == 0) {
        f = b = null;
        bold = dim = italic = under = rev = false;
      } else if (c == 1) {
        bold = true;
      } else if (c == 2) {
        dim = true;
      } else if (c == 3) {
        italic = true;
      } else if (c == 4) {
        under = true;
      } else if (c == 7) {
        rev = true;
      } else if (c == 22) {
        bold = dim = false;
      } else if (c == 23) {
        italic = false;
      } else if (c == 24) {
        under = false;
      } else if (c == 27) {
        rev = false;
      } else if (c >= 30 && c <= 37) {
        f = _base[c - 30];
      } else if (c == 39) {
        f = null;
      } else if (c >= 40 && c <= 47) {
        b = _base[c - 40];
      } else if (c == 49) {
        b = null;
      } else if (c >= 90 && c <= 97) {
        f = _base[c - 82];
      } else if (c >= 100 && c <= 107) {
        b = _base[c - 92];
      } else if (c == 38 || c == 48) {
        Color? col;
        if (i + 2 < p.length && p[i + 1] == 5) {
          col = ansi256(p[i + 2].clamp(0, 255));
          i += 2;
        } else if (i + 4 < p.length && p[i + 1] == 2) {
          col = Color.fromARGB(255, p[i + 2].clamp(0, 255), p[i + 3].clamp(0, 255), p[i + 4].clamp(0, 255));
          i += 4;
        } else {
          break;
        }
        if (c == 38) {
          f = col;
        } else {
          b = col;
        }
      }
    }
  }
  push(text.substring(at));
  return out;
}
