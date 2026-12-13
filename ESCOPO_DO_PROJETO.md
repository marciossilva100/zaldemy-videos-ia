# Zaldemy: sistema automático de vídeos curtos com IA

Escopo completo: o que o sistema faz, como foi construído, como funciona por dentro e quais problemas foram resolvidos.

---

## 1. Resumo

Todos os dias, sem intervenção manual, o sistema:

1. **cria** um quiz de inglês sobre um falso cognato (uma palavra que parece português ou espanhol, mas significa outra coisa), escrito por IA e adaptado à cultura do público;
2. **desenha** 3 banners verticais (pergunta, resposta e divulgação do app Zaldemy);
3. **narra** cada banner com voz sintética, com o inglês sempre pronunciado em inglês e conferido automaticamente;
4. **monta** os vídeos: uma versão para cada rede, cada uma com o seu final;
5. **escreve** a descrição de cada rede;
6. **manda tudo para o Telegram** para eu aprovar ou rejeitar;
7. depois da aprovação, **publica** no TikTok, no Facebook (Página Zaldemy), no Instagram (@zaldemy) e no YouTube Shorts.

Funciona em **português** e em **espanhol** (um, outro ou os dois) e roda sozinho pelo Agendador de Tarefas do Windows, inclusive tirando o PC da suspensão.

**Objetivo de negócio:** divulgar o app Zaldemy (flashcards com repetição espaçada para aprender idiomas) com conteúdo diário, sem gastar horas por dia produzindo e postando.

---

## 2. Como foi construído

### Meu papel
- Defini o produto: o formato do quiz, a sequência dos 3 banners, as redes, os horários e o tom.
- Defini as **regras de negócio e de segurança**: aprovação humana obrigatória, nunca publicar na conta errada, nunca publicar duas vezes, inglês sempre pronunciado em inglês, conteúdo adaptado à cultura.
- Escrevi e ajustei os **prompts** que geram o conteúdo.
- Criei as contas e credenciais: Google Cloud, ElevenLabs, Meta for Developers, YouTube/OAuth e o bot do Telegram.
- **Testei em produção**, encontrei falhas (pronúncia errada, queda de visualizações, avisos falsos de erro) e decidi as correções.

### Papel da IA
- **Claude Code** como ferramenta de programação: escreveu e alterou o código a partir das minhas instruções, rodou testes e diagnosticou erros pelos logs.
- **Claude (via Claude Code em modo `-p`)** como gerador do conteúdo diário: recebe o prompt e devolve o quiz em JSON.
- **Claude no navegador** para configurar consoles (Google Cloud, Meta, YouTube), seguindo prompts que preparei.

### Método de trabalho
- Ciclos curtos: pedido → implementação → **teste real** → ajuste.
- Toda função que publica tem um modo **`--dry-run`**: faz tudo, menos publicar de verdade (descarta o rascunho, ou envia como privado e apaga).
- Logs e capturas de tela de cada execução para investigar problemas.
- Testes automatizados (pytest) para as regras do conteúdo e da narração.

---

## 3. Tecnologias

| Área | Ferramenta |
|---|---|
| Linguagem | Python 3.14 (ambiente virtual `.venv`) |
| Geração de texto | Claude Code (`claude -p`), saída em JSON validada |
| Banners | HTML/CSS + Playwright (Chromium) para renderizar PNG 1080×1920 |
| Voz principal | ElevenLabs (`eleven_multilingual_v2`; `eleven_turbo_v2_5` com idioma travado em inglês para os trechos em inglês) |
| Voz reserva | Google Cloud Text-to-Speech (vozes Chirp3-HD; voz en-US para o inglês) |
| Conferência de pronúncia | Google Cloud Speech-to-Text (detecção de idioma) |
| Vídeo | ffmpeg (via `imageio-ffmpeg`): imagens + áudio + música de fundo + fades |
| Aprovação | Telegram Bot API (vídeos + botões Aprovar/Rejeitar) |
| TikTok | Automação de navegador (Playwright, Chrome com perfil próprio) |
| Facebook | Automação de navegador (Meta Business Suite) |
| Instagram | Meta Graph API (Reels), com o navegador como reserva |
| YouTube | YouTube Data API v3 com OAuth 2.0 |
| Interface | Painel desktop em Tkinter (`painel.pyw`) |
| Agendamento | Agendador de Tarefas do Windows (PowerShell), com "despertar o PC" |
| Rede corporativa | `truststore` para usar os certificados do Windows no SSL |

