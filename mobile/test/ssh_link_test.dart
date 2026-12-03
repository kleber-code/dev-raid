import 'dart:io';
import 'package:dartssh2/dartssh2.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:devraid/ssh_link.dart';

void main() {
  test('gera uma chave que o OpenSSH aceita e que volta a carregar', () async {
    final dir = await Directory.systemTemp.createTemp('devraid-ssh');
    addTearDown(() => dir.delete(recursive: true));
    final line = await SshLink.I.load(dir.path).then((_) => SshLink.I.publicKey());
    expect(line, startsWith('ssh-ed25519 AAAA'));
    expect(SSHKeyPair.fromPem(await File('${dir.path}/ssh_key').readAsString()), hasLength(1));
    final pub = File('${dir.path}/k.pub')..writeAsStringSync('$line\n');
    expect((await Process.run('ssh-keygen', ['-l', '-f', pub.path])).exitCode, 0);

    // ligação real com um sshd, quando o teste recebe um (RAID_SSH=host:porta:usuario e a chave já autorizada)
    final alvo = Platform.environment['RAID_SSH'];
    if (alvo != null) {
      File(Platform.environment['RAID_SSH_PUB']!).writeAsStringSync('$line\n');
      final p = alvo.split(':');
      await SshLink.I.configure(p[0], int.parse(p[1]), p[2]);
      await Future<void>.delayed(const Duration(seconds: 3)); // o teste autoriza a chave
      final r = await SshLink.I.rpc('/status', null, 30);
      expect(r.code, 200, reason: '${r.json}');
      final projects = await SshLink.I.rpc('/raid/projects', null, 30);
      expect(projects.code, 200, reason: '${projects.json}');
      expect(SshLink.I.fingerprint, startsWith('SHA256:'));
      final p0 = (projects.json['projetos'] as List).first as Map;
      final painel = ((p0['paineis'] as List).first as Map)['id'];
      final tela = await SshLink.I.rpc('/raid/output?projeto=${p0['nome']}&painel=${Uri.encodeQueryComponent('$painel')}&linhas=40', null, 30);
      expect(tela.code, 200, reason: '${tela.json}');
      // o terminal de verdade: anexa na sessão tmux e recebe a tela
      final t = await SshLink.I.terminal('${p0['nome']}', 80, 30);
      final bytes = await t.stdout.first.timeout(const Duration(seconds: 15));
      expect(bytes, isNotEmpty);
      t.close();
      // identidade do servidor diferente da guardada: recusa
      SshLink.I.close();
      SshLink.I.fingerprint = 'SHA256:outra';
      await expectLater(SshLink.I.rpc('/status', null, 30), throwsA(isA<SocketException>()));
      // ignore: avoid_print
      print('projetos: ${(projects.json['projetos'] as List).map((p) => '${p['nome']}=${p['estado']}').join(', ')}; agentes: ${projects.json['agentes']}');
      SshLink.I.close();
    }
  });

  test('aspas e respostas ruins', () {
    expect(SshLink.quote("a'; rm -rf x; '"), "'a'\\''; rm -rf x; '\\'''");
    expect(SshLink.parse('bash: raidpoint: not found').code, 502);
    expect(SshLink.parse('{"code":200,"json":{"ok":true}}').json['ok'], true);
  });
}
