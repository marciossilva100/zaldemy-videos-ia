# Zaldemy: vídeos curtos diários com IA

*[English version](README.en.md)*

Sistema em Python que, todos os dias, cria um quiz de inglês sobre falsos cognatos com IA. Ele desenha os banners, narra com voz sintética (o inglês é gravado em inglês e conferido por reconhecimento de fala), monta os vídeos, pede aprovação pelo Telegram e publica no **TikTok, Facebook, Instagram e YouTube Shorts**, em português e em espanhol.

Construído quase 100% por prompts com o Claude Code — o código foi escrito pela IA. Meu papel: definir o produto e a arquitetura, as regras de negócio e de segurança, escrever os prompts, configurar as contas e APIs, e testar em produção para encontrar falhas e decidir as correções.

## Documentação

- [ESCOPO_DO_PROJETO.md](ESCOPO_DO_PROJETO.md): visão completa (arquitetura, fluxo, decisões e problemas resolvidos).
- [LEIA-ME.md](LEIA-ME.md): instalação e uso no Windows.

## Tecnologias

Python · Claude Code · ElevenLabs · Google Cloud Text-to-Speech e Speech-to-Text · Playwright · ffmpeg · Meta Graph API · YouTube Data API v3 (OAuth 2.0) · Telegram Bot API · Tkinter · Agendador de Tarefas do Windows

## Como rodar

```bat
instalar.bat          :: cria o .venv e instala as dependências
copy .env.example .env  :: preencha as chaves
"Abrir Painel.bat"    :: painel com todos os botões
```

Testes: `.venv\Scripts\python -m pytest tests`

Toda publicação tem um modo de teste, `--dry-run`, que faz tudo menos publicar.

## O que não está no repositório

Chaves e tokens (`.env`, `secrets/`), o perfil do Chrome do robô, logs, o conteúdo gerado (`output/`) e os registros de publicação.

## Créditos

- Emojis: [Twemoji](https://github.com/jdecked/twemoji) (CC-BY 4.0).
- Fonte: Plus Jakarta Sans (SIL Open Font License).
