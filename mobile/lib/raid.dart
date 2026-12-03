import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';
import 'ansi.dart';
import 'hub_client.dart';
import 'voice_gate.dart';

const kText = Color(0xFFE6EDF3);

class Msg {
  final bool me;
  final String text;
  Msg(this.me, this.text);
}

/// Um agente (Claude, Codex…) aberto num painel do tmux do projeto. Terminal comum não chega ao celular.
class Pane {
  final String id, name;
  final int idle;
  Pane(Map j)
      : id = '${j['id']}',
        name = '${j['nome']}',
        idle = (j['parado_s'] as num?)?.toInt() ?? 999;
  bool get working => idle < 6;
}

class Project {
  final String name, folder, state, prompt;
  final bool remote, open;
  final List<Pane> agents;
  Project(Map j)
      : name = '${j['nome']}',
        folder = '${j['pasta'] ?? ''}',
        state = '${j['estado'] ?? 'fechado'}',
        prompt = '${j['pedido'] ?? ''}',
        remote = j['remoto'] == true,
        open = j['aberto'] == true,
        agents = [
          for (final p in (j['paineis'] as List? ?? const []))
            if ((p as Map)['agente'] == true) Pane(p)
        ];
}

enum RaidView { home, project, orchestrator }

/// Tudo o que o app sabe e faz: projetos, agente escolhido, tela do agente, voz e envio. As telas só desenham isto.
class Raid extends ChangeNotifier {
  Raid._();
  static final Raid I = Raid._();

  late final _rec = AudioRecorder(); // late: só cria o plugin quando o microfone é usado
  late final _player = AudioPlayer();
  final _gate = VoiceGate();
  final _manual = BytesBuilder(copy: false);
  final _queue = <Uint8List>[];
  final _lastPane = <String, String>{};

  final level = ValueNotifier<double>(0);
  final draft = TextEditingController();
  final hist = <Msg>[];

  var projects = <Project>[];
  var presets = <String>[];
  String wake = 'computador';
  RaidView view = RaidView.home;
  String? sel, pane;
  String out = '';
  var spans = const <TextSpan>[];
  String? raidError, note;

  // Preferências (ficam no aparelho).
  bool hands = true, speak = true, wrap = true;
  double zoom = 1.0;

  bool recording = false, busy = false, sttBusy = false, heard = false, loaded = false;
  int count = 0; // contagem do envio automático (mãos livres); 0 = nada pendente
  bool _micOn = false, _talking = false, _waitingHub = false, _active = true, _started = false;
  bool _loadingProjects = false, _loadingOut = false;
  int _tick = 0;
  String? _dir;
  Timer? _countdown, _poll, _autoStop, _talkEnd;
  StreamSubscription<Uint8List>? _micSub;

  Project? get project => projects.where((p) => p.name == sel).firstOrNull;
  Pane? get target => project?.agents.where((p) => p.id == pane).firstOrNull;
  HubState get hub => Hub.I.state.value;

  Future<void> start() async {
    if (_started) return;
    _started = true;
    try {
      _dir = (await getApplicationSupportDirectory()).path;
      final j = jsonDecode(await File('$_dir/prefs.json').readAsString()) as Map;
      hands = j['hands'] != false;
      speak = j['speak'] != false;
      wrap = j['wrap'] != false;
      zoom = ((j['zoom'] as num?)?.toDouble() ?? 1.0).clamp(0.6, 2.2);
    } catch (_) {}
    Hub.I.state.addListener(_onHub);
    _player.onPlayerComplete.listen((_) => _talkDone());
    await Hub.I.start();
    _startPoll();
    loadProjects();
    if (hands) setHands(true);
  }

  void _savePrefs() {
    try {
      File('$_dir/prefs.json').writeAsString(jsonEncode({'hands': hands, 'speak': speak, 'wrap': wrap, 'zoom': zoom}));
    } catch (_) {}
  }

  void _startPoll() {
    _poll?.cancel();
    _poll = Timer.periodic(const Duration(seconds: 2), (_) {
      if (!_active) return;
      if (view == RaidView.project && pane != null) loadOut();
      if (++_tick % 2 == 0) loadProjects();
    });
  }

  /// App em primeiro plano ou não: em segundo plano não consulta o PC nem escuta.
  Future<void> setActive(bool on) async {
    if (_active == on) return;
    _active = on;
    if (!on) {
      if (recording) await stopRec(discard: true);
      await _stopMic();
    } else {
      Hub.I.refresh();
      loadProjects();
      if (hands) setHands(true);
    }
  }