---

## 4. Estrutura do projeto

```
main.py                 → gera o conteúdo do dia (quiz, banners, voz, vídeos, descrições)
painel.pyw              → painel com botões para quem não é técnico
config.json             → idiomas, horários, voz, velocidade, textos fixos
prompts/                → prompts editáveis (instruções gerais + português + espanhol)
exemplos/               → quiz de exemplo por idioma (mostrado ao Claude como modelo)
templates/              → HTML/CSS dos banners
assets/                 → fontes, logo, músicas, telas do app, gravações de inglês conferidas
zaldemy/
  conteudo.py           → prompt, chamada ao Claude, validação do JSON, montagem da narração
  render.py             → desenha os banners
  tts.py                → narração (ElevenLabs/Google), trechos em inglês, pausas, cota
  conferencia.py        → confere se o inglês foi falado em inglês (Speech-to-Text)
  video.py              → monta os vídeos com ffmpeg
  descricoes.py         → descrições de cada rede
  historico.py          → nunca repetir palavra
tiktok/
  run_daily.py          → orquestra a publicação do dia
  aprovacao.py          → fluxo de aprovação pelo Telegram
  telegram_bot.py       → envio de mensagens e vídeos
  tiktok_poster.py      → robô do TikTok
  humano.py             → comportamento humano (pausas, digitação) e validação de links
facebook/
  facebook_reels.py     → robô do Facebook/Instagram pelo navegador
  meta_api.py           → publicação e conferência pela Graph API
youtube/
  youtube_shorts.py     → publicação no YouTube Shorts pela API
tests/                  → testes automatizados
secrets/, .env          → chaves e tokens (fora do Git)
logs/, output/          → registros e conteúdo gerado por dia
```

---

## 5. Fluxo diário, passo a passo

### 5.1 Geração (tarefa "Zaldemy Banners")

1. O Agendador do Windows acorda o PC e roda `main.py`. O programa impede o Windows de voltar a dormir no meio do processo.
2. **Escolha da palavra:** o histórico (`data/historico.json`) garante que nenhuma palavra se repita.
3. **Prompt:** junta as instruções gerais, as regras do idioma (português ou espanhol), um exemplo completo em JSON e as regras técnicas.
4. **Claude gera o quiz em JSON:** contexto, frase em inglês, pergunta, opções A/B, resposta, correção, "outras que enganam" e o conteúdo do banner 3.
5. **Validação:** campos obrigatórios, tamanhos de texto, resposta coerente e inglês só nos lugares permitidos. Se falhar, pede de novo.
6. **Banners:** o HTML é preenchido e renderizado em PNG 1080×1920. O banner 3 tem uma versão por rede ("Procure no Google Play", "Link na bio", "Link na descrição").
7. **Narração:** um áudio por banner (detalhes na seção 6).
8. **Vídeos:** 3 vídeos MP4 (TikTok, Instagram e Facebook), com fade entre banners, voz e música de fundo baixa.
9. **Descrições:** texto de cada rede com gancho, pergunta, opções, chamada para comentar, divulgação do app e hashtags.
10. **Telegram:** chegam os vídeos de cada rede (TikTok, Instagram, Facebook e YouTube) com a descrição e uma mensagem final com o idioma, a palavra e os botões **Aprovar / Rejeitar**. Se a conferência de pronúncia achou algo suspeito, vem um alerta.

### 5.2 Publicação (tarefa "Zaldemy TikTok")

1. O Agendador roda `run_daily.py` no horário escolhido, com até 15 minutos de variação aleatória para não ser sempre no mesmo minuto.
2. Só publica se o vídeo do dia foi **aprovado** no Telegram. Se você aprovar depois do horário, publica na hora da aprovação.
3. Ordem: **TikTok → Facebook → Instagram → YouTube**, com intervalo aleatório de 3 a 7 minutos entre as redes.
4. Ao final, um **resumo no Telegram**: ✔ publicado ou ✖ motivo, por rede.

