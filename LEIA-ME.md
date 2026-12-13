# Zaldemy: banners e vídeos diários

Todo dia, sem ninguém mexer, o sistema:

1. pede ao Claude um quiz de inglês com pegadinha (falso cognato), um em **português** e outro em **espanhol**;
2. desenha 3 banners PNG 1080×1920 por idioma (pergunta, resposta, Zaldemy);
3. grava uma narração por banner com o **Google Cloud Text-to-Speech**;
4. monta um **vídeo MP4** por idioma (banners fixos, transição em fade, uma fala por banner);
5. salva tudo em `output/AAAA-MM-DD/` com as descrições prontas para TikTok, Instagram e Facebook;
6. nunca repete palavra: guarda o que já saiu em `data/historico.json`.

O texto é gerado pelo **Claude Code** (`claude -p`), usando a assinatura do Claude já logada no PC. **Não precisa de chave de API da Anthropic.**

---

## 0. Painel com botões (sem terminal)

Dê dois cliques em **"Painel Zaldemy"** na Área de Trabalho (ou em `Abrir Painel.bat`, na pasta do sistema).

| Botão | O que faz |
|---|---|
| **▶ Gerar o conteúdo do dia** | Quiz novo pelo Claude + voz real, para a data escolhida. É o mesmo que roda sozinho todo dia. Se já existir conteúdo dessa data, pergunta antes de substituir. |
| **Teste rápido (sem som)** | Usa o exemplo pronto "fabric" **sem narração** (o vídeo sai mudo), só para conferir banners e vídeo. Não gasta nada. |
| **🔊 Teste com voz real** | Usa o exemplo pronto com a narração do Google. Use este para ouvir a voz. |
| **Agendar todo dia** / **Desligar agendamento** | Liga ou desliga a execução automática no horário escolhido. |

- **Espanhol é opcional:** a caixa **"Gerar também em espanhol"** fica salva (campo `"idiomas"` do `config.json`) e vale para os botões e para a geração automática diária. Desmarcada, só o português é gerado.
- **Voz:** mostra a voz em uso (ElevenLabs, com o Google de reserva). O botão **"🔊 Ouvir a voz"** toca uma frase curta com ela.
- **Editar o prompt:** o botão **"✏ Editar o prompt"** abre o texto que o Claude recebe, em três abas (Instruções gerais, Português, Espanhol). Mude, clique em **Salvar**, e o próximo quiz já usa o texto novo. **"Restaurar padrão desta aba"** volta ao texto original, e **"Ver prompt completo"** mostra tudo o que vai para o Claude, incluindo as regras técnicas que o sistema acrescenta sozinho (veja a seção 3).
- **Música de fundo:** escolha uma das músicas de assobio (ou **Nenhuma**, ou **Alternar a cada dia**) e o volume (**Muito baixo**, **Baixo** ou **Médio**). O botão **"🔊 Ouvir com a voz"** toca uma frase com a música por baixo, como fica no vídeo. **"📁 Pasta das músicas"** abre a pasta onde dá para colocar suas próprias músicas.
- **Pedido extra:** o campo **"Pedido extra"** vale só para o próximo clique em "Gerar o conteúdo do dia", por exemplo *tema de Natal* ou *cena num aeroporto*. Ele não fica salvo.
- Os testes salvam em `output\_testes\` e **não mexem no histórico**, nem ocupam a pasta do dia.
- Em **Resultado** aparecem as miniaturas dos banners: clique numa para abrir em tamanho real. Os botões ao lado abrem o vídeo, as descrições e a pasta.
- No canto de cima, ✔/✖ mostram se a chave do Google e o Claude Code estão prontos. Clique no ✖ para ver o que fazer.
- O quadro **Registro** mostra o andamento. Tudo também é gravado em `logs\`.

---

## 1. Instalação do zero (Windows)

### 1.1 Python

1. Baixe o Python 3.11 ou mais novo em <https://www.python.org/downloads/windows/>.
2. Na primeira tela do instalador, marque **"Add python.exe to PATH"** e clique em *Install Now*.

### 1.2 Dependências do sistema

Dê dois cliques em **`instalar.bat`**. Ele:

- cria o ambiente virtual `.venv`;
- instala as bibliotecas do `requirements.txt` (o ffmpeg vem junto, pelo `imageio-ffmpeg`);
- baixa o Chromium usado para desenhar os banners (`playwright install chromium`);
- cria o arquivo `.env` a partir do `.env.example`.

### 1.3 Claude Code (gera o texto)

1. Instale o Claude Code. No PowerShell:
   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```
   (Se você já usa a extensão do Claude Code no VS Code, o sistema também encontra o executável dela sozinho.)
