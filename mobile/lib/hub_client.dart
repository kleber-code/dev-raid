import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'ssh_link.dart';

const hubPort = 8114;

/// Um PC da rede rodando o serviço `hub`. É identificado pelo NOME (hostname); o IP muda à vontade.
class HubPeer {
  final String name;
  String ip;

  /// O que o PC faz: "raid" (voz para o /dev/raid), "stream" (OBS).
  List<String> roles;
  bool ok;

  /// Resposta de /status deste PC; vazio enquanto não chega.
  Map<String, dynamic> status;

  /// Conferências seguidas sem resposta (uma só não derruba o PC: o WiFi do tablet falha de vez em quando).
  int misses = 0;
  HubPeer(this.name, this.ip, this.roles, {this.ok = false, this.status = const {}});

  Map<String, dynamic> get pc => (status['pc'] as Map?)?.cast<String, dynamic>() ?? const {};
  Map<String, dynamic> get obs => (status['obs'] as Map?)?.cast<String, dynamic>() ?? const {};
}

/// Estado da ligação com os PCs (um só para o app inteiro).
class HubState {
  /// Pelo menos um PC respondendo com o token aceito.
  final bool ok;
  final String text;

  /// PCs conhecidos, inclusive os que estão fora no momento ([HubPeer.ok] falso).
  final List<HubPeer> peers;
  const HubState(this.ok, this.text, [this.peers = const []]);

  Iterable<HubPeer> get _on => peers.where((p) => p.ok);
  Map<String, dynamic> get obs => _on.map((p) => p.obs).firstWhere((o) => o['ok'] == true, orElse: () => const {});
  bool get live => obs['live'] == true;
  bool get rec => obs['rec'] == true;
  bool get game => _on.any((p) => p.status['jogo'] == true);
  bool get vulnix => _on.any((p) => p.status['vulnix'] == true);
}

class HubResp {
  final int code;
  final List<int> body;
  final String mime;
  HubResp(this.code, this.body, this.mime);
  Map<String, dynamic> get json {
    try {
      final j = jsonDecode(utf8.decode(body));
      return j is Map<String, dynamic> ? j : {};
    } catch (_) {
      return {};
    }
  }
}

/// Acha os PCs na rede local, lembra deles pelo nome e manda cada pedido para o PC que faz aquilo.
/// O token (o mesmo em todos os PCs) chega por ADB, no arquivo `raid.token` da pasta do app; nunca vai no APK.
class Hub {
  Hub._();
  static final Hub I = Hub._();

  final state = ValueNotifier<HubState>(const HubState(false, 'procurando os PCs…'));
  final _peers = <String, HubPeer>{};
  String? _dir;
  String token = '';
  String _problem = '';
  bool _started = false, _busy = false;
  int _n = 0;

  /// Com SSH configurado, tudo vai pelo servidor; senão, pelo serviço `hub` na rede local.
  bool get overSsh => SshLink.I.configured;
  bool get configured => overSsh || token.isNotEmpty;

  bool get ready => overSsh ? state.value.ok : token.isNotEmpty && _peers.values.any((p) => p.ok);

  /// Por que não dá para falar com o PC agora (null = dá). Separa "falta o token no tablet" de "PC fora da rede".
  String? get problem {
    if (overSsh) return state.value.ok ? null : (_problem.isNotEmpty ? _problem : 'conectando ao servidor…');
    if (token.isEmpty) return 'falta o token do PC';
    if (_peers.isEmpty) return 'nenhum PC encontrado na rede';
    if (!_peers.values.any((p) => p.ok)) return _problem.isNotEmpty ? _problem : 'PC fora da rede: procurando…';
    return null;
  }

  Future<void> start() async {
    if (_started) return;
    _started = true;
    try {
      _dir = (await getExternalStorageDirectory())?.path;
    } catch (_) {}
    _dir ??= (await getApplicationSupportDirectory()).path;
    await SshLink.I.load((await getApplicationSupportDirectory()).path);   // a chave fica na pasta privada
    await _loadToken();
    await _loadPeers();
    await refresh();
    Timer.periodic(const Duration(seconds: 6), (_) => refresh());
  }

  /// Token digitado ou colado no próprio app (fica na pasta do app; o mesmo arquivo que o ADB entregaria).
  Future<void> saveToken(String t) async {
    token = t.trim();
    try {
      await File('$_dir/hub.token').writeAsString(token);
    } catch (_) {}
    await refresh(scan: true);
  }

  Future<void> _loadToken() async {
    for (final name in ['hub.token', 'raid.token']) {
      try {
        final t = (await File('$_dir/$name').readAsString()).trim();
        if (t.isNotEmpty) {
          token = t;
          return;
        }
      } catch (_) {}
    }
  }