---

## 6. Narração e pronúncia

### O problema
A voz em português lia palavras inglesas com sotaque brasileiro: "data" saía como "dáta", e "Sympathetic" e "Apology" saíam erradas. Tentar escrever a pronúncia ("simpatétic") piorou.

### A solução
1. **Marcação do inglês:** ao montar a narração, todo trecho em inglês (a frase, a palavra na pergunta, as palavras da correção e as "outras que enganam") é marcado como `⟦...⟧`.
2. **Gravação separada:** a narração é cortada em pedaços. O português é gravado com a voz normal. Cada trecho em inglês é gravado com o idioma **travado em inglês** (ElevenLabs com `language_code="en"`, ou a voz en-US do Google).
3. **Junção natural:** os silêncios das pontas são aparados e os pedaços são unidos com pausas curtas (0,30 s depois de pontuação, 0,07 s no meio da frase).
4. **Conferência automática:** cada trecho em inglês é enviado ao Google Speech-to-Text, que identifica o idioma falado. Se não for inglês, o trecho é regravado até 2 vezes. Se ainda assim falhar, o vídeo chega no Telegram com um **alerta de pronúncia**.
5. **Cache:** trechos já conferidos ficam salvos (`assets/ingles/`) e não são gravados nem pagos de novo.

### Vozes e cota
- O painel permite escolher **ElevenLabs** ou **Google**.
- Se a cota da ElevenLabs acabar, o sistema **pausa a ElevenLabs até a data de renovação** (consultada na API) e usa o Google sozinho.
- A velocidade é ajustável no painel. O botão de teste usa uma gravação guardada e acelera localmente com ffmpeg, **sem gastar cota**.

---

## 7. Prompts e cultura

- Os prompts ficam em `prompts/` e podem ser editados pelo painel (com "restaurar padrão").
- **Português e espanhol têm regras próprias.** Uma pegadinha que engana brasileiros pode não enganar hispanofalantes, e vice-versa. Por isso cada idioma tem a sua lista de "pegadinhas só para brasileiro / só para hispanofalante". **Nunca se traduz uma pegadinha de um idioma para o outro.**
- O espanhol segue a cultura da América Latina (cenários, expressões, tom).
- O Claude recebe um **exemplo completo por idioma** e devolve JSON, que é validado antes de qualquer coisa ser desenhada.
- Regras fixas: inglês só nos campos certos; em negrito na correção, para a voz saber o que ler em inglês; sem links nem domínios no texto.

---

## 8. Publicação em cada rede

### TikTok (navegador)
- Chrome com **perfil próprio do robô** (login feito uma vez).
- Envia o vídeo, **digita** a legenda (não cola), liga o rótulo "Conteúdo gerado por IA" e publica.
- Confere a publicação pela lista de vídeos e pela descrição.

### Facebook (navegador)
- Publicava pela Graph API, mas as visualizações caíram e **voltou para o navegador**.
- Business Suite → criar Reel → envio → texto digitado → capa (banner 1) → público → Compartilhar.
- **Confere o destino 3 vezes** (ao abrir, depois do envio e antes de publicar): só a Página Zaldemy; desmarca o Instagram em "Postar em".
- Confirma a publicação na lista do Business Suite. Se o navegador fechar no meio, **confirma pela Graph API** (só leitura).

### Instagram (API, com reserva no navegador)
- Graph API: cria o container do Reel, espera o processamento e publica. Põe a capa com um truque de imagem temporária, que depois é apagada.
- Até 3 tentativas com containers novos. Se mesmo assim falhar antes de publicar, o navegador assume.
- Envia o rótulo de IA (`is_ai_generated`) quando aceito.

### YouTube Shorts (API)
- OAuth 2.0 (app "Zaldemy Publisher", autorizado uma vez; o token fica em `secrets/`).
- Confere se o canal é o do Zaldemy antes de qualquer envio.
- Envia como **privado** → espera o processamento → aplica a capa → torna **público**.
- Título "O que é "palavra"? Pegadinha do inglês 🇺🇸" (ou "¿Qué significa…? Trampa del inglés" em espanhol), com a descrição e as tags do TikTok e a marcação de conteúdo sintético (IA).
- Exigiu verificar o canal por telefone para liberar capas personalizadas.

