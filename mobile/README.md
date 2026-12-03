# /dev/raid no celular

App Flutter (Android) para usar o /dev/raid longe do teclado: os projetos do PC, os agentes de cada um, a tela do agente ao vivo,
teclas para os menus dele e mensagens digitadas ou por voz (com ou sem as mãos, palavra de comando "computador").

- **Projetos**: abertos primeiro (verde = trabalhando, amarelo = esperando você, azul = ocioso); toque num fechado para abrir.
- **Sessão**: agentes do projeto, terminal (com quebra de linha na largura do celular), teclas ESC/setas/1-3/TAB/CTRL-C/ENTER e o campo
  da mensagem. Sem agente (ou projeto fechado), a tarefa enviada abre o projeto e um agente novo já com ela.
- **Orquestrador**: conversa com a IA central do /dev/raid.
- **Voz**: o ícone do ouvido liga as mãos livres ("computador, projeto SCM, roda os testes"; "computador, novo agente"; "computador, opção
  dois"; "cancela"). O microfone grava uma mensagem pelo toque. O alto-falante liga a resposta falada.

## Ligação

**Por SSH (servidor):** na primeira tela, informe servidor, porta e usuário e copie a chave pública do celular para o
`~/.ssh/authorized_keys` desse usuário. A chave é gerada no aparelho; a identidade do servidor é fixada no primeiro acesso. Os pedidos
viram `raidpoint rpc` e o botão de terminal anexa na sessão tmux do projeto. O servidor precisa do /dev/raid com `rpc`. Voz e
orquestrador ainda só existem pela rede local. Toque longo no indicador de ligação para trocar de servidor.

**Pela rede local (PC):** serviço `hub` (porta 8114, token em `~/.config/wt-copilot/hub.token`), que mora no repositório `wt-copilot`.

## Compilar

```sh
export JAVA_HOME=~/dev/jdk17 PATH=~/dev/flutter_new/bin:~/dev/android-sdk/platform-tools:$PATH
flutter test                                   # RAID_SHOTS=/pasta salva fotos das telas
flutter build apk --release --target-platform android-arm64 --android-skip-build-dependency-validation
adb install -r build/app/outputs/flutter-apk/app-release.apk
```