  // PCs já vistos (nome, último IP, papéis): na próxima vez o tablet tenta o IP antigo antes de varrer a rede.
  Future<void> _loadPeers() async {
    try {
      final j = jsonDecode(await File('$_dir/hub.peers').readAsString()) as Map;
      j.forEach((name, v) => _peers['$name'] = HubPeer('$name', '${v['ip']}', ((v['papeis'] as List?) ?? const []).cast<String>()));
    } catch (_) {}
  }

  Future<void> _savePeers() async {
    try {
      await File('$_dir/hub.peers').writeAsString(jsonEncode({for (final p in _peers.values) p.name: {'ip': p.ip, 'papeis': p.roles}}));
    } catch (_) {}
  }

  /// Esquece os PCs que estão fora (por exemplo, um PC que trocou de nome).
  Future<void> forgetMissing() async {
    _peers.removeWhere((_, p) => !p.ok);
    await _savePeers();
    _publish();
  }

  Future<Map<String, dynamic>?> _ping(String ip) async {
    final c = HttpClient()..connectionTimeout = const Duration(milliseconds: 500);
    try {
      final r = await (await c.getUrl(Uri.parse('http://$ip:$hubPort/ping'))).close().timeout(const Duration(seconds: 2));
      final j = jsonDecode(await r.transform(utf8.decoder).join());
      return j is Map<String, dynamic> && (j['servico'] == 'hub' || j['servico'] == 'raid-voice') ? j : null;
    } catch (_) {
      return null;
    } finally {
      c.close(force: true);
    }
  }

  /// Confere cada PC conhecido e varre a rede quando falta algum (chamado a cada 6 s e pelo toque na barra).
  Future<void> refresh({bool scan = false}) async {
    if (overSsh) return _refreshSsh();
    if (_busy) return;
    _busy = true;
    try {
      if (token.isEmpty) await _loadToken();
      _problem = '';
      await Future.wait(_peers.values.map(_check));
      _n++;
      // Varre se pediram, se não há ninguém, se algum PC conhecido sumiu, ou de vez em quando para achar PC novo.
      if (scan || _peers.isEmpty || _peers.values.any((p) => !p.ok) || _n % 20 == 0) await _scan();
      _publish();
    } finally {
      _busy = false;
    }
  }

  Future<void> _refreshSsh() async {
    if (_busy) return;
    _busy = true;
    final host = SshLink.I.host;
    try {
      final r = await SshLink.I.rpc('/status', null, 20);
      if (r.code == 200) {
        _problem = '';
        final name = '${(r.json['pc'] as Map?)?['nome'] ?? host}';
        state.value = HubState(true, 'conectado · $name', [HubPeer(name, host, ['raid'], ok: true, status: r.json)]);
      } else {
        _problem = '${r.json['erro'] ?? 'o servidor respondeu ${r.code}'}';
        state.value = HubState(false, _problem);
      }
    } catch (e) {
      _problem = e is SocketException ? e.message : 'o servidor demorou para responder';
      state.value = HubState(false, _problem);
    } finally {
      _busy = false;
    }
  }

  Future<HubResp> _ssh(String path, Map<String, dynamic>? body, int seconds) async {
    final r = await SshLink.I.rpc(path, body, seconds);
    return HubResp(r.code, utf8.encode(jsonEncode(r.json)), 'application/json');
  }

  Future<void> _check(HubPeer p) async {
    if (token.isEmpty) {
      p.ok = false;
      return;
    }
    try {
      var r = await _request(p.ip, 'GET', '/status', null, '', 5);
      if (r.code == 401) {
        // O token do PC pode ter sido trocado e reenviado por ADB: relê o arquivo antes de desistir.
        final old = token;
        await _loadToken();
        if (token != old) r = await _request(p.ip, 'GET', '/status', null, '', 5);
      }
      if (r.code == 401) {
        p.ok = false;
        _problem = 'o PC ${p.name} recusou o token deste celular';
        return;
      }
      p.misses = 0;
      // Serviço antigo (raid-voice) não tem /status: vale a resposta, sem os detalhes.
      p.ok = true;
      p.status = r.code == 200 ? r.json : const {};
      final roles = (p.status['papeis'] as List?)?.cast<String>();
      if (roles != null) p.roles = roles;
    } catch (_) {
      // Só sai do ar na segunda falha seguida. Aí pode ter mudado de IP: a varredura acha de novo pelo nome.
      if (++p.misses >= 2) p.ok = false;
    }
  }