---

## 9. Segurança e confiabilidade

- **Aprovação humana obrigatória:** nada vai ao ar sem o "Aprovar" no Telegram.
- **Contas fixas:** os IDs da Página, do Instagram e do canal do YouTube são conferidos. Se forem outros, o robô **para** em vez de publicar.
- **Nunca publica duas vezes:** cada vídeo é identificado por hash (SHA-256) e registrado **antes** do clique final. Se algo der errado depois, ele não tenta de novo sozinho.
- **Validação de links:** a legenda só pode ter links permitidos (Google Play do Zaldemy, zaldemy.com).
- **Rótulo de IA** nas redes, sem bloquear a publicação se a opção não aparecer.
- **Segredos** só em `.env` e `secrets/`, fora do Git e nunca escritos nos logs (os tokens são mascarados nas mensagens de erro).
- **Comportamento humano no navegador:** pausas aleatórias, digitação em vez de colar, horário variável e intervalo entre redes.
- **Modo teste (`--dry-run`)** em todas as redes.
- **Trava de execução** para dois processos não publicarem ao mesmo tempo.
- **Logs e capturas de tela** de cada execução em `logs/`.

---

## 10. Painel de controle

Para usar sem terminal:
- Gerar o conteúdo do dia, teste rápido e teste com voz.
- Ligar ou desligar o agendamento (horários de geração e de publicação, com os dois-pontos automáticos).
- Idiomas: ☑ Português ☐ Espanhol.
- Voz (ElevenLabs/Google), velocidade e o botão "Ouvir a voz"; aviso quando a ElevenLabs está sem cota.
- Música de fundo e volume.
- Editor de prompts.
- Login no TikTok e no Facebook.
- Miniaturas do resultado, registro do andamento e mensagem de confirmação ao salvar.

---

## 11. Problemas reais resolvidos

| Problema | Causa | Solução |
|---|---|---|
| Palavras em inglês lidas em português | A voz em português lia tudo com regras do português | Trechos em inglês gravados à parte com idioma travado + conferência automática por reconhecimento de fala |
| Grafia de pronúncia ("simpatétic") piorou | A voz lia a grafia como português | Abandonada; substituída pela solução acima |
| Upload no Instagram falhava às vezes | Falha de processamento na Meta | 3 tentativas com container novo + navegador como reserva |
| Visualizações baixas no Facebook | Suspeita da publicação via API | Voltou para o navegador (método escolhido por rede) |
| Cota da ElevenLabs acabando | Limite mensal | Pausa automática até a renovação, com o Google como reserva |
| Aviso "Facebook não publicado" com o Reel no ar | Janela do navegador fechou durante a conferência | Conferência de reserva pela Graph API |
| Erro 403 no OAuth do YouTube | App configurado como "interno" de outra organização | App passado para "externo / em produção" |
| YouTube recusava a capa | Canal não verificado | Verificação por telefone; o robô deixa o vídeo privado e avisa até resolver |
| SSL falhando na rede | Certificado corporativo | `truststore` |
| PC dormindo na hora de rodar | Suspensão do Windows | Tarefas com "despertar o PC" + bloqueio de suspensão durante a execução |
| Pegadinhas que não funcionam em espanhol | A mesma pegadinha não engana os dois públicos | Regras e listas de pegadinhas por idioma e cultura |

---

## 12. Números e testes

- ~6.300 linhas de Python.
- 16 testes automatizados (pytest) nas regras do conteúdo e da narração.
- Testes em modo teste por rede antes de ligar cada uma: rascunho descartado ou vídeo privado apagado, sem nada publicado.
- Publicações reais em 4 redes, em 2 idiomas.

> Acrescente aqui os seus números reais: vídeos publicados, visualizações, seguidores ganhos, tempo economizado por dia.

---

## 13. Possíveis evoluções

- Painel de métricas (visualizações por rede e por idioma).
- Teste A/B de horários e ganchos.
- Mais idiomas de público.
- Conferir no TikTok a contagem de publicações de forma mais robusta.
- Opção de publicar no YouTube pelo navegador, se a API reduzir o alcance.
