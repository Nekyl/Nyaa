# Nyaa

Downloader CLI de torrents para anime e filmes/séries com interface rica no terminal. Tradução automática de legendas, monitoramento AniList e scoring inteligente de qualidade e idioma.

## Sobre

O Nyaa é um script CLI em Python que busca torrents na plataforma Nyaa (animes) e em fontes de filmes/séries, baixa automaticamente, e oferece tradução de legendas embutidas para português brasileiro.

São dois scripts baseados no mesmo código:
- **`nyaa.py`** — focado em animes (busca no Nyaa.si e espelhos)
- **`movie.py`** — focado em filmes e séries (busca em fontes como YTS, TPB)

## Funcionalidades

- **Busca inteligente** — limpa automaticamente termos técnicos (1080p, x264, AAC, etc.)
- **Scoring multi-critério** — avalia probabilidade de legendas PT-BR, dublagem, qualidade de resolução e similaridade de título
- **Tradução de legendas** — extrai legenda embutida com ffmpeg, traduz com Google Translate em lote, protege tags ASS/SSA
- **Retomada de tradução** — continua de onde parou se interrompido
- **Monitoramento AniList** — acompanha animes da sua lista via token de API
- **Múltiplas fontes** — Nyaa.si, Sukebei e espelhos
- **Download direto** — via libtorrent ou magnet link externo
- **Auto-detecção de ambiente** — ajusta pastas de download para Android/Termux ou desktop

## Tecnologias

- **Python 3**
- `requests`, `lxml` (scraping e parsing)
- `rich` (UI no terminal)
- `deep_translator` (tradução via Google Translate)
- `libtorrent` (download torrent, opcional)
- `ffmpeg`/`ffprobe` (extração de streams de legenda)

## Dependências

```bash
pip install requests lxml rich deep-translator
```

### Opcional

```bash
# Para download direto via libtorrent
pip install libtorrent

# ffmpeg deve estar instalado no sistema
# Termux: pkg install ffmpeg
# Ubuntu: sudo apt install ffmpeg
```

## Configuração

```bash
# Token do AniList (para monitoramento)
export ANILIST_TOKEN="seu_token_aqui"

# Chave da API (Real-Debrid, se aplicável)
export RD_API_KEY="sua_chave_aqui"
```

## Uso

```bash
# Anime via Nyaa
python nyaa.py

# Filmes e séries
python movie.py
```

## Funcionamento

1. **Busca** — o usuário digita o nome do anime/filme/episódio
2. **Scoring** — cada resultado recebe uma pontuação baseada em idioma, qualidade, resolução e similaridade
3. **Seleção** — os resultados são apresentados ordenados por pontuação
4. **Download** — via libtorrent ou abre magnet link no cliente externo
5. **Tradução** — extrai legendas embutidas e traduz para PT-BR

## 📜 Licença

Este projeto é licenciado sob a **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License**.

[![Licença CC BY-NC-SA 4.0](https://i.creativecommons.org/l/by-nc-sa/4.0/88x31.png)](http://creativecommons.org/licenses/by-nc-sa/4.0/)

Para ver uma cópia desta licença, visite [http://creativecommons.org/licenses/by-nc-sa/4.0/](http://creativecommons.org/licenses/by-nc-sa/4.0/).
