import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:wakelock_plus/wakelock_plus.dart';
import 'hub_client.dart';
import 'raid.dart';
import 'ssh_link.dart';
import 'terminal_view.dart';

// Paleta do /dev/raid no celular: fundo quase preto, cartões escuros, brasa como cor de ação.
const kBg = Color(0xFF07090C), kCard = Color(0xFF0E1318), kCard2 = Color(0xFF141B22), kLine = Color(0xFF222C36);
const kDim = Color(0xFF8593A0), kOk = Color(0xFF2FE068), kBad = Color(0xFFFF4D42), kBlue = Color(0xFF58B0FF);
const kWarn = Color(0xFFFFB020), kEmber = Color(0xFFFF7A3D);

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setSystemUIOverlayStyle(const SystemUiOverlayStyle(statusBarColor: Colors.transparent, systemNavigationBarColor: kBg));
  WakelockPlus.enable();
  Raid.I.start();
  runApp(const RaidApp());
}

class RaidApp extends StatelessWidget {
  const RaidApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
        title: '/dev/raid',
        debugShowCheckedModeBanner: false,
        theme: ThemeData.dark(useMaterial3: true).copyWith(
          scaffoldBackgroundColor: kBg,
          colorScheme: const ColorScheme.dark(primary: kEmber, surface: kCard, onSurface: kText),
          bottomSheetTheme: const BottomSheetThemeData(backgroundColor: kCard, surfaceTintColor: Colors.transparent),
        ),
        home: const Shell(),
      );
}

/// Uma tela só, com três vistas (projetos, sessão do agente, orquestrador): a voz troca de vista sem depender de rotas.
class Shell extends StatefulWidget {
  const Shell({super.key});
  @override
  State<Shell> createState() => _ShellState();
}

class _ShellState extends State<Shell> with WidgetsBindingObserver {
  final r = Raid.I;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState s) => r.setActive(s == AppLifecycleState.resumed);

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: r,
        builder: (context, _) {
          final Widget body = !Hub.I.configured
              ? const SetupView()
              : switch (r.view) { RaidView.home => const HomeView(), RaidView.project => const SessionView(), RaidView.orchestrator => const ChatView() };
          return PopScope(
            canPop: r.view == RaidView.home,
            onPopInvokedWithResult: (did, _) {
              if (!did) r.goHome();
            },
            child: Scaffold(
              body: SafeArea(child: AnimatedSwitcher(duration: const Duration(milliseconds: 160), child: KeyedSubtree(key: ValueKey(!Hub.I.configured ? 'setup' : r.view), child: body))),
            ),
          );
        },
      );
}

// ---------------------------------------------------------------- peças comuns
Color stateColor(String s) => switch (s) { 'trabalhando' => kOk, 'esperando' => kWarn, 'ocioso' => kBlue, _ => kDim };

String stateText(Project p) {
  if (!p.open) return p.remote ? 'remoto' : 'fechado';
  final n = p.agents.length;
  final who = n == 0 ? 'sem agente' : (n == 1 ? '1 agente' : '$n agentes');
  return '$who · ${p.state == 'esperando' ? 'esperando você' : p.state}';
}

class Dot extends StatelessWidget {
  final Color color;
  final double size;
  const Dot(this.color, {super.key, this.size = 10});
  @override
  Widget build(BuildContext context) => Container(width: size, height: size, decoration: BoxDecoration(color: color, shape: BoxShape.circle));
}

/// Ligação com o PC: nome, carga e memória; toque procura de novo.
class PcChip extends StatelessWidget {
  const PcChip({super.key});
  @override
  Widget build(BuildContext context) {
    final st = Raid.I.hub;
    final on = st.peers.where((p) => p.ok).firstOrNull;
    final pc = on?.pc ?? const {};
    final good = st.ok && Raid.I.raidError == null;
    final text = !st.ok
        ? st.text
        : (Raid.I.raidError ?? '${on?.name ?? 'PC'}${pc['carga'] != null ? ' · CPU ${pc['carga']}%' : ''}${pc['memoria'] != null ? ' · RAM ${pc['memoria']}%' : ''}');
    return GestureDetector(
      onTap: () => Hub.I.refresh(scan: true),
      onLongPress: () => Navigator.push(context, MaterialPageRoute(builder: (c) => const Scaffold(body: SafeArea(child: SetupView())))),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(color: kCard, borderRadius: BorderRadius.circular(20), border: Border.all(color: good ? kLine : kBad)),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Dot(good ? kOk : kBad, size: 8),
          const SizedBox(width: 7),
          Flexible(child: Text(text, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kText, fontSize: 12.5, fontWeight: FontWeight.w600))),
        ]),
      ),
    );
  }
}