2. Abra um terminal **uma vez** e rode:
   ```
   claude
   ```
   Faça login com a conta do seu plano do Claude (Pro/Max). Depois pode fechar.
3. **Não defina `ANTHROPIC_API_KEY`** nas variáveis de ambiente do Windows. Se essa variável existir, o Claude Code passa a cobrar pela API em vez de usar a assinatura. (O sistema já remove essa variável antes de chamar o `claude`, mas é melhor não tê-la.)
4. A tarefa agendada roda com o **mesmo usuário do Windows** em que você fez o login, e por isso aproveita esse login.

Se o `claude` não estiver no PATH, coloque o caminho completo em `config.json`, no campo `"claude_code_path"` (por exemplo `C:\\Users\\voce\\.local\\bin\\claude.exe`).

### 1.4 Chave do Google Text-to-Speech (narração)

1. Entre em <https://console.cloud.google.com/> e crie um projeto (ou use um existente).
2. Ative o faturamento do projeto (o Text-to-Speech tem cota gratuita mensal, mas exige uma conta de faturamento). Veja os preços em <https://cloud.google.com/text-to-speech/pricing>.
3. Ative a API: menu **APIs e serviços → Biblioteca**, procure **Cloud Text-to-Speech API** e clique em **Ativar**.
4. Crie a chave: **APIs e serviços → Credenciais → Criar credenciais → Chave de API**.
5. Restrinja a chave: na chave criada, clique em **Editar**, em *Restrições de API* escolha **Restringir chave**, marque só **Cloud Text-to-Speech API** e salve.
6. Abra o arquivo `.env` (na pasta do sistema) e cole:
   ```
   GOOGLE_TTS_API_KEY=sua_chave_aqui
   ```

Alternativa: em vez da API key, use uma *service account* com o papel de usuário da API e aponte para o JSON dela:
```
GOOGLE_APPLICATION_CREDENTIALS=C:\caminho\service-account.json
```

### 1.5 Teste

No terminal, dentro da pasta do sistema:

```
.venv\Scripts\activate
python main.py --conteudo "exemplos/fabric_{idioma}.json" --idiomas pt,es --voz-teste --forcar
```

Isso gera os banners e os vídeos do exemplo "fabric" sem gastar nada (voz muda). Depois, para o teste completo, com texto do Claude e voz real:

```
python main.py --forcar
```

### 1.6 Agendamento

Dê dois cliques em **`agendar_tarefa.bat`**. Ele registra no Agendador de Tarefas a tarefa **"Zaldemy Banners"**, todo dia no horário do campo `"horario"` do `config.json` (padrão `06:00`), executando o `rodar.bat`.

- Se o PC estiver desligado no horário, a tarefa roda assim que ele ligar (opção *StartWhenAvailable*).
- Para mudar o horário, altere `"horario"` no `config.json` e rode o `agendar_tarefa.bat` de novo (ele substitui a tarefa).
- A tarefa roda quando o seu usuário está logado no Windows.
- O log de cada dia fica em `logs/AAAA-MM-DD.log`.

---

## 2. Uso pela linha de comando

```
python main.py [--data AAAA-MM-DD] [--idiomas pt,es] [--conteudo arquivo.json] [--voz-teste] [--sem-video] [--forcar] [--teste] [--pedido "texto"]
```

