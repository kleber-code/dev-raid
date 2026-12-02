import 'dart:math';
import 'dart:typed_data';

/// Corta a fala do microfone em frases: recebe PCM de 16 bits (mono) em pedaços e devolve cada frase inteira
/// quando a pessoa para de falar. Sem plugin: só volume, com piso de ruído que se ajusta ao ambiente.
class VoiceGate {
  VoiceGate({this.rate = 16000, this.minLevel = 350, this.silenceMs = 900, this.maxSeconds = 30});

  final int rate;

  /// Volume mínimo (RMS, 0..32768) para contar como fala, mesmo em ambiente silencioso.
  final double minLevel;

  /// Silêncio que encerra a frase.
  final int silenceMs;
  final int maxSeconds;

  static const _frameMs = 20;
  int get _frameBytes => rate * _frameMs ~/ 1000 * 2;

  final _carry = BytesBuilder(copy: false);
  final _pre = <Uint8List>[]; // 300 ms antes da fala, para não cortar a primeira sílaba
  final _utt = BytesBuilder(copy: false);
  double _floor = 120;
  int _loud = 0, _quiet = 0, _voiced = 0, _frames = 0;
  double _sum = 0;

  bool speaking = false;

  /// Volume do último quadro, 0..1 (para o medidor da tela).
  double level = 0;

  double get threshold => max(minLevel, _floor * 3);

  void reset() {
    _carry.clear();
    _pre.clear();
    _utt.clear();
    speaking = false;
    _loud = _quiet = _voiced = _frames = 0;
    _sum = 0;
    level = 0;
  }

  /// Entrega um pedaço do microfone; devolve as frases que terminaram nele (quase sempre nenhuma ou uma).
  List<Uint8List> add(Uint8List chunk) {
    _carry.add(chunk);
    if (_carry.length < _frameBytes) return const [];
    final all = _carry.takeBytes();
    final out = <Uint8List>[];
    var i = 0;
    for (; i + _frameBytes <= all.length; i += _frameBytes) {
      final u = _frame(Uint8List.sublistView(all, i, i + _frameBytes));
      if (u != null) out.add(u);
    }
    if (i < all.length) _carry.add(Uint8List.sublistView(all, i));
    return out;
  }

  Uint8List? _frame(Uint8List f) {
    final d = ByteData.sublistView(f);
    var sq = 0.0;
    for (var i = 0; i + 1 < f.length; i += 2) {
      final v = d.getInt16(i, Endian.little);
      sq += v * v;
    }
    final rms = sqrt(sq / (f.length ~/ 2));
    level = min(1, rms / 6000);
    final isLoud = rms > threshold;

    if (!speaking) {
      _pre.add(Uint8List.fromList(f));
      if (_pre.length > 15) _pre.removeAt(0);
      if (isLoud) {
        if (++_loud >= 6) {
          // 120 ms seguidos acima do limiar: começou a falar
          speaking = true;
          for (final p in _pre) {
            _utt.add(p);
          }
          _pre.clear();
          _quiet = 0;
          _voiced = _loud;
          _frames = _loud;
          _sum = rms * _loud;
          _loud = 0;
        }
      } else {
        _loud = 0;
        _floor = _floor * 0.95 + rms * 0.05;
      }
      return null;
    }

    _utt.add(Uint8List.fromList(f));
    _frames++;
    _sum += rms;
    if (isLoud) {
      _voiced++;
      _quiet = 0;
    } else {
      _quiet++;
    }
    final tooLong = _frames * _frameMs >= maxSeconds * 1000;
    if (_quiet * _frameMs < silenceMs && !tooLong) return null;

    final bytes = _utt.takeBytes();
    final enough = _voiced * _frameMs >= 300;
    // Barulho contínuo (jogo na caixa de som) estoura o tempo máximo: ele vira o novo piso, para não disparar de novo.
    if (tooLong) _floor = _sum / _frames;
    speaking = false;
    _loud = _quiet = _voiced = _frames = 0;
    _sum = 0;
    return enough ? bytes : null;
  }
}

/// Embrulha PCM de 16 bits mono num arquivo WAV (o que o reconhecedor do PC recebe).
Uint8List wavFromPcm(Uint8List pcm, {int rate = 16000}) {
  final h = ByteData(44);
  void tag(int at, String s) {
    for (var i = 0; i < 4; i++) {
      h.setUint8(at + i, s.codeUnitAt(i));
    }
  }

  tag(0, 'RIFF');
  h.setUint32(4, 36 + pcm.length, Endian.little);
  tag(8, 'WAVE');
  tag(12, 'fmt ');
  h.setUint32(16, 16, Endian.little);
  h.setUint16(20, 1, Endian.little);
  h.setUint16(22, 1, Endian.little);
  h.setUint32(24, rate, Endian.little);
  h.setUint32(28, rate * 2, Endian.little);
  h.setUint16(32, 2, Endian.little);
  h.setUint16(34, 16, Endian.little);
  tag(36, 'data');
  h.setUint32(40, pcm.length, Endian.little);
  return (BytesBuilder(copy: false)
        ..add(h.buffer.asUint8List())
        ..add(pcm))
      .takeBytes();
}