  // Varre a sub-rede inteira, em blocos de 64, e registra todo PC que responder como `hub`.
  Future<void> _scan() async {
    try {
      final prefixes = <String>{};
      for (final i in await NetworkInterface.list(type: InternetAddressType.IPv4)) {
        for (final a in i.addresses) {
          final p = a.address.split('.');
          if (p.length == 4 && !a.isLoopback && !a.address.startsWith('169.254')) prefixes.add('${p[0]}.${p[1]}.${p[2]}');
        }
      }
      if (prefixes.isEmpty) {
        _problem = 'sem Wi-Fi';
        return;
      }
      final known = {for (final p in _peers.values.where((p) => p.ok)) p.ip};
      var changed = false;
      for (final pre in prefixes) {
        for (var start = 1; start < 255; start += 64) {
          await Future.wait(List.generate(64, (k) async {
            final ip = '$pre.${start + k}';
            if (start + k > 254 || known.contains(ip)) return;
            try {
              (await Socket.connect(ip, hubPort, timeout: const Duration(milliseconds: 450))).destroy();
            } catch (_) {
              return;
            }
            final j = await _ping(ip);
            if (j == null) return;
            final name = '${j['nome'] ?? ip}';
            final roles = ((j['papeis'] as List?) ?? const []).cast<String>();
            final p = _peers.putIfAbsent(name, () => HubPeer(name, ip, roles));
            p.ip = ip;
            p.roles = roles;
            changed = true;
            await _check(p);
          }));
        }
      }
      if (changed) await _savePeers();
    } catch (_) {}
  }

  void _publish() {
    final all = _peers.values.toList()..sort((a, b) => a.name.compareTo(b.name));
    final on = all.where((p) => p.ok).toList();
    final String text;
    if (_problem.isNotEmpty) {
      text = _problem;
    } else if (token.isEmpty) {
      text = 'sem token do PC';
    } else if (on.isEmpty) {
      text = all.isEmpty ? 'nenhum PC encontrado' : 'procurando ${all.map((p) => p.name).join(' e ')}…';
    } else {
      text = 'conectado · ${on.map((p) => p.name).join(' + ')}';
    }
    state.value = HubState(on.isNotEmpty, text, all);
  }

  /// PC que atende o caminho pedido: /stream, /obs e /vulnix vão para quem tem o papel "stream"; a voz, para quem tem "raid".
  HubPeer _peerFor(String path) {
    final role = path.startsWith('/stream') || path.startsWith('/obs') || path.startsWith('/vulnix') ? 'stream' : 'raid';
    final what = role == 'stream' ? 'o PC do OBS' : 'o PC do /dev/raid';
    final withRole = _peers.values.where((p) => p.roles.contains(role)).toList();
    final on = withRole.where((p) => p.ok).toList();
    // Dois PCs com OBS configurado: vale o que está com o OBS aberto agora.
    if (on.isNotEmpty) return on.firstWhere((p) => role != 'stream' || p.obs['ok'] == true, orElse: () => on.first);
    if (withRole.isNotEmpty) throw SocketException('${withRole.first.name} ($what) está fora da rede');
    // Ninguém declara esse papel (um PC só, ou OBS ainda sem WebSocket): pede a quem estiver ligado, que explica o que falta.
    final any = _peers.values.where((p) => p.ok).toList();
    if (any.isEmpty) throw const SocketException('nenhum PC ligado');
    return any.first;
  }

  Future<HubResp> get(String path, {int seconds = 8}) async => overSsh ? _ssh(path, null, seconds + 8) : _request(_peerFor(path).ip, 'GET', path, null, '', seconds);

  Future<HubResp> post(String path, List<int> body, String ctype, {int seconds = 60}) async => overSsh ? _ssh(path, null, seconds) : _request(_peerFor(path).ip, 'POST', path, body, ctype, seconds);

  Future<HubResp> postJson(String path, Map<String, dynamic> body, {int seconds = 8}) async => overSsh
      ? _ssh(path, body, seconds + 8)
      : _request(_peerFor(path).ip, 'POST', path, utf8.encode(jsonEncode(body)), 'application/json', seconds);

  Future<HubResp> _request(String ip, String method, String path, List<int>? body, String ctype, int seconds) async {
    final c = HttpClient()..connectionTimeout = const Duration(seconds: 4);
    try {
      final rq = await c.openUrl(method, Uri.parse('http://$ip:$hubPort$path'));
      rq.headers.set('X-Hub-Token', token);
      if (body != null) {
        rq.headers.set('Content-Type', ctype);
        rq.contentLength = body.length;
        rq.add(body);
      }
      final r = await rq.close().timeout(Duration(seconds: seconds));
      final bytes = await r.fold<List<int>>(<int>[], (a, b) => a..addAll(b));
      return HubResp(r.statusCode, bytes, r.headers.contentType?.mimeType ?? '');
    } finally {
      c.close(force: true);
    }
  }
}