| Opção | O que faz |
|---|---|
| `--data` | Gera o conteúdo de outra data (padrão: hoje). A data muda as cores e a letra da resposta certa. |
| `--idiomas` | Só alguns idiomas, por exemplo `--idiomas es`. |
| `--conteudo` | Usa um JSON pronto em vez de chamar o Claude. Aceita `{idioma}` no caminho: `exemplos/fabric_{idioma}.json`. |
| `--voz-teste` | Gera WAVs mudos com duração proporcional ao texto (~14 letras por segundo) em vez de chamar o Google. |
| `--sem-video` | Só banners, falas e descrições. Não grava no histórico. |
| `--forcar` | Refaz mesmo que a pasta do dia já exista. |
| `--sem-musica` | Monta o vídeo sem música de fundo. |
| `--teste` | Salva em `output/_testes/` e não grava no histórico. |
| `--pedido` | Pedido extra só para este quiz, por exemplo `--pedido "tema de Natal"`. |

Regras de execução:

- Se `output/AAAA-MM-DD/<idioma>` já existir, aquele idioma é pulado (a não ser com `--forcar`).
- Se um idioma falhar, o outro continua. A pasta incompleta é renomeada para `<idioma>_falhou` (assim a próxima execução tenta de novo) e o programa sai com código diferente de 0.
- Com `rodar.bat`, os argumentos são repassados para o `main.py` e a saída vai para o log.

### Saída de cada dia

```
output/2026-12-08/
  pt/  banner1.png banner2.png banner3.png  fala1.wav fala2.wav fala3.wav  video.mp4  conteudo.json  descricoes.txt
  es/  (mesma coisa)
```

Os `bannerN.html` também ficam na pasta: dá para abrir no navegador e ver como o banner foi montado.

`descricoes.txt` traz a narração de cada banner e as descrições de TikTok, Instagram e Facebook.

---

## 3. Configuração (`config.json`)

### Provedor de texto

```json
"provedor_texto": "claude_code",
"fallback_texto": "",
"claude_code_path": "",
"claude_code_modelo": "",
"anthropic_modelo": "claude-opus-5-5"
```

- `claude_code` (padrão): usa `claude -p` com a sua assinatura. `claude_code_modelo` vazio usa o modelo padrão do Claude Code; você pode pôr `"sonnet"`, `"opus"` etc.
- `anthropic_api`: usa a API da Anthropic, **cobrada à parte por créditos de API**. Precisa de `ANTHROPIC_API_KEY` no `.env`.
- `"fallback_texto": "anthropic_api"`: se o plano do Claude bater o limite de uso, o sistema registra isso no log e usa a API (se a chave existir). Deixe vazio para não usar.

Os dois provedores recebem exatamente o mesmo prompt e passam pela mesma validação. Se o JSON vier inválido, repetido ou fora dos limites, o sistema pede de novo (até 4 vezes), mandando o erro de volta ao Claude.

### Prompt (o texto que o Claude recebe)