  void _onHub() {
    if (_waitingHub && Hub.I.problem == null) {
      setHands(true);
      loadProjects();
    }
    notifyListeners();
  }

  void _set(String? s) {
    note = s;
    notifyListeners();
  }

  String _err(Object e) => e is SocketException ? e.message : (e is TimeoutException ? 'o PC demorou para responder' : '$e');

  // ---- preferências ----
  void setSpeak(bool v) {
    speak = v;
    if (!v) _player.stop();
    _savePrefs();
    notifyListeners();
  }

  void setWrap(bool v) {
    wrap = v;
    _render();
    _savePrefs();
    notifyListeners();
  }

  void setZoom(double z) {
    zoom = z.clamp(0.6, 2.2);
    _savePrefs();
    notifyListeners();
  }

  // ---- projetos e agentes ----
  Future<void> loadProjects() async {
    if (_loadingProjects || Hub.I.problem != null) return;
    _loadingProjects = true;
    try {
      final remote = project?.remote == true && view == RaidView.project ? '?detalhe=${Uri.encodeQueryComponent(sel!)}' : '';
      final r = await Hub.I.get('/raid/projects$remote', seconds: 12);
      final j = r.json;
      if (r.code != 200 || j['ok'] != true) {
        raidError = '${j['erro'] ?? 'o PC respondeu ${r.code}'}';
      } else {
        raidError = null;
        loaded = true;
        projects = [for (final p in (j['projetos'] as List? ?? const [])) Project(p as Map)];
        presets = ((j['agentes'] as List?) ?? const []).cast<String>();
        wake = '${j['palavra'] ?? wake}';
        _fixPane();
      }
    } catch (e) {
      raidError = _err(e);
    } finally {
      _loadingProjects = false;
      notifyListeners();
    }
  }

  // Mantém o agente escolhido enquanto ele existir; senão cai no último usado ou no primeiro agente do projeto.
  void _fixPane() {
    final p = project;
    final before = pane;
    if (p == null) {
      pane = null;
    } else if (!p.agents.any((x) => x.id == pane)) {
      pane = p.agents.any((x) => x.id == _lastPane[p.name]) ? _lastPane[p.name] : p.agents.firstOrNull?.id;
    }
    if (pane != before) {
      out = '';
      spans = const [];
      if (pane != null) loadOut();
    }
  }

  void goHome() {
    view = RaidView.home;
    notifyListeners();
  }

  void openOrchestrator() {
    view = RaidView.orchestrator;
    notifyListeners();
  }

  void openProject(String name, {String? agent}) {
    view = RaidView.project;
    if (sel != name) {
      out = '';
      spans = const [];
      pane = null;
    }
    sel = name;
    if (agent != null) {
      if (pane != agent) {
        out = '';
        spans = const [];
      }
      pane = agent;
      _lastPane[name] = agent;
    }
    _fixPane();
    notifyListeners();
    if (project?.remote == true) loadProjects();
    if (pane != null) loadOut();
  }

  Future<void> loadOut() async {
    final p = sel, a = pane;
    if (_loadingOut || p == null || a == null || Hub.I.problem != null) return;
    _loadingOut = true;
    try {
      final q = 'projeto=${Uri.encodeQueryComponent(p)}&painel=${Uri.encodeQueryComponent(a)}&linhas=160';
      final r = await Hub.I.get('/raid/output?$q', seconds: 10);
      final j = r.json;
      if (p == sel && a == pane && j['ok'] == true && '${j['texto']}' != out) {
        out = '${j['texto']}';
        _render();
        notifyListeners();
      }
    } catch (_) {
      // o estado da ligação já aparece no topo; a próxima volta tenta de novo
    } finally {
      _loadingOut = false;
    }
  }

  // Com quebra de linha, as réguas do terminal (──────) encolhem para caber na largura do celular.
  static final _rule = RegExp(r'[─━═╌┄-]{24,}');
  void _render() => spans = ansiSpans(wrap ? out.replaceAllMapped(_rule, (m) => m[0]!.substring(0, 24)) : out, fg: kText);

