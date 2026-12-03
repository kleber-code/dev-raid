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
      SshLink.I.close();
    }
  });

  test('aspas e respostas ruins', () {
    expect(SshLink.quote("a'; rm -rf x; '"), "'a'\\''; rm -rf x; '\\'''");
    expect(SshLink.parse('bash: raidpoint: not found').code, 502);
    expect(SshLink.parse('{"code":200,"json":{"ok":true}}').json['ok'], true);
  });
}