/// Mãos livres (ouvido) e voz de resposta (alto-falante), sempre no topo.
class VoiceToggles extends StatelessWidget {
  const VoiceToggles({super.key});
  @override
  Widget build(BuildContext context) {
    final r = Raid.I;
    if (Hub.I.overSsh) return const SizedBox.shrink();
    Widget b(IconData on, IconData off, bool v, String tip, VoidCallback tap) => IconButton(
          tooltip: tip,
          visualDensity: VisualDensity.compact,
          onPressed: tap,
          icon: Icon(v ? on : off, color: v ? kOk : kDim, size: 24),
        );
    return Row(mainAxisSize: MainAxisSize.min, children: [
      b(Icons.hearing, Icons.hearing_disabled, r.hands, 'Mãos livres', () => r.setHands(!r.hands)),
      b(Icons.volume_up, Icons.volume_off, r.speak, 'Voz de resposta', () => r.setSpeak(!r.speak)),
    ]);
  }
}

/// Barra de baixo: aviso do que está acontecendo, campo da mensagem (dá para digitar ou ditar), microfone e envio.
class Composer extends StatelessWidget {
  final String hint;
  const Composer({super.key, required this.hint});

  @override
  Widget build(BuildContext context) {
    final r = Raid.I;
    final micColor = r.recording || r.heard ? kBad : (r.hands ? kOk : kDim);
    return Column(mainAxisSize: MainAxisSize.min, children: [
      if (r.note != null || r.count > 0)
        Padding(
          padding: const EdgeInsets.only(bottom: 6),
          child: Row(children: [
            if (r.sttBusy || r.busy) const Padding(padding: EdgeInsets.only(right: 8), child: SizedBox(width: 12, height: 12, child: CircularProgressIndicator(strokeWidth: 2, color: kEmber))),
            Expanded(child: Text(r.note ?? '', maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: r.count > 0 ? kWarn : kDim, fontSize: 13))),
            if (r.count > 0)
              TextButton(
                onPressed: r.cancel,
                style: TextButton.styleFrom(foregroundColor: Colors.black, backgroundColor: kWarn, visualDensity: VisualDensity.compact),
                child: Text('CANCELAR ${r.count}', style: const TextStyle(fontWeight: FontWeight.w900, letterSpacing: 1)),
              ),
          ]),
        ),
      Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
        GestureDetector(
          onTap: r.tapMic,
          child: ValueListenableBuilder<double>(
            valueListenable: r.level,
            builder: (context, v, _) => Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: (r.recording || r.hands) ? micColor.withValues(alpha: 0.10 + 0.5 * v) : kCard,
                border: Border.all(color: micColor, width: 2),
              ),
              child: Icon(r.recording ? Icons.stop : Icons.mic, size: 26, color: r.recording ? Colors.white : kText),
            ),
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: ListenableBuilder(
            listenable: r.draft,
            builder: (context, _) {
              final has = r.draft.text.trim().isNotEmpty;
              return Container(
                constraints: const BoxConstraints(minHeight: 52),
                decoration: BoxDecoration(color: kCard, borderRadius: BorderRadius.circular(26), border: Border.all(color: has ? kEmber : kLine, width: has ? 1.5 : 1)),
                padding: const EdgeInsets.only(left: 16, right: 6),
                child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                  Expanded(
                    child: TextField(
                      controller: r.draft,
                      minLines: 1,
                      maxLines: 5,
                      onChanged: (_) => r.cancelPending(),
                      textCapitalization: TextCapitalization.sentences,
                      style: const TextStyle(color: kText, fontSize: 16, height: 1.3),
                      cursorColor: kEmber,
                      decoration: InputDecoration(
                        border: InputBorder.none,
                        isDense: true,
                        contentPadding: const EdgeInsets.symmetric(vertical: 15),
                        hintText: hint,
                        hintMaxLines: 1,
                        hintStyle: const TextStyle(color: kDim, fontSize: 15),
                      ),
                    ),
                  ),
                  if (has)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 5),
                      child: IconButton.filled(
                        onPressed: r.busy ? null : r.send,
                        style: IconButton.styleFrom(backgroundColor: kEmber, foregroundColor: Colors.black, disabledBackgroundColor: kLine),
                        icon: const Icon(Icons.arrow_upward, size: 22),
                      ),
                    ),
                ]),
              );
            },
          ),
        ),
      ]),
    ]);
  }
}

