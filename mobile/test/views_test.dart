import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:devraid/ansi.dart';
import 'package:devraid/hub_client.dart';
import 'package:devraid/main.dart';
import 'package:devraid/raid.dart';

final _shots = Platform.environment['RAID_SHOTS'] ?? ''; // pasta para salvar fotos das telas (vazio = não salva)

Future<void> _fonts() async {
  final dir = '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts';
  final list = [
    ('Roboto', '$dir/Roboto-Regular.ttf'), ('Roboto', '$dir/Roboto-Bold.ttf'), ('Roboto', '$dir/Roboto-Black.ttf'), ('MaterialIcons', '$dir/MaterialIcons-Regular.otf'), //
    ('monospace', Platform.environment['MONO_FONT'] ?? '/usr/share/fonts/TTF/DejaVuSansMono.ttf'),
  ];
  for (final f in list) {
    final file = File(f.$2);
    if (!file.existsSync()) continue;
    final loader = FontLoader(f.$1)..addFont(file.readAsBytes().then((b) => ByteData.view(b.buffer)));
    await loader.load();
  }
}

const _screen = '\x1b[1m● \x1b[0mVou rodar os testes do hub e conferir o resultado antes de commitar.\n\n'
    '\x1b[32m  Ran 52 tests in 27.3s\x1b[0m\n  OK\n\n'
    '\x1b[33m● Posso fazer o push para origin/main?\x1b[0m\n  \x1b[36m❯ 1. Sim\x1b[0m\n    2. Sim, e não perguntar de novo\n    3. Não\n\n'
    '────────────────────────────────────────────────────────────────────────\n❯ \n────────────────────────────────────────────────────────────────────────\n  5h 8% · 7d 2%';

void _demo() {
  final r = Raid.I;
  Hub.I.token = 'x';
  Hub.I.state.value = HubState(true, 'conectado · satelite', [
    HubPeer('satelite', '192.168.0.5', ['raid'], ok: true, status: {
      'pc': {'nome': 'satelite', 'carga': 23, 'memoria': 61}
    })
  ]);
  r.loaded = true;
  r.presets = ['Claude', 'Codex', 'Antigravity'];
  r.projects = [
    Project({'nome': 'raid-point', 'aberto': true, 'estado': 'trabalhando', 'pedido': 'faz um app do /dev/raid só para o celular, focado em voz', 'paineis': [
      {'id': '%1', 'nome': 'Claude', 'agente': true, 'parado_s': 1},
      {'id': '%2', 'nome': 'Codex', 'agente': true, 'parado_s': 80}
    ]}),
    Project({'nome': 'SCM', 'aberto': true, 'estado': 'esperando', 'pedido': 'corrige o relatório de estoque', 'paineis': [
      {'id': '%3', 'nome': 'Claude', 'agente': true, 'parado_s': 200}
    ]}),
    Project({'nome': 'wt-copilot', 'aberto': true, 'estado': 'ocioso', 'paineis': []}),
    Project({'nome': 'tamoju', 'aberto': false}),
    Project({'nome': 'Cataclysm-DDA-master', 'aberto': false}),
    Project({'nome': 'SATELA VPS', 'aberto': false, 'remoto': true}),
  ];
}

Future<void> _show(WidgetTester tester, String name, void Function() set) async {
  tester.view.physicalSize = const Size(360, 780);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  _demo();
  set();
  final key = GlobalKey();
  await tester.pumpWidget(RepaintBoundary(key: key, child: const RaidApp()));
  await tester.pump(const Duration(milliseconds: 400));
  expect(tester.takeException(), isNull, reason: '$name: algo não coube na tela');
  if (_shots.isEmpty) return;
  await tester.runAsync(() async {
    final img = await (key.currentContext!.findRenderObject() as RenderRepaintBoundary).toImage(pixelRatio: 2);
    final png = await img.toByteData(format: ui.ImageByteFormat.png);
    File('$_shots/$name.png').writeAsBytesSync(png!.buffer.asUint8List());
  });
}

void main() {
  setUpAll(_fonts);
  final r = Raid.I;

  testWidgets('projetos', (t) => _show(t, 'home', () {
        r.view = RaidView.home;
        r.note = null;
      }));

  testWidgets('sessão com agente', (t) => _show(t, 'sessao', () {
        r.view = RaidView.project;
        r.sel = 'raid-point';
        r.pane = '%1';
        r.out = _screen;
        r.spans = ansiSpans(_screen, fg: kText);
        r.draft.text = '';
        r.note = 'ouvindo: diga "computador" e o comando';
      }));

  testWidgets('sessão com mensagem ditada', (t) => _show(t, 'ditado', () {
        r.view = RaidView.project;
        r.sel = 'raid-point';
        r.pane = '%1';
        r.draft.text = 'roda os testes de novo e me diz se o push passou, depois atualiza o changelog';
        r.count = 3;
        r.note = 'envio em 3 s · diga "cancela" para não enviar';
      }));

  testWidgets('projeto fechado', (t) => _show(t, 'fechado', () {
        r.count = 0;
        r.view = RaidView.project;
        r.sel = 'tamoju';
        r.pane = null;
        r.draft.text = '';
        r.note = null;
      }));

  testWidgets('orquestrador', (t) => _show(t, 'orquestrador', () {
        r.view = RaidView.orchestrator;
        r.hist
          ..clear()
          ..add(Msg(true, 'o que cada projeto está fazendo agora?'))
          ..add(Msg(false, 'raid-point: Claude está montando o app do celular. SCM: Claude espera sua resposta sobre o push. wt-copilot: sem agente.'));
        r.note = null;
      }));

  testWidgets('sem token', (t) => _show(t, 'token', () {
        Hub.I.token = '';
        r.view = RaidView.home;
      }));
}