  /// Abre um agente no projeto escolhido (se o projeto está fechado no PC, ele abre junto).
  Future<void> spawn({String agent = '', String text = ''}) async {
    final p = project;
    if (p == null) return feedback('escolha um projeto primeiro');
    if (busy) return;
    busy = true;
    _set(p.open ? 'abrindo um agente em ${p.name}…' : 'abrindo ${p.name} e um agente…');
    try {
      final r = await Hub.I.postJson('/raid/spawn', {'projeto': p.name, 'agente': agent, 'text': text}, seconds: 40);
      final j = r.json;
      if (j['ok'] == true) {
        final a = j['painel'] as Map;
        if (text.isNotEmpty) draft.clear();
        feedback('${a['nome']} aberto em ${p.name}${a['isolado'] == true ? ', em worktree separado' : ''}', say: true);
        await loadProjects();
        openProject(p.name, agent: '${a['id']}');
      } else {
        feedback('${j['erro'] ?? 'o PC respondeu ${r.code}'}', say: true);
      }
    } catch (e) {
      feedback(_err(e));
    }
    busy = false;
    notifyListeners();
  }

  /// Aperta uma tecla no agente escolhido (responder a uma pergunta dele, interromper, andar num menu).
  Future<void> key(String k, {bool spoken = false}) async {
    final p = project, t = target;
    if (p == null || t == null) return feedback('escolha um agente primeiro', say: spoken);
    try {
      final r = await Hub.I.postJson('/raid/key', {'projeto': p.name, 'painel': t.id, 'tecla': k}, seconds: 10);
      final j = r.json;
      if (j['ok'] != true) return feedback('${j['erro'] ?? 'o PC respondeu ${r.code}'}', say: spoken);
      if (spoken) feedback('tecla $k em ${t.name}');
      Timer(const Duration(milliseconds: 400), loadOut);
    } catch (e) {
      feedback(_err(e), say: spoken);
    }
  }

  // ---- microfone ----
  Future<bool> _startMic() async {
    if (_micOn) return true;
    if (!await _rec.hasPermission()) {
      _set('sem permissão de microfone (toque de novo e permita)');
      return false;
    }
    try {
      final st = await _rec.startStream(const RecordConfig(encoder: AudioEncoder.pcm16bits, sampleRate: 16000, numChannels: 1));
      _micSub = st.listen(_onAudio);
      _micOn = true;
      return true;
    } catch (e) {
      _set('o microfone não abriu: $e');
      return false;
    }
  }

  Future<void> _stopMic() async {
    if (!_micOn) return;
    _micOn = false;
    await _micSub?.cancel();
    _micSub = null;
    try {
      await _rec.stop();
    } catch (_) {}
    level.value = 0;
  }

  void _onAudio(Uint8List chunk) {
    if (recording) {
      _manual.add(chunk);
      _gate.add(chunk); // só para o medidor de volume
      level.value = _gate.level;
      return;
    }
    if (!hands || _talking) return; // enquanto o celular fala, não escuta a própria voz
    final done = _gate.add(chunk);
    level.value = _gate.level;
    if (_gate.speaking != heard) {
      heard = _gate.speaking;
      notifyListeners();
    }
    for (final u in done) {
      if (_queue.length < 3) _queue.add(u);
    }
    if (done.isNotEmpty) _drain();
  }

  Future<void> setHands(bool on) async {
    if (on && Hub.I.overSsh) {
      hands = false; // o reconhecimento de voz mora no hub do PC
      return notifyListeners();
    }
    final problem = Hub.I.problem;
    if (on && problem != null) {
      // Ainda sem o PC (app acabou de abrir, Wi-Fi voltando): liga sozinho quando a ligação chegar.
      _waitingHub = true;
      return;
    }
    _waitingHub = false;
    cancelPending();
    _gate.reset();
    _queue.clear();
    if (on) {
      if (recording) await stopRec(discard: true);
      if (!await _startMic()) on = false;
    } else if (!recording) {
      await _stopMic();
    }
    hands = on;
    heard = false;
    _savePrefs();
    _set(on ? 'ouvindo: diga "$wake" e o comando' : null);
  }

  /// Toque no microfone: grava até o próximo toque (ou 60 s). Em mãos livres o microfone continua ouvindo depois.
  Future<void> tapMic() async {
    if (Hub.I.overSsh) return _set('por SSH, dite pelo microfone do teclado');
    if (recording) return stopRec();
    if (sttBusy) return;
    final problem = Hub.I.problem;
    if (problem != null) return _set(problem);
    cancelPending();
    _manual.clear();
    _gate.reset();
    if (!await _startMic()) return;
    recording = true;
    _set('gravando… toque para parar');
    _autoStop = Timer(const Duration(seconds: 60), stopRec);
  }

