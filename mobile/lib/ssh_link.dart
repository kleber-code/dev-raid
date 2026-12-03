import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dartssh2/dartssh2.dart';
import 'package:pinenacl/ed25519.dart';

class SshReply {
  final int code;
  final Map<String, dynamic> json;
  SshReply(this.code, this.json);
}

/// Ligação com um servidor por SSH: os pedidos viram `raidpoint rpc` e o terminal é o tmux do /dev/raid.
/// A chave nasce no aparelho e fica na pasta privada do app; ao servidor vai só a pública. A identidade do servidor é
/// guardada no primeiro acesso e, se mudar, a conexão é recusada.
class SshLink {
  SshLink._();
  static final SshLink I = SshLink._();

  String host = '', user = '', fingerprint = '', _pem = '', _dir = '';
  int port = 22;
  SSHClient? _client;
  Future<SSHClient>? _connecting;
  bool _badHost = false;

  bool get configured => host.isNotEmpty && user.isNotEmpty && _pem.isNotEmpty;

  Future<void> load(String dir) async {
    _dir = dir;
    try {
      _pem = await File('$dir/ssh_key').readAsString();
    } catch (_) {}
    try {
      final j = jsonDecode(await File('$dir/ssh.json').readAsString()) as Map;
      host = '${j['host'] ?? ''}';
      user = '${j['user'] ?? ''}';
      port = (j['port'] as num?)?.toInt() ?? 22;
      fingerprint = '${j['fingerprint'] ?? ''}';
    } catch (_) {}
  }

  Future<void> _save() => File('$_dir/ssh.json').writeAsString(jsonEncode({'host': host, 'user': user, 'port': port, 'fingerprint': fingerprint}));

  /// Linha para o `authorized_keys` do servidor; gera a chave na primeira vez.
  Future<String> publicKey() async {
    if (_pem.isEmpty) {
      final k = SigningKey.generate();
      _pem = OpenSSHEd25519KeyPair(Uint8List.fromList(k.verifyKey.asTypedList), Uint8List.fromList(k.asTypedList), 'devraid-celular').toPem();
      await File('$_dir/ssh_key').writeAsString(_pem);
    }
    return publicLine(_pem);
  }

  static String publicLine(String pem) => 'ssh-ed25519 ${base64.encode(SSHKeyPair.fromPem(pem).first.toPublicKey().encode())} devraid-celular';

  Future<void> configure(String newHost, int newPort, String newUser) async {
    if (newHost.trim() != host || newPort != port) fingerprint = '';
    host = newHost.trim();
    port = newPort;
    user = newUser.trim();
    await publicKey();
    await _save();
    close();
  }

  Future<void> forget() async {
    close();
    host = user = fingerprint = '';
    await _save();
  }

  void close() {
    _client?.close();
    _client = null;
    _connecting = null;
  }

  Future<SSHClient> client() {
    final c = _client;
    if (c != null && !c.isClosed) return Future.value(c);
    return _connecting ??= _connect().whenComplete(() => _connecting = null);
  }

  Future<SSHClient> _connect() async {
    _badHost = false;
    SSHClient? c;
    try {
      final socket = await SSHSocket.connect(host, port, timeout: const Duration(seconds: 8));
      c = SSHClient(
        socket,
        username: user,
        identities: SSHKeyPair.fromPem(_pem),
        onVerifyHostKey: (type, fp) {
          final seen = utf8.decode(fp, allowMalformed: true);
          if (fingerprint.isEmpty) {
            fingerprint = seen;
            _save();
          }
          _badHost = seen != fingerprint;
          return !_badHost;
        },
      );
      await c.authenticated.timeout(const Duration(seconds: 15));
      _client = c;
      return c;
    } catch (e) {
      c?.close();
      if (_badHost) throw const SocketException('a identidade do servidor mudou: conexão recusada');
      if (e is SSHAuthError) throw const SocketException('o servidor recusou a chave deste celular');
      if (e is SocketException || e is TimeoutException) rethrow;
      throw SocketException('SSH falhou: $e');
    }
  }

  static const _env = 'PATH="\$HOME/.local/bin:/usr/local/bin:\$PATH"';

  /// Aspas simples de shell.
  static String quote(String s) => "'${s.replaceAll("'", "'\\''")}'";

  Future<SshReply> rpc(String path, Map<String, dynamic>? body, int seconds) async {
    try {
      return await _rpc(path, body).timeout(Duration(seconds: seconds));
    } on SSHError catch (e) {
      close();
      throw SocketException('a conexão SSH caiu: $e');
    } on TimeoutException {
      close();
      rethrow;
    }
  }

  Future<SshReply> _rpc(String path, Map<String, dynamic>? body) async {
    final s = await (await client()).execute('$_env exec "\$HOME/.local/bin/raidpoint" rpc');
    final out = s.stdout.fold<List<int>>(<int>[], (a, b) => a..addAll(b));
    s.stderr.drain<void>();
    s.stdin.add(Uint8List.fromList(utf8.encode(jsonEncode({'path': path, 'body': body}))));
    await s.stdin.close();
    final text = utf8.decode(await out, allowMalformed: true);
    s.close();
    return parse(text);
  }

  static SshReply parse(String text) {
    try {
      final j = jsonDecode(text) as Map;
      return SshReply((j['code'] as num).toInt(), (j['json'] as Map).cast<String, dynamic>());
    } catch (_) {
      return SshReply(502, {'ok': false, 'erro': 'o servidor não tem o `raidpoint rpc` (atualize o /dev/raid nele)'});
    }
  }

  /// Terminal de verdade, ligado à sessão tmux do projeto.
  Future<SSHSession> terminal(String project, int width, int height) async => (await client()).execute(
        '$_env LANG=C.UTF-8 exec "\$HOME/.local/bin/raidpoint" open ${quote(project)}',
        pty: SSHPtyConfig(type: 'xterm-256color', width: width, height: height),
      );
}