class TopBar extends StatelessWidget {
  final Widget title;
  final bool back;
  final List<Widget> actions;
  const TopBar({super.key, required this.title, this.back = true, this.actions = const []});
  @override
  Widget build(BuildContext context) => Padding(
        padding: EdgeInsets.fromLTRB(back ? 4 : 16, 6, 6, 6),
        child: Row(children: [
          if (back) IconButton(onPressed: Raid.I.goHome, icon: const Icon(Icons.arrow_back, color: kText)),
          Expanded(child: title),
          if (back && Hub.I.overSsh && Raid.I.view == RaidView.project && Raid.I.sel != null)
            IconButton(
              tooltip: 'Terminal (tmux)',
              onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => TerminalScreen(Raid.I.sel!))),
              icon: const Icon(Icons.terminal, color: kEmber),
            ),
          ...actions,
          const VoiceToggles(),
        ]),
      );
}

// ---------------------------------------------------------------- ligação: servidor por SSH (ou o PC na rede local)
class SetupView extends StatefulWidget {
  const SetupView({super.key});
  @override
  State<SetupView> createState() => _SetupState();
}

class _SetupState extends State<SetupView> {
  final host = TextEditingController(text: SshLink.I.host);
  final port = TextEditingController(text: '${SshLink.I.port}');
  final user = TextEditingController(text: SshLink.I.user.isEmpty ? 'dev' : SshLink.I.user);
  final token = TextEditingController();
  String key = '', note = '';
  bool busy = false;

  Widget _field(TextEditingController c, String label, {TextInputType? type}) => Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: TextField(
          controller: c,
          autocorrect: false,
          enableSuggestions: false,
          keyboardType: type,
          style: const TextStyle(color: kText, fontFamily: 'monospace'),
          decoration: InputDecoration(labelText: label, filled: true, fillColor: kCard, border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: kLine))),
        ),
      );

  Future<void> _showKey() async {
    final k = await SshLink.I.publicKey();
    await Clipboard.setData(ClipboardData(text: k));
    setState(() {
      key = k;
      note = 'Copiada. Cole no ~/.ssh/authorized_keys do usuário no servidor.';
    });
  }

  Future<void> _connect() async {
    final p = int.tryParse(port.text.trim());
    if (host.text.trim().isEmpty || user.text.trim().isEmpty || p == null || p < 1 || p > 65535) {
      return setState(() => note = 'Preencha servidor, porta e usuário.');
    }
    setState(() {
      busy = true;
      note = 'conectando…';
    });
    await SshLink.I.configure(host.text, p, user.text);
    await Hub.I.refresh();
    if (!mounted) return;
    setState(() {
      busy = false;
      note = Hub.I.problem ?? 'conectado';
    });
    if (Hub.I.problem == null) {
      Raid.I.loadProjects();
      if (Navigator.canPop(context)) Navigator.pop(context);
    }
  }

  @override
  Widget build(BuildContext context) => ListView(
        padding: const EdgeInsets.all(24),
        children: [
          const Text('/dev/raid', style: TextStyle(color: kText, fontSize: 34, fontWeight: FontWeight.w900, letterSpacing: 1)),
          const SizedBox(height: 10),
          const Text('Ligue ao seu servidor por SSH.', style: TextStyle(color: kDim, fontSize: 16)),
          const SizedBox(height: 16),
          _field(host, 'servidor (domínio ou IP)', type: TextInputType.url),
          _field(port, 'porta', type: TextInputType.number),
          _field(user, 'usuário'),
          OutlinedButton.icon(onPressed: _showKey, icon: const Icon(Icons.key), label: const Text('Copiar a chave pública deste celular')),
          if (key.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 8), child: SelectableText(key, style: const TextStyle(color: kEmber, fontFamily: 'monospace', fontSize: 12))),
          const SizedBox(height: 14),
          SizedBox(
            height: 52,
            child: FilledButton(
              onPressed: busy ? null : _connect,
              style: FilledButton.styleFrom(backgroundColor: kEmber, foregroundColor: Colors.black),
              child: const Text('CONECTAR', style: TextStyle(fontWeight: FontWeight.w900, letterSpacing: 2)),
            ),
          ),
          if (note.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 10), child: Text(note, style: const TextStyle(color: kWarn, fontSize: 13.5))),
          const SizedBox(height: 18),
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            title: const Text('Usar o PC na rede local (token do hub)', style: TextStyle(color: kDim, fontSize: 13.5)),
            children: [
              _field(token, 'token do hub'),
              TextButton(
                onPressed: () async {
                  if (token.text.trim().isEmpty) return;
                  await SshLink.I.forget();
                  await Hub.I.saveToken(token.text);
                  Raid.I.loadProjects();
                  if (context.mounted && Navigator.canPop(context)) Navigator.pop(context);
                },
                child: const Text('Conectar pela rede local'),
              ),
            ],
          ),
        ],
      );
}