  Future<void> stopRec({bool discard = false}) async {
    _autoStop?.cancel();
    if (!recording) return;
    final pcm = _manual.takeBytes();
    recording = false;
    notifyListeners();
    _gate.reset();
    if (!hands) await _stopMic();
    if (discard || pcm.length < 16000) return _set(discard ? null : 'gravação curta demais'); // menos de meio segundo
    await _transcribe(pcm, manual: true);
  }

  Future<void> _drain() async {
    while (_queue.isNotEmpty && !sttBusy) {
      await _transcribe(_queue.removeAt(0), manual: false);
    }
  }

  Future<void> _transcribe(Uint8List pcm, {required bool manual}) async {
    sttBusy = true;
    if (manual || count > 0) _set('transcrevendo…');
    try {
      final r = await Hub.I.post('/stt', wavFromPcm(pcm), 'application/octet-stream', seconds: 90);
      final j = r.json;
      if (r.code == 200 && j['ok'] == true) {
        await _heardText('${j['text'] ?? ''}'.trim(), (j['comando'] as Map?) ?? const {}, manual);
      } else if (manual || r.code != 429) {
        _set('reconhecimento de voz: ${j['erro'] ?? 'o PC respondeu ${r.code}'}');
      }
    } catch (e) {
      _set(_err(e));
    }
    sttBusy = false;
    notifyListeners();
  }

  // ---- comandos de voz ----
  Future<void> _heardText(String text, Map cmd, bool manual) async {
    final action = '${cmd['acao'] ?? 'ditar'}', called = cmd['chamou'] == true, rest = '${cmd['texto'] ?? ''}';
    if (text.isEmpty) {
      if (manual) _set('não ouvi nada, tente de novo');
      return;
    }
    // Durante a contagem do envio, "cancela" e "envia" valem sem a palavra de comando.
    if (count > 0 && (action == 'cancelar' || action == 'enviar')) {
      if (action == 'cancelar') return cancel(spoken: true);
      cancelPending();
      return send();
    }
    if (!called) {
      // Gravação pelo botão: o que foi dito é a mensagem (junta ao que já está escrito) e só vai com ENVIAR.
      if (!manual) return _set('ouvi sem "$wake" e ignorei: ${_short(text)}');
      final old = draft.text.trim();
      draft.text = old.isEmpty ? text : '$old $text';
      return _set('confira e toque em enviar');
    }
    switch (action) {
      case 'nada':
        return feedback('diga o comando depois de "$wake"');
      case 'cancelar':
        return cancel(spoken: true);
      case 'enviar':
        cancelPending();
        return send();
      case 'parar':
        await setHands(false);
        return feedback('mãos livres desligado');
      case 'lista':
        goHome();
        final open = projects.where((p) => p.open).map((p) => p.name).toList();
        return feedback(open.isEmpty ? 'nenhum projeto aberto no PC' : 'abertos: ${open.join(', ')}', say: true);
      case 'orquestrador':
        openOrchestrator();
        return feedback('orquestrador', say: true);
      case 'projeto':
        final name = cmd['projeto'];
        if (name is! String) return feedback('não achei o projeto ${cmd['dito'] ?? ''}', say: true);
        openProject(name);
        if (rest.isNotEmpty) return _dictated(rest);
        final p = project;
        return feedback(
            p == null || p.agents.isNotEmpty ? 'projeto $name' : (p.open ? 'projeto $name, sem agente aberto' : 'projeto $name, fechado. Diga a tarefa para abrir'),
            say: true);
      case 'agente':
        final agents = project?.agents ?? const <Pane>[];
        final want = '${cmd['alvo'] ?? ''}'.toLowerCase(), n = int.tryParse(want);
        final hit = n != null ? (n >= 1 && n <= agents.length ? agents[n - 1] : null) : agents.where((a) => a.name.toLowerCase().contains(want)).firstOrNull;
        if (hit == null || sel == null) return feedback('não achei o agente $want neste projeto', say: true);
        openProject(sel!, agent: hit.id);
        return feedback('agente ${hit.name}', say: true);
      case 'tecla':
        final k = cmd['tecla'];
        if (k is! String) return feedback('não conheço a tecla ${cmd['dito'] ?? ''}', say: true);
        return key(k, spoken: true);
      case 'novo':
        if (view != RaidView.project || project == null) return feedback('diga primeiro o projeto', say: true);
        return spawn(agent: '${cmd['agente'] ?? ''}', text: rest);
      default:
        return _dictated(rest);
    }
  }

  String _short(String s) => s.length > 60 ? '${s.substring(0, 60)}…' : s;

