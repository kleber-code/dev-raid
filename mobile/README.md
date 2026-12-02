# /dev/raid no celular

App Flutter (Android) para usar o /dev/raid longe do teclado: os projetos do PC, os agentes de cada um, a tela do agente ao vivo,
teclas para os menus dele e mensagens digitadas ou por voz (com ou sem as mãos, palavra de comando "computador").

- **Projetos**: abertos primeiro (verde = trabalhando, amarelo = esperando você, azul = ocioso); toque num fechado para abrir.
- **Sessão**: agentes do projeto, terminal (com quebra de linha na largura do celular), teclas ESC/setas/1-3/TAB/CTRL-C/ENTER e o campo
  da mensagem. Sem agente (ou projeto fechado), a tarefa enviada abre o projeto e um agente novo já com ela.
- **Orquestrador**: conversa com a IA central do /dev/raid.
- **Voz**: o ícone do ouvido liga as mãos livres ("computador, projeto SCM, roda os testes"; "computador, novo agente"; "computador, opção
  dois"; "cancela"). O microfone grava uma mensagem pelo toque. O alto-falante liga a resposta falada.

## Servidor

Por enquanto o app fala com o serviço `hub` (porta 8114, só rede local, token em `~/.config/wt-copilot/hub.token`), que hoje mora no
repositório `wt-copilot` (`tools/hub_server.py`, `tools/raid_hub.py`). O token é colado na primeira tela do app ou enviado por ADB para
`/sdcard/Android/data/br.com.satela.devraid/files/hub.token`. Trazer esse serviço para dentro do `raidpoint` é o próximo passo.

## Compilar

```sh
export JAVA_HOME=~/dev/jdk17 PATH=~/dev/flutter_new/bin:~/dev/android-sdk/platform-tools:$PATH
flutter test                                   # RAID_SHOTS=/pasta salva fotos das telas
flutter build apk --release --target-platform android-arm64 --android-skip-build-dependency-validation
adb install -r build/app/outputs/flutter-apk/app-release.apk
```