// ---------------------------------------------------------------- projetos
class HomeView extends StatelessWidget {
  const HomeView({super.key});

  Widget _section(String s) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 16, 4, 8),
        child: Text(s, style: const TextStyle(color: kDim, fontSize: 12, fontWeight: FontWeight.w800, letterSpacing: 2)),
      );

  Widget _open(Project p) {
    final r = Raid.I;
    final c = stateColor(p.state);
    return Material(
      color: kCard,
      borderRadius: BorderRadius.circular(16),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: () => r.openProject(p.name),
        child: Container(
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), border: Border.all(color: p.state == 'esperando' ? kWarn : kLine)),
          padding: const EdgeInsets.fromLTRB(14, 12, 10, 12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Dot(c),
              const SizedBox(width: 10),
              Expanded(child: Text(p.name, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kText, fontSize: 18, fontWeight: FontWeight.w800))),
              Text(stateText(p), style: TextStyle(color: p.state == 'esperando' ? kWarn : kDim, fontSize: 12.5, fontWeight: FontWeight.w600)),
              const Icon(Icons.chevron_right, color: kDim, size: 20),
            ]),
            if (p.prompt.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 6, left: 20, right: 8),
                child: Text(p.prompt, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kDim, fontSize: 13.5, height: 1.3)),
              ),
            if (p.agents.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 10, left: 20),
                child: Wrap(spacing: 6, runSpacing: 6, children: [
                  for (final a in p.agents)
                    GestureDetector(
                      onTap: () => r.openProject(p.name, agent: a.id),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                        decoration: BoxDecoration(color: kCard2, borderRadius: BorderRadius.circular(12), border: Border.all(color: kLine)),
                        child: Row(mainAxisSize: MainAxisSize.min, children: [
                          Dot(a.working ? kOk : kBlue, size: 7),
                          const SizedBox(width: 6),
                          Text(a.name, style: const TextStyle(color: kText, fontSize: 13, fontWeight: FontWeight.w700)),
                        ]),
                      ),
                    ),
                ]),
              ),
          ]),
        ),
      ),
    );
  }

  Widget _closed(Project p) => Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: () => Raid.I.openProject(p.name),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 11),
            child: Row(children: [
              Icon(p.remote ? Icons.cloud_outlined : Icons.folder_outlined, color: kDim, size: 20),
              const SizedBox(width: 12),
              Expanded(child: Text(p.name, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kText, fontSize: 16, fontWeight: FontWeight.w600))),
              Text(p.remote ? 'remoto' : 'abrir', style: const TextStyle(color: kDim, fontSize: 12.5)),
              const Icon(Icons.chevron_right, color: kDim, size: 18),
            ]),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final r = Raid.I;
    final open = r.projects.where((p) => p.open).toList(), closed = r.projects.where((p) => !p.open).toList();
    final waiting = open.where((p) => p.state == 'esperando').length;
    return Column(children: [
      TopBar(
        back: false,
        title: Row(children: [
          const Text('/dev/raid', style: TextStyle(color: kText, fontSize: 24, fontWeight: FontWeight.w900, letterSpacing: 0.5)),
          const SizedBox(width: 10),
          const Flexible(child: PcChip()),
        ]),
      ),
      Expanded(
        child: RefreshIndicator(
          color: kEmber,
          backgroundColor: kCard,
          onRefresh: () async {
            await Hub.I.refresh(scan: !r.hub.ok);
            await r.loadProjects();
          },
          child: ListView(padding: const EdgeInsets.fromLTRB(14, 0, 14, 12), children: [
            if (!r.loaded)
              Padding(
                padding: const EdgeInsets.only(top: 80),
                child: Center(child: Text(Hub.I.problem ?? r.raidError ?? 'carregando os projetos…', textAlign: TextAlign.center, style: const TextStyle(color: kDim, fontSize: 16))),
              )
            else ...[
              if (waiting > 0)
                Container(
                  margin: const EdgeInsets.only(top: 4),
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                  decoration: BoxDecoration(color: kWarn.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(10)),
                  child: Text(waiting == 1 ? '1 projeto esperando você' : '$waiting projetos esperando você', style: const TextStyle(color: kWarn, fontWeight: FontWeight.w700)),
                ),
              _section('ABERTOS'),
              if (open.isEmpty) const Padding(padding: EdgeInsets.all(8), child: Text('Nenhum projeto aberto no PC. Toque num projeto abaixo para abrir.', style: TextStyle(color: kDim))),
              for (final p in open) Padding(padding: const EdgeInsets.only(bottom: 10), child: _open(p)),
              Material(
                color: kCard,
                borderRadius: BorderRadius.circular(16),
                child: InkWell(
                  borderRadius: BorderRadius.circular(16),
                  onTap: r.openOrchestrator,
                  child: Container(
                    decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), border: Border.all(color: kLine)),
                    padding: const EdgeInsets.fromLTRB(14, 12, 10, 12),
                    child: const Row(children: [
                      Icon(Icons.hub_outlined, color: kEmber, size: 20),
                      SizedBox(width: 10),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text('Orquestrador', style: TextStyle(color: kText, fontSize: 17, fontWeight: FontWeight.w800)),
                          Text('a IA central: fala com todos os projetos', style: TextStyle(color: kDim, fontSize: 13)),
                        ]),
                      ),
                      Icon(Icons.chevron_right, color: kDim, size: 20),
                    ]),
                  ),
                ),
              ),
              if (closed.isNotEmpty) _section('FECHADOS'),
              for (final p in closed) _closed(p),
            ],
          ]),
        ),
      ),
      Padding(
        padding: const EdgeInsets.fromLTRB(14, 0, 14, 10),
        child: Row(children: [
          Icon(r.hands ? Icons.hearing : Icons.touch_app_outlined, color: r.heard ? kBad : (r.hands ? kOk : kDim), size: 18),
          const SizedBox(width: 8),
          Expanded(
            child: Text(r.note ?? (r.hands ? 'Diga "${r.wake}, projeto …" ou toque num projeto' : 'Toque num projeto. Mãos livres desligado.'),
                maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kDim, fontSize: 13)),
          ),
        ]),
      ),
    ]);
  }
}