  // Mensagem ditada: vai para o campo e, em mãos livres, é enviada depois de uma contagem que dá para cancelar.
  void _dictated(String text) {
    if (view == RaidView.home) return feedback('diga primeiro o projeto ou "orquestrador"', say: true);
    draft.text = text;
    if (!hands) return _set('confira e toque em enviar');
    _countdown?.cancel();
    count = 4;
    _set('envio em $count s · diga "cancela" para não enviar');
    _countdown = Timer.periodic(const Duration(seconds: 1), (t) {
      if (sttBusy) return; // ouviu algo durante a contagem: espera saber se foi "cancela"
      count--;
      if (count <= 0) {
        t.cancel();
        send();
      } else {
        _set('envio em $count s · diga "cancela" para não enviar');
      }
    });
  }

  void cancelPending() {
    _countdown?.cancel();
    if (count != 0) {
      count = 0;
      notifyListeners();
    }
  }

  void cancel({bool spoken = false}) {
    cancelPending();
    draft.clear();
    feedback('cancelado', say: spoken);
  }

  /// Aviso na tela e, com VOZ ligada em mãos livres, também falado (para não precisar olhar).
  void feedback(String msg, {bool say = false}) {
    _set(msg);
    if (say && hands && speak) _say(msg);
  }

  // ---- envio ----
  Future<void> send() async {
    cancelPending();
    final t = draft.text.trim();
    if (t.isEmpty || busy) return;
    final problem = Hub.I.problem;
    if (problem != null) return _set(problem);
    if (view == RaidView.orchestrator) return _sendOrchestrator(t);
    final p = project;
    if (view != RaidView.project || p == null) return feedback('escolha um projeto', say: true);
    final a = target;
    if (a == null) {
      if (p.agents.isEmpty) return spawn(text: t); // sem agente (ou projeto fechado): abre um já com a tarefa
      return feedback('escolha um agente', say: true);
    }
    busy = true;
    _set('enviando para ${a.name}…');
    try {
      final r = await Hub.I.postJson('/raid/send', {'projeto': p.name, 'painel': a.id, 'text': t}, seconds: 20);
      final j = r.json;
      if (j['ok'] == true) {
        draft.clear();
        feedback('enviado para ${a.name} em ${p.name}', say: true);
        Timer(const Duration(milliseconds: 900), loadOut);
      } else {
        feedback('não enviei: ${j['erro'] ?? 'o PC respondeu ${r.code}'}', say: true);
      }
    } catch (e) {
      feedback('não enviei: ${_err(e)}', say: true);
    }
    busy = false;
    notifyListeners();
  }

  Future<void> _sendOrchestrator(String t) async {
    busy = true;
    hist.add(Msg(true, t));
    draft.clear();
    _set('o orquestrador está trabalhando…');
    try {
      final r = await Hub.I.postJson('/chat', {'text': t}, seconds: 900);
      final j = r.json;
      final ok = r.code == 200 && j['ok'] == true;
      final ans = ok ? '${j['text']}' : 'ERRO: ${j['erro'] ?? 'o PC respondeu ${r.code}'}';
      hist.add(Msg(false, ans.isEmpty ? '(sem resposta)' : ans));
      note = ok ? null : 'o orquestrador não respondeu';
      if (speak && ok && ans.isNotEmpty) _say(ans);
    } catch (e) {
      hist.add(Msg(false, 'ERRO: ${_err(e)}'));
      note = 'falha ao falar com o PC';
    }
    busy = false;
    notifyListeners();
  }

  Future<void> _say(String text) async {
    try {
      final r = await Hub.I.postJson('/tts', {'text': text}, seconds: 60);
      if (r.code != 200 || !r.mime.contains('audio')) return;
      final tmp = await getTemporaryDirectory();
      final f = File('${tmp.path}/raid_tts.wav');
      await f.writeAsBytes(r.body, flush: true);
      await _player.stop();
      _talking = true;
      _gate.reset();
      _talkEnd?.cancel();
      _talkEnd = Timer(const Duration(seconds: 45), _talkDone); // garantia, se o fim do áudio não for avisado
      await _player.play(DeviceFileSource(f.path));
    } catch (_) {
      _talkDone();
    }
  }

  void _talkDone() {
    _talkEnd?.cancel();
    // Meio segundo de folga: o eco do alto-falante não vira frase.
    Timer(const Duration(milliseconds: 500), () {
      _talking = false;
      _gate.reset();
    });
  }
}