O texto fica na pasta `prompts\`, com uma cópia original em `prompts\padrao\`:

| Arquivo | Conteúdo |
|---|---|
| `instrucoes.txt` | Formato do quiz, regras de conteúdo, recursos reais do app, estilo da narração e da descrição. |
| `idioma_pt.txt` | Regras só do português (o público é brasileiro). |
| `idioma_es.txt` | Regras só do espanhol. |

Dá para editar pelo painel ("✏ Editar o prompt") ou abrindo esses arquivos no Bloco de Notas. Se um arquivo for apagado, o sistema usa o de `prompts\padrao\`.

As **regras técnicas** não ficam nesses arquivos, para que uma edição não quebre a geração. O sistema as acrescenta sozinho: letra da resposta certa, tipo de visual, tamanhos máximos, palavras e cenários já usados, final fixo da narração e formato JSON. Mesmo com o prompt editado, cada quiz continua passando pela validação.

### Horário

`"horario": "06:00"`. Depois de mudar, rode `agendar_tarefa.bat` de novo.

### Vozes

A narração usa a **ElevenLabs**. Se ela falhar, usa a voz masculina do **Google** (Chirp 3 HD Puck) como reserva.

```json
"tts": {
  "provedor": "elevenlabs",
  "fallback": "google",
  "elevenlabs": { "voz": "cgSgspJ2msm6clMCkdW9", "modelo": "eleven_multilingual_v2", "stability": 0.4, "similarity_boost": 0.8, "style": 0.3, "use_speaker_boost": true, "speed": 1.0 },
  "speaking_rate": 1.15,
  "genero": "masculino",
  ...
}
```

- **Chaves da ElevenLabs:** ficam no `.env`, em `ELEVENLABS_API_KEYS`, separadas por vírgula. O sistema usa a primeira; se ela acabar o limite ou for recusada, passa para a próxima.
- **Reserva:** se todas as chaves falharem, as três falas do vídeo são refeitas com o Google, para não misturar duas vozes no mesmo vídeo. O registro mostra qual voz foi usada em cada fala.
- **Permissão das chaves:** cada chave da ElevenLabs precisa da permissão **Text to Speech**. Ela é ativada no site, onde as chaves de API são criadas e editadas.
- **Trocar a voz da ElevenLabs:** mude `"voz"` para o código (voice ID) de outra voz da sua conta.
- **Ajustes da ElevenLabs:**
  - `"speed"` vai de 0.7 a 1.2.
  - `"style"` mais alto deixa a voz mais expressiva.
  - `"stability"` mais baixo deixa a voz mais variada.
  - O `"modelo"` `eleven_multilingual_v2` fala português e espanhol.
- **Google (reserva):** `"speaking_rate"` e as vozes em `"pt"` e `"es"` (`"masculino"`) valem só para o Google. A lista completa está em <https://cloud.google.com/text-to-speech/docs/list-voices-and-types>.
- `"pronuncia"`: troca palavras só na fala, sem mudar banners e descrições. Já vem com `{ "Zaldemy": "Záldemy" }`, para a voz falar com o acento certo. Dá para acrescentar outras, por exemplo `"Google Play": "Gúgol Plei"`.
- `"speaking_rate"` também pode ser definido dentro de cada idioma. Se alguma voz recusar o `speakingRate`, use `1.0`.

A pausa entre as falas não usa SSML: ela é adicionada na montagem do vídeo, e por isso funciona com qualquer voz.

### Vídeo

```json
"video": { "atraso_inicial": 0.25, "pausas": [2.0, 0.8, 1.2], "transicao": 0.35, "fps": 30, "aviso_duracao_max": 20 }
```

Cada banner dura `atraso_inicial + fala + pausa`. A pausa do banner 1 (2 s) é o "pensa aí" antes da resposta. Cada pausa precisa ser maior que a transição. Vídeos acima de `aviso_duracao_max` segundos geram um aviso no log.

`"narracao_max_caracteres": [100, 80, 100]` limita o tamanho de cada narração. A narração do banner 3 é montada pelo próprio sistema: lê o título do banner 3 (as duas linhas, como aparecem na tela) e termina com a frase fixa `fim_narracao_3`.

### Música de fundo

```json
"musica": { "arquivo": "assobio_ensolarado.wav", "volume": "baixo", "abaixar_na_fala": 0.4 }
```

- `"arquivo"`: nome de um arquivo da pasta `assets/musica/`, `"alternar"` (uma por dia, em rodízio) ou `""` (sem música).
- `"volume"`: `"muito_baixo"`, `"baixo"` ou `"medio"`. A música fica bem abaixo da voz para não atrapalhar a pronúncia.
- `"abaixar_na_fala"`: enquanto a voz fala, a música cai para essa fração do volume (0.4 = 40%). Ela volta suavemente nos intervalos. Também há fade no começo e no fim.
- A música se repete sozinha se for mais curta que o vídeo.
- As três músicas de assobio que vêm com o sistema foram sintetizadas por `ferramentas/gerar_musicas.py`, nota por nota, então são originais. Para usar outras, coloque arquivos mp3, wav, m4a, ogg ou flac em `assets/musica/`, sempre livres de direitos autorais (por exemplo, da Biblioteca de Áudio do YouTube ou do Pixabay Music).

### Cores

- `cores.destaque` (amarelo), `cores.rosa`, `cores.verde_agua`: cores de destaque.
- `cores.paleta`: as 6 cores de fundo dos banners 1 e 2. Cada uma tem `base` (fundo), `claro` (círculo claro), `escuro` (círculo escuro), `suave` (texto de contexto e correção) e `etiqueta` (texto da etiqueta amarela do banner 2).

O par de cores do dia é escolhido pelo dia do ano, e os banners 1 e 2 nunca saem com a mesma cor. Para mudar uma cor, troque os códigos; para tirar uma cor da rotação, apague a entrada da paleta.

### Textos fixos

Em `textos.pt` e `textos.es` ficam as etiquetas dos banners ("QUIZ DE INGLÊS", "Comente A ou B 👇" etc.), a linha de idiomas do banner 3 (no espanhol, `linha_idiomas`), o final obrigatório da narração do banner 3 e todos os textos das descrições (hashtags, links, frases de cada recurso).

---

## 4. Imagens (`assets/`)

| Arquivo | Uso |
|---|---|
| `logo.png` | Logo branco do Zaldemy (banner 3). |
| `badge_pt.png` | Selo "DISPONÍVEL NO Google Play". |
| `badge_es.png` | Selo "DISPONIBLE EN Google Play". **Ainda não existe**: enquanto faltar, o banner usa um selo desenhado em CSS e o log registra um aviso. Coloque o PNG oficial aqui (cerca de 314×93). |
| `phone_treino.png` | Celular já recortado, usado quando não há print da tela pedida. |
| `telas/` | Prints crus do app (`treino.png`, `flashcards.png`, `pronuncia.png`, `frases.png`, `conversa.png`). O banner desenha a moldura do celular em volta. Os nomes possíveis estão em `telas_disponiveis` no `config.json`. |
| `fonts/` | Plus Jakarta Sans 600, 700 e 800 (pacote npm `@fontsource/plus-jakarta-sans`). |
| `emoji/` | Emojis Noto em SVG (pacote npm `@iconify-json/noto`). O Chromium usado no modo automático não desenha fontes de emoji coloridas, e por isso os emojis dos banners viram imagens. Se você puser nos textos um emoji que não esteja nessa pasta, o log avisa. |

---

## 5. Histórico (sem repetição)

`data/historico.json` guarda, por idioma, cada quiz publicado: data, palavra, as duas "outras", cenário e o visual do banner 3. O sistema:

- manda ao Claude a lista inteira de palavras já usadas como proibida;
- confere a resposta no código e rejeita palavra repetida (inclusive entre as "outras"), repetição dentro do próprio quiz e cenário igual a um dos últimos 10;
- alterna o visual do banner 3 (flashcard/chat) a cada dia;
- só grava no histórico depois que o vídeo daquele idioma foi gerado.

A comparação ignora maiúsculas, acentos e pontuação ("I'm full" = "im full").

### Acrescentar palavras antigas à mão

Abra `data/historico.json` e adicione um item na lista do idioma, por exemplo:

```json
{"data": null, "palavra": "pretend", "outras": ["parents", "push"], "cenario": "", "visual": ""}
```

- `data` pode ficar `null` para conteúdos antigos.
- `outras` pode ficar `[]`.
- Cuide das vírgulas entre os itens: o arquivo precisa continuar sendo um JSON válido.

---

## 5b. Publicação no TikTok

O robô fica em `tiktok/`. Ele abre um Chrome só dele, com a conta já logada, e publica pelo TikTok Studio o vídeo em português do dia (`output/AAAA-MM-DD/pt/video.mp4`), usando a seção TIKTOK do `descricoes.txt`.

**No painel, seção "Publicar no TikTok":**

1. **Entrar no TikTok (uma vez):** abre o Chrome do robô. Entre na conta @zaldemy e feche esse Chrome. Repita só se o TikTok pedir login de novo.
2. **Testar sem publicar:** faz o fluxo inteiro, menos clicar em Publicar, e descarta o rascunho.
3. **Publicar como privado:** publica como "Somente você", para conferir no app.
4. **Publicar no TikTok:** publica para todos.
5. **Publicar sozinho todo dia às:** escolha o horário e clique em **Agendar publicação**. Isso cria a tarefa "Zaldemy TikTok" no Agendador do Windows.

**O que o robô faz:**

- confere se a conta logada é a de `expected_username` (`tiktok/config.toml`); se for outra, para sem enviar nada;
- envia o vídeo e preenche a descrição;
- liga o rótulo **"Conteúdo gerado por IA"** (sem ele, não publica);
- deixa "Publicar agora" e a visibilidade certa, recusa as "verificações automáticas" e mantém desligada a divulgação de conteúdo comercial;
- depois de publicar, confere se o post apareceu em Publicações.

**Regras de segurança:**

- Cada vídeo publicado fica registrado em `tiktok/posted.json` (pelo SHA-256 do arquivo), e o mesmo vídeo nunca é publicado duas vezes.
- Captcha, login expirado ou janela desconhecida fazem o robô parar **sem publicar**.
- Cada execução guarda o log, as capturas de cada passo e o HTML em caso de erro em `logs/tiktok/<data_hora>/`. O botão **Ver capturas** abre a última.

**Publicação automática:**

- No horário agendado, se o vídeo do dia ainda não existir, o robô espera a geração em andamento (até 40 min) ou gera o conteúdo na hora.
- O computador precisa estar ligado e com o seu usuário do Windows aberto, porque o robô abre uma janela do Chrome. Se o PC estiver desligado no horário, a publicação roda quando ele ligar.
- O log da publicação automática fica em `logs/AAAA-MM-DD_tiktok.log`.

**Códigos de saída do robô:**

| Código | Significado |
|---|---|
| 0 | Publicado e confirmado (ou já publicado antes) |
| 1 | Erro |
| 2 | Precisa de você: login ou captcha |
| 3 | Vídeo ou descrição não encontrados |

Pela linha de comando: `python tiktok/run_daily.py [--data AAAA-MM-DD] [--dry-run] [--private] [--gerar-se-faltar]`.

### Aprovação pelo Telegram (antes de publicar)

Com `exigir_aprovacao = true` no `tiktok/config.toml`, nada é publicado sem a sua aprovação:

1. Quando o vídeo do dia fica pronto, o bot **@ZaldemyBot** manda o vídeo e a descrição no Telegram, com três botões:
   - **✅ Aprovar**: o vídeo é publicado no horário da publicação. Se esse horário já passou, é publicado na hora.
   - **❌ Rejeitar**: hoje não é publicado nada.
   - **🔄 Gerar outro**: o quiz do dia é refeito, sem repetir palavras, e o novo vídeo chega para você aprovar.
2. Se ninguém aprovar até `aprovacao_limite` (padrão 23:00), o vídeo não é publicado e o bot avisa.
3. Depois de publicar, o bot avisa "✔ Publicado no TikTok!" ou informa o erro.

O token do bot fica no `.env` (`TELEGRAM_BOT_TOKEN`). O seu chat fica em `TELEGRAM_CHAT_ID`, gravado automaticamente no primeiro /start. Os botões só funcionam no seu chat. Para publicar sem aprovação, ponha `exigir_aprovacao = false`.

## 6. Testes e ajustes

- Testes automáticos (incluem a prova de que o validador rejeita palavra já usada):
  ```
  .venv\Scripts\python -m pytest -q
  ```
- Comparar com os banners de referência (`referencia/`):
  ```
  .venv\Scripts\python ferramentas\comparar_referencia.py
  ```
  Gera em `output/_comparacao/` as imagens lado a lado e sobrepostas.

---

## 7. Problemas comuns

| Mensagem no log | O que fazer |
|---|---|
| `Claude Code não encontrado. Instale e faça login com claude uma vez` | Instale o Claude Code (1.3) ou preencha `claude_code_path`. |
| `Limite de uso do plano do Claude atingido` | Espere o limite renovar, ou configure `"fallback_texto": "anthropic_api"` com uma chave no `.env`. |
| `Defina GOOGLE_TTS_API_KEY ou GOOGLE_APPLICATION_CREDENTIALS no .env` | Siga o passo 1.4. |
| `Google TTS respondeu 403` | A API não está ativada no projeto, o faturamento está desligado ou a chave está restrita a outra API. |
| `O vídeo tem X s, acima de 20 s` | Diminua `narracao_max_caracteres` ou as pausas. |
| `texto não coube nem no tamanho mínimo` | Algum texto ficou longo demais para o banner. O validador costuma impedir isso; se acontecer, diminua os limites em `LIMITES` (`zaldemy/conteudo.py`). |