// ---------------------------------------------------------------- sessão: os agentes de um projeto
class SessionView extends StatelessWidget {
  const SessionView({super.key});

  void _newAgent(BuildContext context) {
    final r = Raid.I;
    showModalBottomSheet(
      context: context,
      showDragHandle: true,
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Novo agente em ${r.sel}', style: const TextStyle(color: kText, fontSize: 18, fontWeight: FontWeight.w800)),
            const SizedBox(height: 4),
            Text(r.draft.text.trim().isEmpty ? 'Abre sem tarefa. Para já começar com uma, escreva ou dite antes.' : 'Começa com a tarefa: "${r.draft.text.trim()}"',
                maxLines: 3, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kDim, fontSize: 13.5)),
            const SizedBox(height: 12),
            if (r.presets.isEmpty) const Text('Nenhum agente instalado no PC.', style: TextStyle(color: kWarn)),
            for (final a in r.presets)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.smart_toy_outlined, color: kEmber),
                title: Text(a, style: const TextStyle(color: kText, fontWeight: FontWeight.w700)),
                onTap: () {
                  Navigator.pop(ctx);
                  r.spawn(agent: a, text: r.draft.text.trim());
                },
              ),
          ]),
        ),
      ),
    );
  }

  Widget _chip(String label, {Color? dot, bool selected = false, VoidCallback? onTap, IconData? icon}) => Padding(
        padding: const EdgeInsets.only(right: 8),
        child: GestureDetector(
          onTap: onTap,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 8),
            decoration: BoxDecoration(
              color: selected ? kEmber.withValues(alpha: 0.14) : kCard,
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: selected ? kEmber : kLine, width: selected ? 1.5 : 1),
            ),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              if (dot != null) ...[Dot(dot, size: 8), const SizedBox(width: 7)],
              if (icon != null) ...[Icon(icon, size: 16, color: kDim), const SizedBox(width: 4)],
              Text(label, style: TextStyle(color: icon != null ? kDim : kText, fontSize: 14, fontWeight: FontWeight.w700)),
            ]),
          ),
        ),
      );

  Widget _hint(String s, {Widget? action}) => Center(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text(s, textAlign: TextAlign.center, style: const TextStyle(color: kDim, fontSize: 15.5, height: 1.45)),
            if (action != null) ...[const SizedBox(height: 16), action],
          ]),
        ),
      );

  Widget _keys() {
    final r = Raid.I;
    final on = r.target != null;
    Widget k(Object label, String key, {double w = 46, Color? color}) => Padding(
          padding: const EdgeInsets.only(right: 6),
          child: SizedBox(
            width: w,
            height: 42,
            child: OutlinedButton(
              onPressed: on
                  ? () {
                      HapticFeedback.selectionClick();
                      r.key(key);
                    }
                  : null,
              style: OutlinedButton.styleFrom(
                  foregroundColor: color ?? kText, side: const BorderSide(color: kLine), padding: EdgeInsets.zero, backgroundColor: kCard, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10))),
              child: label is IconData ? Icon(label, size: 20) : Text('$label', style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w800)),
            ),
          ),
        );
    return SizedBox(
      height: 42,
      child: Row(children: [
        Expanded(
          child: ListView(scrollDirection: Axis.horizontal, children: [
            k('ESC', 'esc', w: 52),
            k(Icons.arrow_upward, 'cima'),
            k(Icons.arrow_downward, 'baixo'),
            k(Icons.arrow_back, 'esquerda'),
            k(Icons.arrow_forward, 'direita'),
            k('1', '1', w: 40),
            k('2', '2', w: 40),
            k('3', '3', w: 40),
            k('TAB', 'tab', w: 52),
            k('⇧TAB', 'shift-tab', w: 58),
            k(Icons.backspace_outlined, 'apagar'),
            k('CTRL-C', 'ctrl-c', w: 70, color: kBad),
          ]),
        ),
        const SizedBox(width: 2),
        SizedBox(
          width: 84,
          height: 42,
          child: FilledButton(
            onPressed: on
                ? () {
                    HapticFeedback.selectionClick();
                    r.key('enter');
                  }
                : null,
            style: FilledButton.styleFrom(backgroundColor: kCard2, foregroundColor: kText, disabledBackgroundColor: kCard, padding: EdgeInsets.zero, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10), side: const BorderSide(color: kLine))),
            child: const Text('ENTER', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w900, letterSpacing: 1.5)),
          ),
        ),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final r = Raid.I;
    final p = r.project;
    final first = r.presets.isEmpty ? 'agente' : r.presets.first;
    final Widget body;
    if (p == null) {
      body = _hint(r.raidError ?? 'carregando ${r.sel ?? ''}…');
    } else if (!p.open && p.remote) {
      body = _hint('Consultando ${p.name} por ssh…');
    } else if (r.target == null) {
      body = _hint(
        p.open ? 'Nenhum agente aberto em ${p.name}.\nEscreva ou dite a tarefa: um agente novo começa com ela.' : '${p.name} está fechado no PC.\nEscreva ou dite a tarefa: o projeto abre e um agente começa com ela.',
        action: FilledButton.icon(
          onPressed: r.busy ? null : () => r.spawn(text: r.draft.text.trim()),
          style: FilledButton.styleFrom(backgroundColor: kEmber, foregroundColor: Colors.black),
          icon: const Icon(Icons.play_arrow),
          label: Text(p.open ? 'Abrir $first' : 'Abrir projeto com $first', style: const TextStyle(fontWeight: FontWeight.w800)),
        ),
      );
    } else if (r.out.isEmpty) {
      body = _hint('lendo a tela do agente…');
    } else {
      final text = Text.rich(TextSpan(children: r.spans), softWrap: r.wrap, style: TextStyle(color: kText, fontFamily: 'monospace', fontSize: 12.5 * r.zoom, height: 1.3));
      // reverse: a tela fica presa no fim, como um terminal
      body = SingleChildScrollView(
        reverse: true,
        padding: const EdgeInsets.all(10),
        child: r.wrap ? SizedBox(width: double.infinity, child: text) : SingleChildScrollView(scrollDirection: Axis.horizontal, child: text),
      );
    }
    final t = r.target;
    return Column(children: [
      TopBar(
        title: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          Text(r.sel ?? '', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kText, fontSize: 19, fontWeight: FontWeight.w800)),
          if (p != null)
            Row(children: [
              Dot(stateColor(p.state), size: 7),
              const SizedBox(width: 6),
              Flexible(child: Text(stateText(p), maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kDim, fontSize: 12.5))),
            ]),
        ]),
        actions: [
          PopupMenuButton<String>(
            icon: const Icon(Icons.text_fields, color: kDim),
            color: kCard2,
            onSelected: (v) => switch (v) { 'wrap' => r.setWrap(!r.wrap), 'menor' => r.setZoom(r.zoom - 0.15), _ => r.setZoom(r.zoom + 0.15) },
            itemBuilder: (_) => [
              PopupMenuItem(value: 'wrap', child: Text(r.wrap ? 'Não quebrar linhas (arrastar de lado)' : 'Quebrar linhas na largura da tela')),
              const PopupMenuItem(value: 'maior', child: Text('Letra maior')),
              const PopupMenuItem(value: 'menor', child: Text('Letra menor')),
            ],
          ),
        ],
      ),
      if (p != null)
        SizedBox(
          height: 38,
          child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 14), children: [
            for (var i = 0; i < p.agents.length; i++)
              _chip('${i + 1} · ${p.agents[i].name}', dot: p.agents[i].working ? kOk : kBlue, selected: p.agents[i].id == r.pane, onTap: () => r.openProject(p.name, agent: p.agents[i].id)),
            _chip('novo', icon: Icons.add, onTap: r.busy ? null : () => _newAgent(context)),
          ]),
        ),
      const SizedBox(height: 8),
      Expanded(
        child: Container(
          width: double.infinity,
          margin: const EdgeInsets.symmetric(horizontal: 10),
          decoration: BoxDecoration(color: const Color(0xFF05070A), borderRadius: BorderRadius.circular(12), border: Border.all(color: kLine)),
          clipBehavior: Clip.antiAlias,
          child: body,
        ),
      ),
      Padding(padding: const EdgeInsets.fromLTRB(10, 8, 10, 0), child: _keys()),
      Padding(
        padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
        child: Composer(hint: t != null ? 'Mensagem para ${t.name}' : 'Tarefa para um agente novo'),
      ),
    ]);
  }
}

// ---------------------------------------------------------------- orquestrador
class ChatView extends StatelessWidget {
  const ChatView({super.key});
  @override
  Widget build(BuildContext context) {
    final r = Raid.I;
    final items = r.hist.reversed.toList();
    return Column(children: [
      const TopBar(title: Text('Orquestrador', style: TextStyle(color: kText, fontSize: 19, fontWeight: FontWeight.w800))),
      Expanded(
        child: items.isEmpty
            ? const Center(
                child: Padding(
                  padding: EdgeInsets.all(28),
                  child: Text('A IA central do /dev/raid.\nPeça um resumo, mande abrir agentes ou pergunte o que cada projeto está fazendo.', textAlign: TextAlign.center, style: TextStyle(color: kDim, fontSize: 15.5, height: 1.45)),
                ),
              )
            : ListView.builder(
                reverse: true,
                padding: const EdgeInsets.fromLTRB(12, 4, 12, 4),
                itemCount: items.length,
                itemBuilder: (_, i) {
                  final m = items[i];
                  return Align(
                    alignment: m.me ? Alignment.centerRight : Alignment.centerLeft,
                    child: Container(
                      constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.86),
                      margin: const EdgeInsets.only(bottom: 8),
                      padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
                      decoration: BoxDecoration(color: m.me ? kEmber.withValues(alpha: 0.16) : kCard, borderRadius: BorderRadius.circular(14), border: Border.all(color: m.me ? kEmber.withValues(alpha: 0.5) : kLine)),
                      child: SelectableText(m.text, style: const TextStyle(color: kText, fontSize: 15.5, height: 1.4)),
                    ),
                  );
                },
              ),
      ),
      const Padding(padding: EdgeInsets.fromLTRB(10, 8, 10, 10), child: Composer(hint: 'Mensagem para o orquestrador')),
    ]);
  }
}
