import sys
import os
import time
import requests
import urllib.parse
import warnings
import re
import json
import difflib
import math
import datetime
import subprocess
from deep_translator import GoogleTranslator
from lxml import html, etree
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.prompt import Prompt
from rich.progress import Progress, BarColumn, TextColumn, DownloadColumn, TransferSpeedColumn, TaskProgressColumn
from rich.align import Align
from rich import box

ANILIST_TOKEN = os.getenv("ANILIST_TOKEN")
RD_API_KEY = os.getenv("RD_API_KEY")
MONITOR_FILE = os.path.expanduser("~/nyaa/.anilist_monitor.json")

NYAA_DOMAINS = ["nyaa.si", "nyaa.land", "nyaa.iss.one"]
SUKEBEI_DOMAINS = ["sukebei.nyaa.si", "sukebei.nyaa.land", "sukebei.nyaa.iss.one"]

TRACKERS_TURBO = [
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://tracker.coppersurfer.tk:6969/announce",
    "udp://tracker.leechers-paradise.org:6969/announce",
    "udp://9.rarbg.to:2710/announce",
    "udp://tracker.pirateparty.gr:6969/announce",
    "udp://tracker.cyberia.is:6969/announce",
    "http://tracker.openbittorrent.com:80/announce",
    "udp://tracker.tiny-vps.com:6969/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://retracker.lanta-net.ru:2710/announce",
    "udp://open.stealth.si:80/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.moeking.me:6969/announce"
]

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
}

warnings.filterwarnings("ignore", category=DeprecationWarning)

LT_AVAILABLE = False
try:
    import libtorrent as lt
    LT_AVAILABLE = True
except ImportError:
    pass

console = Console()
USE_NYAA_PATH = False

def clean_filename(name):
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()

def smart_clean_search(query):
    q = re.sub(r'\[\s*(1080p|720p|WEB|AAC|MKV|MP4|x264|x265|HEVC|PT-BR|Multi|Sub)\s*\]', ' ', query, flags=re.IGNORECASE)
    if q.count('[') > 1: q = re.sub(r'\[.*?\]', ' ', q)
    q = re.sub(r'\(.*?\)', ' ', q)
    q = q.replace(' - ', ' ')
    return ' '.join(q.split()).strip()

def sanitize_for_parsing(text):
    text = re.sub(r'\b(1080p|720p|480p|2160p|4k|UHD)\b', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(x264|x265|h264|h265|hevc|avc|vc1|vp9)\b', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(aac|flac|ac3|eac3|dts|truehd|opus|mp3)\b', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(web-dl|webrip|bluray|bdrip|hdtv|repack|proper)\b', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(dual|audio|multi|subs?|legendado|dublado|pt-br)\b', '', text, flags=re.IGNORECASE)
    text = re.sub(r'[\[\(]?[A-Fa-f0-9]{8}[\]\)]?', '', text)
    return text

def get_target_folder(base_root, show_name, season):
    if not os.path.exists(base_root): os.makedirs(base_root, exist_ok=True)
    pastas = [d for d in os.listdir(base_root) if os.path.isdir(os.path.join(base_root, d))]
    match = difflib.get_close_matches(show_name, pastas, n=1, cutoff=0.6)
    folder_name = match[0] if match else clean_filename(show_name)
    show_path = os.path.join(base_root, folder_name)
    season_folder = f"Season {season:02d}"
    final_path = os.path.join(show_path, season_folder)
    return final_path, folder_name

def get_base_folder():
    if "ANDROID_ROOT" in os.environ:
        base = "/storage/emulated/0/Download"
    else:
        base = os.path.join(os.path.expanduser('~'), 'Downloads')
    
    if USE_NYAA_PATH:
        base = os.path.join(base, "Nyaa")
        mode = "[bold blue]Modo Nyaa[/bold blue]"
    else:
        base = os.path.join(base, "Anime", "localanime")
        mode = "[bold magenta]Modo Local[/bold magenta]"
        
    return base, mode

def analisar_intencao(query):
    numeros = re.findall(r'\b(?:s|season|e|ep|episodio)?\s*(\d+)\b', query, re.IGNORECASE)
    if not numeros or re.search(r'\b(batch|complete|completo)\b', query, re.IGNORECASE):
        return 'batch', []
    return 'specific', numeros

def calcular_probabilidades(titulo, query, query_info, source="Generic", seeds=0):
    t = titulo.lower()
    tipo_busca, numeros_busca = query_info
    
    prob_sub = 100 if any(x in t for x in ["pt-br", "por-br", "legendado", "brazilian", "ptbr"]) else \
               75 if any(x in t for x in ["multisub","multi-sub", "multi sub", "judas", "multiple subtitle", "erai-raws"]) else \
               60 if "subsplease" in t else 0
    prob_audio = 100 if any(x in t for x in ["dublado", "dub pt", "pt dub"]) else \
                 75 if "multi-audio" in t else \
                 50 if "dual" in t else \
                 70 if source in ["YTS", "TPB"] else 0

    is_anime = source.startswith("Nyaa") or any(k in t for k in ["anime", "frieren", "sousou", "japan", "raws", "horriblesubs"])

    if is_anime:
        base_score = prob_sub * 1.5 + prob_audio * 0.3
    else:
        base_score = prob_sub * 0.7 + prob_audio * 1.3

    if prob_sub == 100:
        base_score += 1000  
    elif prob_sub == 75:
        base_score += 300   
    
    if "subsplease" in t or "horriblesubs" in t:
        base_score -= 200

    target_season = None
    s_match = re.search(r'\bS(\d+)(?:E\d+)?\b', query, re.IGNORECASE)
    if s_match:
        target_season = int(s_match.group(1))
        
    t_season, _, _, _, _ = parse_media_info(titulo, titulo)
    
    if target_season is not None and t_season != target_season:
        base_score -= 2000 

    if "1080p" in t:
        base_score += 12 if is_anime else 10
    if "2160p" in t or "4k" in t:
        base_score += 8 if is_anime else 15

    is_batch_torrent = bool(re.search(r'\b(batch|complete|completo|pack|season|temporada|\d+-\d+|01\\\~\d+|s\d+\s*$)', t))
    if tipo_busca == 'batch':
        if is_batch_torrent: base_score += 50 
        elif re.search(r'e\d+|ep\s*\d+', t): base_score -= 20
    elif tipo_busca == 'specific':
        matches = sum(1 for num in numeros_busca if re.search(fr'\b0?{num}\b', t))
        if matches >= len(numeros_busca): base_score += 60
        elif matches > 0: base_score += 30
        if is_batch_torrent: base_score -= 10

    clean_t = limpar_lixo_tecnico(titulo)
    clean_q = limpar_lixo_tecnico(query)
    sim_ratio = difflib.SequenceMatcher(None, clean_t.lower(), clean_q.lower()).ratio()
    base_score += sim_ratio * 100

    if sim_ratio < 0.6:
        base_score -= 200

    seed_bonus = math.sqrt(seeds) * 2 if seeds > 0 else 0
    final_score = base_score + seed_bonus

    return prob_sub, prob_audio, final_score

def extrair_hash(magnet):
    match = re.search(r'urn:btih:([a-zA-Z0-9]+)', magnet, re.IGNORECASE)
    return match.group(1).lower() if match else None

def verificar_cache_rd(resultados):
    if not RD_API_KEY or not resultados:
        return resultados
    
    hashes = []
    hash_to_idx = {}
    for idx, r in enumerate(resultados):
        h = extrair_hash(r['magnet'])
        if h:
            hashes.append(h)
            if h not in hash_to_idx:
                hash_to_idx[h] = []
            hash_to_idx[h].append(idx)
            
    if not hashes: 
        return resultados
        
    hashes_str = "/".join(list(set(hashes))[:100])
    url = f"https://api.real-debrid.com/rest/1.0/torrents/instantAvailability/{hashes_str}"
    headers = {"Authorization": f"Bearer {RD_API_KEY.strip()}"}
    
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            for h, info in data.items():
                if 'rd' in info and isinstance(info['rd'], list) and len(info['rd']) > 0:
                    for idx in hash_to_idx.get(h.lower(), []):
                        resultados[idx]['rd_cached'] = True
                        resultados[idx]['score'] += 300
        elif resp.status_code == 403 and "disabled_endpoint" in resp.text:
            console.print("[dim yellow]⚠️ RD Check desativado temporariamente pelo servidor deles. O download direto ainda será tentado![/dim yellow]")
    except:
        pass
        
    return sorted(resultados, key=lambda x: x['score'], reverse=True)

def buscar_nyaa(nome, query_info):
    nyaa_query = nome
    match_ep = re.search(r'(.*?)\s+S\d+E(\d+)', nome, re.IGNORECASE)
    if match_ep:
        base = match_ep.group(1).strip()
        ep = match_ep.group(2)
        nyaa_query = f"{base} {ep}"
        
    query = urllib.parse.quote(nyaa_query)
    resultados = []
    hashes_vistos = set()

    for domain in NYAA_DOMAINS:
        try:
            response = requests.get(f"https://{domain}/?page=rss&q={query}&c=1_2", timeout=5)
            root = etree.fromstring(response.content)
            items = root.xpath('.//item')
            
            if not items:
                response = requests.get(f"https://{domain}/?page=rss&q={query}&c=0_0", timeout=5)
                root = etree.fromstring(response.content)
                items = root.xpath('.//item')
                
            for item in items:
                title_elem = item.find('title')
                title = title_elem.text if title_elem is not None else ""
                category_elem = item.find('category')
                category = category_elem.text if category_elem is not None else ""
                
                if "porno" not in nome.lower() and "Hentai" in category: 
                    continue
                
                info_hash_elem = item.xpath('.//*[local-name()="infoHash"]/text()')
                info_hash = info_hash_elem[0] if info_hash_elem else None
                hash_str = info_hash if info_hash else title
                
                if hash_str in hashes_vistos: 
                    continue
                hashes_vistos.add(hash_str)
                
                link_elem = item.find('link')
                link = link_elem.text if link_elem is not None else ""
                magnet = f"magnet:?xt=urn:btih:{info_hash}&dn={urllib.parse.quote(title)}" if info_hash else link
                
                seeds_elem = item.xpath('.//*[local-name()="seeders"]/text()')
                seeds = int(seeds_elem[0]) if seeds_elem else 0
                
                source_name = f"Nyaa ({domain.replace('nyaa.', '')})"
                p_sub, p_audio, score = calcular_probabilidades(title, nome, query_info, source=source_name, seeds=seeds)
                resultados.append({'titulo': title, 'sub': p_sub, 'audio': p_audio, 'magnet': magnet, 'score': score, 'seeds': seeds, 'source': source_name})
        except:
            continue
            
    return resultados

def is_hentai_query(query):
    keywords = ['hentai', 'gyaru', 'manko', 'paizuri', 'creampie', 'nakadashi', 'ahegao', 'iribitari', 'doujin', 'doujinshi', 'uncensored', 'sukebei', 'eromanga', 'ecchi', 'h-manga', 'handjob', 'tentacle', 'ero', 'adult', 'porn', 'porno']
    q_lower = query.lower()
    return any(kw in q_lower for kw in keywords)

def buscar_sukebei(nome, query_info):
    query = urllib.parse.quote(nome)
    resultados = []
    hashes_vistos = set()
    
    for domain in SUKEBEI_DOMAINS:
        try:
            response = requests.get(f"https://{domain}/?page=rss&q={query}&c=0_0", timeout=6)
            root = etree.fromstring(response.content)
            items = root.xpath('.//item')
            
            for item in items:
                title_elem = item.find('title')
                title = title_elem.text.strip() if title_elem is not None else ""
                
                info_hash_elem = item.xpath('.//*[local-name()="infoHash"]/text()')
                info_hash = info_hash_elem[0] if info_hash_elem else None
                hash_str = info_hash if info_hash else title
                
                if hash_str in hashes_vistos: 
                    continue
                hashes_vistos.add(hash_str)

                link_elem = item.find('link')
                link = link_elem.text if link_elem is not None else ""
                magnet = f"magnet:?xt=urn:btih:{info_hash}&dn={urllib.parse.quote(title)}" if info_hash else link
                
                seeds_elem = item.xpath('.//*[local-name()="seeders"]/text()')
                seeds = int(seeds_elem[0]) if seeds_elem else 0
                
                source_name = f"Sukebei ({domain.replace('sukebei.nyaa.', '')})"
                p_sub, p_audio, score = calcular_probabilidades(title, nome, query_info, source=source_name, seeds=seeds)
                
                if is_hentai_query(nome):
                    score += 50
                    
                resultados.append({'titulo': title, 'sub': p_sub, 'audio': p_audio, 'magnet': magnet, 'score': score, 'seeds': seeds, 'source': source_name})
        except:
            continue
            
    return resultados

def buscar_solidtorrents(nome, query_info):
    try:
        query = urllib.parse.quote(nome)
        url = f"https://solidtorrents.to/api/v1/search?q={query}&category=video&sort=seeders"
        resp = requests.get(url, timeout=8).json()
        resultados = []
        if 'results' in resp:
            for item in resp['results']:
                seeds = item['swarm']['seeders']
                if seeds <= 0: continue
                p_sub, p_audio, score = calcular_probabilidades(item['title'], nome, query_info, source="Solid", seeds=seeds)
                resultados.append({'titulo': item['title'], 'sub': p_sub, 'audio': p_audio, 'magnet': item['magnet'], 'score': score, 'seeds': seeds, 'source': 'Solid'})
        return resultados
    except: return []

def buscar_tpb(nome, query_info):
    try:
        url = f"https://apibay.org/q.php?q={urllib.parse.quote(nome)}&cat=200"
        resp = requests.get(url, headers=HEADERS, timeout=8).json()
        resultados = []
        if resp and isinstance(resp, list) and resp[0].get('name') != 'No results returned':
            for item in resp[:15]:
                seeds = int(item['seeders'])
                if seeds <= 0: continue
                magnet = f"magnet:?xt=urn:btih:{item['info_hash']}&dn={urllib.parse.quote(item['name'])}&tr=udp://tracker.opentrackr.org:1337/announce"
                p_sub, p_audio, score = calcular_probabilidades(item['name'], nome, query_info, source="TPB", seeds=seeds)
                resultados.append({'titulo': item['name'], 'sub': p_sub, 'audio': p_audio, 'magnet': magnet, 'score': score, 'seeds': seeds, 'source': 'TPB'})
        return resultados
    except: return []

def buscar_1337x(nome, query_info):
    try:
        query = urllib.parse.quote(nome)
        url = f"https://www.1337xx.to/search/{query}/1/"
        response = requests.get(url, headers=HEADERS, timeout=10)
        tree = html.fromstring(response.content)
        resultados = []
        rows = tree.xpath('//table[contains(@class, "table-list")]/tbody/tr')[:10]
        
        for row in rows:
            cells = row.xpath('./td')
            if len(cells) < 3: continue
            
            title_links = cells[0].xpath('./a[not(contains(@class, "icon"))]')
            if not title_links: continue
            
            title = title_links[0].text_content().strip()
            page_link = "https://www.1337xx.to" + title_links[0].get('href')
            
            seeders_text = cells[1].text_content().strip()
            seeders = int(seeders_text) if seeders_text.isdigit() else 0
            if seeders <= 0: continue
            
            try:
                page_response = requests.get(page_link, headers=HEADERS, timeout=7)
                page_tree = html.fromstring(page_response.content)
                magnet_links = page_tree.xpath('//a[starts-with(@href, "magnet:?")]/@href')
                if not magnet_links: continue
                magnet = magnet_links[0]
            except: continue
            
            p_sub, p_audio, score = calcular_probabilidades(title, nome, query_info, source="1337x", seeds=seeders)
            resultados.append({'titulo': title, 'sub': p_sub, 'audio': p_audio, 'magnet': magnet, 'score': score, 'seeds': seeders, 'source': '1337x'})
            
        return resultados
    except: return []

def buscar_bitsearch(nome, query_info):
    try:
        query = urllib.parse.quote(nome)
        url = f"https://bitsearch.to/search?q={query}&sort=seeders"
        response = requests.get(url, headers=HEADERS, timeout=10)
        tree = html.fromstring(response.content)
        resultados = []
        
        items = tree.xpath('//li[contains(@class, "card")]')[:15]
        for item in items:
            title_elem = item.xpath('.//h5/a')
            stats_elem = item.xpath('.//div[contains(@title, "Seeders")]')
            magnet_elem = item.xpath('.//a[contains(@class, "dl-magnet")]')
            
            if not (title_elem and stats_elem and magnet_elem): continue
            
            title = title_elem[0].text_content().strip()
            seeders_text = stats_elem[0].text_content().strip()
            seeders = int(seeders_text) if seeders_text.isdigit() else 0
            
            if seeders <= 0: continue
            magnet = magnet_elem[0].get('href')
            
            p_sub, p_audio, score = calcular_probabilidades(title, nome, query_info, source="BitSearch", seeds=seeders)
            resultados.append({'titulo': title, 'sub': p_sub, 'audio': p_audio, 'magnet': magnet, 'score': score, 'seeds': seeders, 'source': 'BitSearch'})
            
        return resultados
    except: return []

def buscar_universal(nome, nome_eng=None):
    query_info = analisar_intencao(nome)
    def realizar_buscas(termo):
        query_info = analisar_intencao(termo)
        res = []
        if is_hentai_query(termo):
            console.print("[magenta]Vasculhando Sukebei...[/magenta]")
            res += buscar_sukebei(termo, query_info)
        res += buscar_nyaa(termo, query_info)
        tem_bons_resultados = any(r['score'] > 100 for r in res)
        if not tem_bons_resultados or not is_hentai_query(termo):
            res += buscar_tpb(termo, query_info)
            res += buscar_1337x(termo, query_info)
            res += buscar_bitsearch(termo, query_info)
            res += buscar_solidtorrents(termo, query_info)
        return res

    # console.print(f"[cyan]Buscando original: '{nome}'...[/cyan]")
    resultados_finais = realizar_buscas(nome)
    
    if not resultados_finais or not any(r['score'] > 80 for r in resultados_finais):
        if nome_eng:
            resultados_finais.extend(realizar_buscas(nome_eng))
            
    if not resultados_finais or not any(r['score'] > 80 for r in resultados_finais):
        nome_limpo = smart_clean_search(nome)
        if nome_limpo.lower() != nome.lower() and len(nome_limpo) > 3:
            console.print(f"[yellow]Tentando termo limpo: '{nome_limpo}'...[/yellow]")
            resultados_finais.extend(realizar_buscas(nome_limpo))
            
    if not resultados_finais:
        try:
            traducao = GoogleTranslator(source='auto', target='en').translate(nome)
            if traducao and traducao.lower() != nome.lower():
                console.print(f"[yellow]Tentando termo em inglês: '{traducao}'...[/yellow]")
                resultados_finais.extend(realizar_buscas(traducao))
        except: pass
        
    if not resultados_finais: return []
    unicos = {r['magnet']: r for r in resultados_finais if r['magnet']}
    
    resultados_finais = list(unicos.values())
    if RD_API_KEY:
        console.print("[cyan]⚡ Verificando disponibilidade no Real-Debrid...[/cyan]")
        resultados_finais = verificar_cache_rd(resultados_finais)
        
    return sorted(resultados_finais, key=lambda x: x['score'], reverse=True)

def limpar_lixo_tecnico(txt):
    txt = txt.lower()
    txt = re.sub(r'[._\-|]+', ' ', txt)
    txt = re.sub(r'\[.*?\]|\(.*?\)', '', txt)
    txt = re.sub(r'\.(mkv|mp4|avi|webm|ts|m4v)$', '', txt, flags=re.IGNORECASE)
    txt = re.sub(r'\b(19|20)\d{2}\b', '', txt)
    tags = r'\b(1080p|720p|480p|2160p|4k|8k|uhd|bluray|bdrip|brrip|web|dl|rip|web-dl|webrip|hdtv|repack|proper|multi|sub|subs|dub|dublado|legendado|dual|audio|e?ac3|ddp?\d?|dts|hevc|h26\d|x26\d|avc|xvid|divx|dsnp|nf|amzn|cr|crunchyroll|zigzag|judas|subsplease|horriblesubs|erai-raws|paisa|animok|ember|mkv|mp4|com|net|org|site|detorrents|sitedetorrents)\b|5[ \.]1|7[ \.]1'
    txt = re.sub(tags, '', txt, flags=re.IGNORECASE)
    txt = re.sub(r'\b(\d+(st|nd|rd|th|ª|º))\b', '', txt)
    txt = re.sub(r'\bv\d+\b', '', txt)
    txt = re.sub(r'\s+', ' ', txt).strip()
    return txt

def limpar_nome_obra(txt):
    api_key = os.getenv("api_key_groq")
    txt_clean = re.sub(r'[._]', ' ', txt).strip()

    def final_clean(name):
        n = re.sub(r'(?i)\b(\d+(st|nd|rd|th)\s+season|season\s*\d+|part\s*\d+|cour\s*\d+)\b', '', name)
        n = re.sub(r'(?i)\b\d+(st|nd|rd|th)\b', '', n)
        n = re.sub(r'(?i)\b(season|temporada)\b', '', n)
        return re.sub(r'\s+', ' ', n).strip().title()

    if api_key:
        try:
            url = "https://api.groq.com/openai/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            }
            
            system_prompt = (
                "Sua tarefa é extrair nomes limpos de títulos de arquivos para organização, retornando um JSON estrito: {\"pasta\": \"...\", \"arquivo_base\": \"...\"}.\n\n"
                "Siga estas regras lógicas:\n"
                "1.  **Séries/Animes**: 'pasta' e 'arquivo_base' devem ser o NOME PRINCIPAL da obra, sem número de episódio, resolução ou release. Ex: 'Demon Slayer S03E05 1080p' -> {\"pasta\": \"Demon Slayer\", \"arquivo_base\": \"Demon Slayer\"}.\n"
                "2.  **Filmes de Franquia**: 'pasta' é o NOME DA FRANQUIA. 'arquivo_base' é o NOME COMPLETO do filme. Ex: 'Fast and Furious 7 2015' -> {\"pasta\": \"Fast and Furious\", \"arquivo_base\": \"Fast and Furious 7\"}.\n"
                "3.  **Filmes Únicos/Outros**: 'pasta' e 'arquivo_base' são o mesmo nome limpo do conteúdo.\n\n"
                "Responda APENAS o JSON. SEM markdown."
            )

            payload = {
                "model": "llama-3.1-8b-instant",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Analise: '{txt_clean}'"}
                ],
                "max_tokens": 100,
                "temperature": 0.1
            }
            
            response = requests.post(url, headers=headers, data=json.dumps(payload), timeout=5)
            
            if response.status_code == 200:
                content = response.json()["choices"][0]["message"]["content"]
                match = re.search(r'\{.*\}', content, re.DOTALL)
                if match:
                    res = json.loads(match.group(0))
                    pasta = res.get('pasta', '').strip()
                    arquivo = res.get('arquivo_base', '').strip()
                    if pasta and arquivo:
                        return final_clean(pasta), final_clean(arquivo)
        except Exception:
            pass

    clean = txt.lower()
    clean = re.sub(r'\[.*?\]|\(.*?\)', '', clean)
    clean = re.sub(r'(?i)\bs\d+e\d+\b', '', clean)
    clean = re.sub(r'(?i)\be\d+\b', '', clean)
    
    lixo = r'\b(s\d+|season|temporada|batch|complete|collection|arc|film|movie|dvd|web|bluray|1080p|720p|480p|2160p|4k|x264|x265|h264|hevc|aac|aac20|cr|dl|dual|audio|subs|multi)\b'
    clean = re.sub(lixo, '', clean, flags=re.IGNORECASE)
    
    if ':' in clean: clean = clean.split(':')[0]
    if ' - ' in clean: clean = clean.split(' - ')[0]
    
    clean = re.sub(r'[^\w\s]', '', clean)
    clean = final_clean(clean)
    
    if not clean: clean = "Desconhecido"
    
    return clean, clean

def parse_media_info(filename, torrent_title):
    combined = (torrent_title + " " + filename).lower()
    ext = os.path.splitext(filename)[1].lower()
    
    se_match = re.search(r's(\d{1,2})\s?e(\d{1,4})', combined)
    if se_match:
        return int(se_match.group(1)), int(se_match.group(2)), True, ext, ""

    season = 1
    s_match1 = re.search(r'\b(?:s|season|temporada)\s?(\d{1,2})\b', combined)
    s_match2 = re.search(r'\b(\d{1,2})(?:st|nd|rd|th)\b', torrent_title.lower())
    
    if s_match1:
        season = int(s_match1.group(1))
    elif s_match2:
        season = int(s_match2.group(1))

    e_match = re.search(r'\b(?:e|ep|episode|episodio|episódio|capitulo)\s?\.?\s?(\d{1,4})\b', filename.lower())
    
    episode = None
    if e_match:
        episode = int(e_match.group(1))
    else:
        clean_text = re.sub(r'\[.*?\]|\(.*?\)', '', filename.lower())
        clean_text = re.sub(r'\b(1080p?|720p?|480p?|2160p?|4k|20\d{2}|19\d{2}|x26\d|h26\d|10bit|8bit|[25]\.[01]|v\d|s\d{1,2})\b', '', clean_text)
        nums = re.findall(r'\b(\d{1,4})\b', clean_text)
        if nums:
            for n in reversed(nums):
                val = int(n)
                if val < 1900: 
                    episode = val
                    break

    is_series = bool(re.search(r'\b(s\d+|season|temporada|batch|complete|ep\s?\d+|1st|2nd|3rd|4th|5th)\b', combined))
    if episode is not None:
        is_series = True

    return season, episode, is_series, ext, ""

def extract_display_name(magnet):
    try:
        parsed = urllib.parse.urlparse(magnet)
        query_params = urllib.parse.parse_qs(parsed.query)
        dn = query_params.get('dn', [None])[0]
        if dn:
            return urllib.parse.unquote(dn)
    except:
        pass
    return "Magnet Download"

def baixar_rd(magnet, titulo_torrent):
    headers = {"Authorization": f"Bearer {RD_API_KEY.strip()}"}
    console.print(f"\n[bold yellow]⚡ Processando no Real-Debrid:[/bold yellow] {titulo_torrent}")
    
    try:
        resp = requests.post("https://api.real-debrid.com/rest/1.0/torrents/addMagnet", data={"magnet": magnet}, headers=headers, timeout=10).json()
        torrent_id = resp.get("id")
        if not torrent_id:
            console.print("[dim yellow]Erro ao adicionar magnet no RD. Link indisponível ou API falhou.[/dim yellow]")
            return False
            
        time.sleep(1)
        info = requests.get(f"https://api.real-debrid.com/rest/1.0/torrents/info/{torrent_id}", headers=headers, timeout=10).json()
        
        video_files = [f for f in info.get("files", []) if f["path"].lower().endswith(('.mkv', '.mp4', '.avi', '.webm', '.ts'))]
        if not video_files:
            video_file_ids = "all"
        else:
            video_file_ids = ",".join([str(f["id"]) for f in video_files])
            
        requests.post(f"https://api.real-debrid.com/rest/1.0/torrents/selectFiles/{torrent_id}", data={"files": video_file_ids}, headers=headers, timeout=10)
        
        time.sleep(1.5)
        info = requests.get(f"https://api.real-debrid.com/rest/1.0/torrents/info/{torrent_id}", headers=headers, timeout=10).json()
        
        if info.get("status") != "downloaded":
            console.print("[yellow]O arquivo não está pronto no cache do RD (status downloading).[/yellow]")
            return False
            
        links = info.get("links", [])
        if not links:
            return False
        
        base_root, mode_name = get_base_folder()
        pasta_obra, arquivo_prefixo = limpar_nome_obra(titulo_torrent)
        
        pasta_obra = clean_filename(pasta_obra)
        arquivo_prefixo = clean_filename(arquivo_prefixo)
        
        save_path_root = os.path.join(base_root, pasta_obra)
        os.makedirs(save_path_root, exist_ok=True)
        
        console.print(Panel(f"[bold cyan]⚡ Baixando Direto (HTTP): {pasta_obra}[/bold cyan]\n[dim]{save_path_root}[/dim]", expand=False))
        
        total_arquivos = len(links)
        
        for idx, link in enumerate(links):
            unres = requests.post("https://api.real-debrid.com/rest/1.0/unrestrict/link", data={"link": link}, headers=headers).json()
            dl_url = unres.get("download")
            fname = unres.get("filename", f"video_{idx}.mkv")
            fsize = unres.get("filesize", 0)
            
            if not dl_url: continue
            
            s_file, e_file, is_ep, ext, _ = parse_media_info(fname, titulo_torrent)
            
            s_torrent = 1
            m_t1 = re.search(r'\b(?:s|season|temporada)\s?(\d{1,2})\b', titulo_torrent.lower())
            m_t2 = re.search(r'\b(\d{1,2})(?:st|nd|rd|th)\b', titulo_torrent.lower())
            if m_t1: s_torrent = int(m_t1.group(1))
            elif m_t2: s_torrent = int(m_t2.group(1))
            
            is_series_torrent = bool(re.search(r'\b(s\d+|season|temporada|batch|complete|1st|2nd|3rd|4th|5th)\b', titulo_torrent.lower()))
            
            if is_series_torrent or is_ep:
                s_final = s_file if s_file != 1 else s_torrent
                if e_file is not None:
                    pad = 3 if e_file >= 100 else 2
                    new_name = f"{arquivo_prefixo} S{s_final:02d}E{e_file:0{pad}d}{ext}"
                else:
                    new_name = f"{arquivo_prefixo} S{s_final:02d}{ext}"
                target_dir = os.path.join(save_path_root, f"Season {s_final:02d}")
                os.makedirs(target_dir, exist_ok=True)
                final_path = os.path.join(target_dir, new_name)
            else:
                new_name = f"{arquivo_prefixo}{ext}"
                final_path = os.path.join(save_path_root, new_name)
                
            console.print(f"\n[bold yellow]⬇️  ({idx+1}/{total_arquivos}) (HTTP) {new_name}[/bold yellow]")
            
            try:
                with requests.get(dl_url, stream=True) as r:
                    r.raise_for_status()
                    total_length = int(r.headers.get('content-length', fsize))
                    
                    with open(final_path, 'wb') as f:
                        with Progress(
                            TextColumn("[bold blue]{task.fields[status]}"),
                            BarColumn(bar_width=None),
                            TaskProgressColumn(),
                            DownloadColumn(),
                            TransferSpeedColumn(),
                            console=console
                        ) as prog:
                            task = prog.add_task("dl", total=total_length, status="Baixando via RD...")
                            for chunk in r.iter_content(chunk_size=8192):
                                if chunk:
                                    f.write(chunk)
                                    prog.update(task, advance=len(chunk))
            except Exception as e:
                console.print(f"[red]Erro no download HTTP: {e}[/red]")
                return False
                
            if "ANDROID_ROOT" in os.environ:
                os.system(f'termux-notification --title "Download Concluído" --content "{new_name}"')
                os.system(f'termux-media-scan "{os.path.dirname(final_path)}"')
                
        console.print("[bold green]✅ Arquivo processado via Real-Debrid finalizado![/bold green]")
        return True
    except Exception as e:
        console.print(f"[dim red]Falha na comunicação com RD: {e}[/dim red]")
        return False

def baixar_sequencial(magnet, titulo_torrent):
    if not LT_AVAILABLE:
        console.print("[red]Erro: Libtorrent ausente![/red]")
        return False

    base_root, mode_name = get_base_folder()
    pasta_obra, arquivo_prefixo = limpar_nome_obra(titulo_torrent)
    
    pasta_obra = clean_filename(pasta_obra)
    arquivo_prefixo = clean_filename(arquivo_prefixo)
    
    save_path_root = os.path.join(base_root, pasta_obra)
    os.makedirs(save_path_root, exist_ok=True)

    ses = lt.session({'listen_interfaces': '0.0.0.0:6881'})
    atp = lt.parse_magnet_uri(magnet)
    atp.save_path = save_path_root
    atp.flags |= lt.torrent_flags.sequential_download
    handle = ses.add_torrent(atp)

    with console.status(f"[bold blue]Metadados: {pasta_obra}...[/bold blue]"):
        start = time.time()
        while not handle.status().has_metadata:
            time.sleep(1)
            if time.time() - start > 45: 
                console.print("[red]Timeout ao obter metadados do P2P.[/red]")
                ses.remove_torrent(handle)
                return False

    info = handle.torrent_file()
    
    s_torrent = 1
    m_t1 = re.search(r'\b(?:s|season|temporada)\s?(\d{1,2})\b', titulo_torrent.lower())
    m_t2 = re.search(r'\b(\d{1,2})(?:st|nd|rd|th)\b', titulo_torrent.lower())
    if m_t1: s_torrent = int(m_t1.group(1))
    elif m_t2: s_torrent = int(m_t2.group(1))
    
    is_series_torrent = bool(re.search(r'\b(s\d+|season|temporada|batch|complete|1st|2nd|3rd|4th|5th)\b', titulo_torrent.lower()))

    console.print(Panel(f"[bold cyan]Baixando P2P: {pasta_obra}[/bold cyan]\n[dim]{save_path_root}[/dim]", expand=False))

    video_files = []
    for i in range(info.num_files()):
        fpath = info.files().file_path(i)
        fname = os.path.basename(fpath)
        if not fname.lower().endswith(('.mkv', '.mp4', '.avi', '.webm', '.ts')):
            handle.file_priority(i, 0)
            continue

        s_file, e_file, is_ep, ext, _ = parse_media_info(fname, titulo_torrent)
        
        if is_series_torrent or is_ep:
            s_final = s_file if s_file != 1 else s_torrent
            if e_file is not None:
                pad = 3 if e_file >= 100 else 2
                new_name = f"{arquivo_prefixo} S{s_final:02d}E{e_file:0{pad}d}{ext}"
            else:
                new_name = f"{arquivo_prefixo} S{s_final:02d}{ext}"
            rel_path = os.path.join(f"Season {s_final:02d}", new_name)
        else:
            new_name = f"{arquivo_prefixo}{ext}"
            rel_path = new_name

        handle.rename_file(i, rel_path)
        video_files.append({'index': i, 'name': new_name, 'size': info.files().file_size(i)})
        handle.file_priority(i, 1)
    
    for idx, video in enumerate(video_files):
        v_idx = video['index']
        v_name = video['name']
        v_size = video['size']
        
        handle.file_priority(v_idx, 7)
        
        console.print(f"\n[bold yellow]⬇️  ({idx+1}/{len(video_files)}) {v_name}[/bold yellow]")
        
        with Progress(
            TextColumn("[bold blue]{task.fields[status]}"),
            BarColumn(bar_width=None),
            TaskProgressColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            console=console
        ) as prog:
            task = prog.add_task("download", total=v_size, status="Iniciando P2P...")
            
            alerted_ready = False
            file_done = False
            
            tempo_estagnado = 0
            ultimo_tamanho_baixado = -1
            
            while not file_done:
                st = handle.status()
                file_progresses = handle.file_progress()
                current_got = file_progresses[v_idx] if v_idx < len(file_progresses) else 0
                
                if current_got >= v_size:
                    file_done = True
                
                if not alerted_ready and current_got > 35 * 1024 * 1024:
                    prog.console.print(f"[green]   🎥 PRONTO PARA PLAY[/green]")
                    alerted_ready = True
                    
                if current_got == ultimo_tamanho_baixado and st.num_peers == 0:
                    tempo_estagnado += 1
                else:
                    tempo_estagnado = 0
                    
                ultimo_tamanho_baixado = current_got
                
                if tempo_estagnado > 60:
                    prog.console.print("[red]⚠️ Torrent estagnou sem peers ativos por mais de 60 segundos.[/red]")
                    ses.remove_torrent(handle)
                    return False
                
                prog.update(task, completed=current_got, status=f"Peers: {st.num_peers}")
                time.sleep(1)

        if "ANDROID_ROOT" in os.environ:
            os.system(f'termux-notification --title "Download Concluído" --content "{v_name}"')
            os.system(f'termux-media-scan "{save_path_root}"')
        
        handle.file_priority(v_idx, 1)

    console.print("[bold green]Todos os arquivos P2P foram finalizados![/bold green]")
    ses.remove_torrent(handle)
    return True

def gerenciar_downloads(resultados, index_inicial):
    for i in range(index_inicial, len(resultados)):
        alvo = resultados[i]
        console.print(f"\n[bold magenta]Tentando Opção {i+1}:[/bold magenta] [yellow]{alvo['titulo'][:60]}...[/yellow]")
        
        sucesso = False
        
        if RD_API_KEY:
            sucesso = baixar_rd(alvo['magnet'], alvo['titulo'])
            
        if not sucesso:
            console.print("[dim yellow]Fallback: Tentando baixar localmente via Torrent P2P...[/dim yellow]")
            sucesso = baixar_sequencial(alvo['magnet'], alvo['titulo'])
            
        if sucesso:
            break
        else:
            if i < len(resultados) - 1:
                proximo_titulo = resultados[i+1]['titulo'][:40]
                resp = Prompt.ask(f"\n[red]Download indisponível ou estagnado.[/red]\nDeseja tentar a próxima opção ([dim]{proximo_titulo}...[/dim])?", choices=["s", "n"], default="s")
                if resp.lower() != 's':
                    console.print("[yellow]Operação cancelada pelo usuário.[/yellow]")
                    break
            else:
                console.print("[red]Todas as tentativas se esgotaram. Nenhuma opção conseguiu concluir.[/red]")

def baixar_multiplos_torrents(lista_torrents):
    torrents_p2p = []
    
    for t in lista_torrents:
        if RD_API_KEY:
            sucesso = baixar_rd(t['magnet'], t['titulo'])
            if not sucesso:
                torrents_p2p.append(t)
        else:
            torrents_p2p.append(t)
            
    if not torrents_p2p:
        return

    if not LT_AVAILABLE:
        console.print("[red]Erro: Libtorrent ausente para downloads de fundo![/red]")
        return

    base_root, mode_name = get_base_folder()
    ses = lt.session({'listen_interfaces': '0.0.0.0:6881'})
    arquivos_ativos = []
    
    with console.status("[bold blue]Obtendo metadados dos torrents P2P...[/bold blue]"):
        for t in torrents_p2p:
            pasta_obra, arquivo_prefixo = limpar_nome_obra(t['titulo'])
            pasta_obra = clean_filename(pasta_obra)
            arquivo_prefixo = clean_filename(arquivo_prefixo)
            save_path_root = os.path.join(base_root, pasta_obra)
            os.makedirs(save_path_root, exist_ok=True)
            
            atp = lt.parse_magnet_uri(t['magnet'])
            atp.save_path = save_path_root
            atp.flags |= lt.torrent_flags.sequential_download
            handle = ses.add_torrent(atp)
            t['handle'] = handle
            t['save_path'] = save_path_root
            t['prefixo'] = arquivo_prefixo

        inicio = time.time()
        while True:
            todos_prontos = all(t['handle'].status().has_metadata for t in torrents_p2p)
            if todos_prontos or (time.time() - inicio > 60): break
            time.sleep(1)

    for t in torrents_p2p:
        handle = t['handle']
        if not handle.status().has_metadata: continue
        
        info = handle.torrent_file()
        titulo_torrent = t['titulo']
        arquivo_prefixo = t['prefixo']
        
        s_torrent = 1
        m_t1 = re.search(r'\b(?:s|season|temporada)\s?(\d{1,2})\b', titulo_torrent.lower())
        m_t2 = re.search(r'\b(\d{1,2})(?:st|nd|rd|th)\b', titulo_torrent.lower())
        if m_t1: s_torrent = int(m_t1.group(1))
        elif m_t2: s_torrent = int(m_t2.group(1))

        is_series_torrent = bool(re.search(r'\b(s\d+|season|temporada|batch|complete|1st|2nd|3rd|4th|5th)\b', titulo_torrent.lower()))

        for i in range(info.num_files()):
            fpath = info.files().file_path(i)
            fname = os.path.basename(fpath)
            if not fname.lower().endswith(('.mkv', '.mp4', '.avi', '.webm', '.ts')):
                handle.file_priority(i, 0)
                continue

            s_file, e_file, is_ep, ext, _ = parse_media_info(fname, titulo_torrent)
            
            if is_series_torrent or is_ep:
                s_final = s_file if s_file != 1 else s_torrent
                if e_file is not None:
                    pad = 3 if e_file >= 100 else 2
                    new_name = f"{arquivo_prefixo} S{s_final:02d}E{e_file:0{pad}d}{ext}"
                else:
                    new_name = f"{arquivo_prefixo} S{s_final:02d}{ext}"
                rel_path = os.path.join(f"Season {s_final:02d}", new_name)
            else:
                new_name = f"{arquivo_prefixo}{ext}"
                rel_path = new_name

            handle.rename_file(i, rel_path)
            handle.file_priority(i, 7)
            
            arquivos_ativos.append({
                'handle': handle,
                'index': i,
                'name': new_name,
                'size': info.files().file_size(i),
                'save_path': t['save_path'],
                'alerted': False,
                'done': False
            })

    if not arquivos_ativos: return
    console.print(f"\n[bold magenta]Baixando {len(arquivos_ativos)} arquivo(s) simultaneamente...[/bold magenta]")

    with Progress(
        TextColumn("[bold blue]{task.fields[status]}"),
        BarColumn(bar_width=None),
        TaskProgressColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        console=console
    ) as prog:
        
        for f in arquivos_ativos:
            nome_curto = f['name'][:25] + ".." if len(f['name']) > 25 else f['name']
            f['task_id'] = prog.add_task("dl", total=f['size'], status=nome_curto)

        while True:
            todos_concluidos = True
            for f in arquivos_ativos:
                if f['done']: continue
                
                handle = f['handle']
                v_idx = f['index']
                try:
                    progresso_arquivos = handle.file_progress()
                    current_got = progresso_arquivos[v_idx] if v_idx < len(progresso_arquivos) else 0
                except: current_got = 0

                if current_got < f['size']: todos_concluidos = False
                
                st = handle.status()
                nome_curto = f['name'][:25] + ".." if len(f['name']) > 25 else f['name']
                prog.update(f['task_id'], completed=current_got, status=f"{nome_curto} (Peers: {st.num_peers})")
                
                if not f['alerted'] and current_got > 35 * 1024 * 1024:
                    prog.console.print(f"[green]🎥 PRONTO PARA PLAY: {f['name']}[/green]")
                    f['alerted'] = True
                    
                if current_got >= f['size'] and not f['done']:
                    f['done'] = True
                    if "ANDROID_ROOT" in os.environ:
                        os.system(f'termux-notification --title "Download Concluído" --content "{f["name"]}"')
                        os.system(f'termux-media-scan "{f["save_path"]}"')
                    handle.file_priority(v_idx, 1)
            
            if todos_concluidos: break
            time.sleep(1)
    console.print("[bold green]✅ Todos os downloads simultâneos foram finalizados![/bold green]")

def query_anilist(graphql_query, variables=None):
    if not ANILIST_TOKEN:
        console.print("[red]❌ ANILIST_TOKEN não encontrado! Rode export ANILIST_TOKEN=seu_token[/red]")
        return None
    url = "https://graphql.anilist.co"
    headers = {
        "Authorization": f"Bearer {ANILIST_TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }
    payload = {"query": graphql_query, "variables": variables or {}}
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        if resp.status_code == 200:
            return resp.json().get("data")
        else:
            console.print(f"[red]AniList error {resp.status_code}: {resp.text[:200]}[/red]")
            return None
    except Exception as e:
        console.print(f"[red]Erro na API AniList: {e}[/red]")
        return None

def buscar_titulo_anilist(query_input):
    match = re.search(r'anilist\.co/anime/(\d+)', query_input)
    if not match: return None, None
    
    anime_id = int(match.group(1))
    extra_text = query_input.replace(match.group(0), "").strip()
    
    _, s_num, e_num = parse_nome_busca(extra_text) if extra_text else (None, None, None)
    
    query = """
    query ($id: Int) {
      Media(id: $id, type: ANIME) {
        title {
          romaji
          english
        }
        episodes
        status
        nextAiringEpisode {
          episode
        }
      }
    }
    """
    data = query_anilist(query, {"id": anime_id})
    if data and data.get("Media"):
        media = data["Media"]
        romaji = media["title"].get("romaji")
        english = media["title"].get("english")
        total_eps = media.get("episodes") or 0
        status = media.get("status")
        nae = media.get("nextAiringEpisode")
        
        if e_num is None:
            if status == "RELEASING" and nae:
                e_num = max(1, nae["episode"] - 1)
            elif status == "NOT_YET_RELEASED":
                e_num = 1
        
        def format_title(t):
            if not t: return None
            s_match = re.search(r'(?i)(?:season\s*(\d+)|(\d+)(?:st|nd|rd|th)\s*season|s(\d+))', t)
            s_from_title = None
            if s_match:
                for g in s_match.groups():
                    if g:
                        s_from_title = int(g)
                        break
            
            clean_title = re.sub(r'(?i)[:\-]?\s*(\d+(st|nd|rd|th)\s+season|season\s*\d+|part\s*\d+|cour\s*\d+).*$', '', t).strip()
            clean_title = re.sub(r'(?i)\s+season$', '', clean_title).strip() 
            
            final_s = s_num if s_num is not None else (s_from_title if s_from_title else 1)
            
            if e_num is not None:
                pad = 3 if total_eps >= 100 or e_num >= 100 else 2
                return f"{clean_title} S{final_s:02d}E{e_num:0{pad}d}"
            elif s_num is not None or s_from_title is not None:
                if final_s == 1 and s_num is None:
                    return f"{clean_title} batch"
                return f"{clean_title} S{final_s:02d} batch"
            else:
                return f"{clean_title} batch"

        q_romaji = format_title(romaji)
        q_english = format_title(english) if english and english != romaji else None
        
        return q_romaji, q_english
    return None, None

def auto_buscar_anilist(search_term, s_num, e_num):
    search_query = search_term
    if s_num is not None and s_num > 1:
        search_query = f"{search_term} Season {s_num}"

    query = """
    query ($search: String) {
      Page(page: 1, perPage: 1) {
        media(search: $search, type: ANIME, sort: SEARCH_MATCH) {
          title {
            romaji
            english
          }
          episodes
          status
          nextAiringEpisode {
            episode
          }
        }
      }
    }
    """
    data = query_anilist(query, {"search": search_query})
    
    if not (data and data.get("Page") and data["Page"].get("media")) and search_query != search_term:
        data = query_anilist(query, {"search": search_term})

    if data and data.get("Page") and data["Page"].get("media"):
        media = data["Page"]["media"][0]
        romaji = media["title"].get("romaji")
        english = media["title"].get("english")
        total_eps = media.get("episodes") or 0
        status = media.get("status")
        nae = media.get("nextAiringEpisode")
        
        if e_num is None:
            if status == "RELEASING" and nae:
                e_num = max(1, nae["episode"] - 1)
            elif status == "NOT_YET_RELEASED":
                e_num = 1
        
        def format_title(t):
            if not t: return None
            s_match = re.search(r'(?i)(?:season\s*(\d+)|(\d+)(?:st|nd|rd|th)\s*season|s(\d+))', t)
            s_from_title = None
            if s_match:
                for g in s_match.groups():
                    if g:
                        s_from_title = int(g)
                        break
            
            clean_title = re.sub(r'(?i)[:\-]?\s*(\d+(st|nd|rd|th)\s+season|season\s*\d+|part\s*\d+|cour\s*\d+).*$', '', t).strip()
            clean_title = re.sub(r'(?i)\s+season$', '', clean_title).strip() 
            
            final_s = s_num if s_num is not None else (s_from_title if s_from_title else 1)
            
            if e_num is not None:
                pad = 3 if total_eps >= 100 or e_num >= 100 else 2
                return f"{clean_title} S{final_s:02d}E{e_num:0{pad}d}"
            elif s_num is not None or s_from_title is not None:
                if final_s == 1 and s_num is None:
                    return f"{clean_title} batch"
                return f"{clean_title} S{final_s:02d} batch"
            else:
                return f"{clean_title} batch"

        q_romaji = format_title(romaji)
        q_english = format_title(english) if english and english != romaji else None
        return q_romaji, q_english
        
    return None, None

def carregar_historico():
    try:
        if os.path.exists(MONITOR_FILE):
            with open(MONITOR_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except: pass
    return {}

def salvar_historico(historico):
    try:
        os.makedirs(os.path.dirname(MONITOR_FILE), exist_ok=True)
        with open(MONITOR_FILE, "w", encoding="utf-8") as f:
            json.dump(historico, f, indent=2)
    except: pass

def fetch_anilist_data():
    if not ANILIST_TOKEN:
        console.print("[bold red]❌ ANILIST_TOKEN não encontrado![/bold red]")
        return None, None
    
    console.print(f"[bold yellow]🔑 Token carregado: {ANILIST_TOKEN[:15]}...[/bold yellow]")
        
    viewer_query = """query { Viewer { name } }"""
    viewer_data = query_anilist(viewer_query)
    if not viewer_data or not viewer_data.get("Viewer"):
        return None, None
    
    user_name = viewer_data["Viewer"]["name"]
    console.print(f"[bold green]✅ Conectado como: {user_name}[/bold green]")
    
    list_query = """
    query ($userName: String) {
      MediaListCollection(userName: $userName, type: ANIME, status: CURRENT) {
        lists {
          entries {
            progress
            media {
              id
              title { userPreferred romaji }
              nextAiringEpisode { episode airingAt }
              episodes
              status
            }
          }
        }
      }
    }
    """
    return query_anilist(list_query, {"userName": user_name}), user_name

def checar_notificacao_diaria(data):
    if not data or "ANDROID_ROOT" not in os.environ:
        return
        
    history = carregar_historico()
    hoje_str = datetime.date.today().strftime("%Y-%m-%d")
    ultimo_aviso = history.get("ultimo_aviso_diario", "")
    
    if ultimo_aviso == hoje_str or datetime.datetime.now().hour < 7:
        return

    lancamentos_hoje = []
    data_atual = datetime.date.today()
    
    for lst in data["MediaListCollection"]["lists"]:
        for entry in lst.get("entries", []):
            media = entry["media"]
            nae = media.get("nextAiringEpisode")
            if nae:
                data_lancamento = datetime.datetime.fromtimestamp(nae["airingAt"]).date()
                if data_lancamento == data_atual:
                    titulo = media["title"]["userPreferred"] or media["title"]["romaji"]
                    lancamentos_hoje.append(f"• EP{nae['episode']} - {titulo[:35]}")
    
    if lancamentos_hoje:
        msg = "Hoje teremos episódios novos de:\n\n" + "\n".join(lancamentos_hoje) + "\n\nFique de olho para não perder!"
        subprocess.run(["termux-notification", "--title", "📅 Lançamentos de Hoje!", "--content", msg])
    
    history["ultimo_aviso_diario"] = hoje_str
    salvar_historico(history)

def get_lancamentos_focados(data):
    if not data or not data.get("MediaListCollection"):
        return []
    
    history = carregar_historico()
    ready = []
    now = time.time()
    
    for lst in data["MediaListCollection"]["lists"]:
        for entry in lst.get("entries", []):
            media = entry["media"]
            if media.get("status") == "FINISHED": continue
            
            media_id = str(media["id"])
            nae = media.get("nextAiringEpisode")
            
            if nae:
                ep_futuro = nae["episode"]
                airing_at = nae["airingAt"]
                
                if airing_at <= now + 1800:
                    ep_alvo = ep_futuro
                else:
                    ep_alvo = ep_futuro - 1
                
                if ep_alvo > 0 and history.get(media_id, 0) < ep_alvo:
                    ready.append({
                        "title": media["title"]["userPreferred"] or media["title"]["romaji"],
                        "episode": ep_alvo,
                        "media_id": media_id
                    })
    return ready

def _get_today_episode_info(media):
    nae = media.get("nextAiringEpisode")
    if not nae: return None, None
    airing_at = nae["airingAt"]
    ep = nae["episode"]
    now = time.time()
    if abs(now - airing_at) <= 86400: return ep, airing_at
    prev_airing_at = airing_at - 604800
    if 0 <= (now - prev_airing_at) <= 86400: return ep - 1, prev_airing_at
    return None, None

def mostrar_lista_watching(data, agendamento=None):
    if not data or not data.get("MediaListCollection"): return
    agendamento = agendamento or {}
    now = time.time()
    history = carregar_historico()
    dias = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
    
    console.print(Panel(
        Align.center("[bold cyan]📺 Seus Animes em Andamento (CURRENT)[/bold cyan]"),
        style="cyan", box=box.ROUNDED, expand=True, padding=(0, 2)
    ))
    
    for lst in data["MediaListCollection"]["lists"]:
        for entry in lst.get("entries", []):
            media = entry["media"]
            if media.get("status") == "FINISHED": continue
            
            media_id = str(media["id"])
            progress = entry.get("progress") or 0
            nae = media.get("nextAiringEpisode")
            total_eps = media.get("episodes") or "?"
            titulo = media["title"]["userPreferred"] or media["title"]["romaji"]
            titulo_short = (titulo[:35] + "..") if len(titulo) > 35 else titulo
            
            ultimo_proc = history.get(media_id, progress)
            ep_hoje, ts_hoje = _get_today_episode_info(media)
            
            if ep_hoje and ultimo_proc < ep_hoje and now >= ts_hoje:
                status_ep = f"[bold green]🚀 EP {ep_hoje} LANÇOU HOJE![/bold green]"
                ep_disponivel = ep_hoje
            elif nae:
                dt_obj = datetime.datetime.fromtimestamp(nae["airingAt"])
                status_ep = f"[magenta]Prox: EP {nae['episode']} • {dias[dt_obj.weekday()]} {dt_obj.strftime('%d/%m')} às {dt_obj.strftime('%H:%M')}[/magenta]"
                ep_disponivel = nae['episode'] if now >= nae['airingAt'] else nae['episode'] - 1
            else:
                status_ep = "[dim]Em lançamento (Sem data)[/dim]"
                ep_disponivel = progress

            progresso_str = f"[yellow]{ultimo_proc}/{ep_disponivel}/{total_eps}[/yellow]"
            
            ts_next = agendamento.get(media_id)
            if ts_next:
                if ts_next <= now + 10: 
                    info_consulta = "🔍 [bold green]Verificando agora...[/bold green]"
                else:
                    dt_c = datetime.datetime.fromtimestamp(ts_next)
                    info_consulta = f"🗓️ [dim]Próxima consulta: {dt_c.strftime('%d/%m')} às {dt_c.strftime('%H:%M')}[/dim]"
            else:
                info_consulta = "[dim]—[/dim]"

            card_content = (
                f"[bold white]{titulo_short}[/bold white]\n"
                f"Prog: {progresso_str}  |  {status_ep}\n"
                f"{info_consulta}"
            )
            
            console.print(Panel(Align.center(card_content), box=box.ROUNDED, padding=(0, 1), style="dim", expand=True))

def monitor_anilist():
    last_anilist_sync = 0
    anilist_data_cache = None
    agendamento_buscas = {} 
    
    while True:
        os.system('cls' if os.name == 'nt' else 'clear')
        console.print(Panel(Align.center("[bold magenta]🚀 MONITORAMENTO ANILIST & NYAA[/bold magenta]"), expand=True))
        current_time = time.time()
        history = carregar_historico()
        
        if current_time - last_anilist_sync >= 1800 or not anilist_data_cache:
            novo_dado, user = fetch_anilist_data()
            if novo_dado:
                anilist_data_cache = novo_dado
                last_anilist_sync = current_time
                checar_notificacao_diaria(anilist_data_cache)
                
                for lst in anilist_data_cache["MediaListCollection"]["lists"]:
                    for entry in lst.get("entries", []):
                        media = entry["media"]
                        mid = str(media["id"])
                        if media.get("status") == "FINISHED": continue
                        
                        up = history.get(mid, entry.get("progress", 0))
                        ep_hoje, ts_hoje = _get_today_episode_info(media)

                        if ep_hoje and ep_hoje > up:
                            agendamento_buscas[mid] = max(current_time, ts_hoje + 300)
                        elif media.get("nextAiringEpisode"):
                            agendamento_buscas[mid] = media["nextAiringEpisode"]["airingAt"] + 300

        mostrar_lista_watching(anilist_data_cache, agendamento_buscas)

        if anilist_data_cache:
            eps_para_verificar = []
            ids_check = [m for m, t in agendamento_buscas.items() if current_time >= t]
            
            if ids_check:
                for lst in anilist_data_cache["MediaListCollection"]["lists"]:
                    for entry in lst.get("entries", []):
                        media = entry["media"]
                        mid = str(media["id"])
                        if mid in ids_check:
                            up = history.get(mid, entry.get("progress", 0))
                            ep_hoje, ts_hoje = _get_today_episode_info(media)
                            if ep_hoje and ep_hoje > up and current_time >= ts_hoje:
                                eps_para_verificar.append({"title": media["title"]["userPreferred"] or media["title"]["romaji"], "episode": ep_hoje, "media_id": mid})

            if eps_para_verificar:
                encontrados = []
                for item in eps_para_verificar:
                    ep_alvo = item['episode']
                    titulo_q = f"{item['title']} {ep_alvo:02d}"
                    res = buscar_nyaa(titulo_q, analisar_intencao(titulo_q))
                    
                    if not res:
                        titulo_q_alt = f"{item['title']} {ep_alvo}"
                        res = buscar_nyaa(titulo_q_alt, analisar_intencao(titulo_q_alt))
                        
                    melhor = None
                    if res:
                        if RD_API_KEY:
                            res = verificar_cache_rd(res)
                            
                        for t in res:
                            _, t_ep, _, _, _ = parse_media_info(t['titulo'], t['titulo'])
                            
                            ep_valido = False
                            if t_ep == ep_alvo:
                                ep_valido = True
                            else:
                                pad_ep = f"{ep_alvo:02d}"
                                if re.search(fr'\b(?:E|ep|episode|-)\s*0?{ep_alvo}\b', t['titulo'], re.IGNORECASE) or \
                                   re.search(fr'\s-\s{pad_ep}\s', t['titulo']):
                                    ep_valido = True
                                    
                            if re.search(r'\b(batch|complete|completo)\b', t['titulo'], re.IGNORECASE):
                                ep_valido = False
                                
                            if ep_valido and t['score'] >= 75 and (t['seeds'] > 0 or t.get('rd_cached')):
                                melhor = t
                                break

                    if melhor:
                        encontrados.append((item, melhor))
                    
                    if not any(e[0]['media_id'] == item['media_id'] for e in encontrados):
                        agendamento_buscas[item['media_id']] = current_time + 900
                
                if encontrados:
                    if "ANDROID_ROOT" in os.environ:
                        msg = "\n".join([f"• {i['title']} - EP{i['episode']}" for i, _ in encontrados])
                        subprocess.run(["termux-notification", "--title", "🔥 Lançamento no Nyaa!", "--content", msg])

                    console.print(f"\n[bold green]🎉 {len(encontrados)} LANÇAMENTO(S) ENCONTRADO(S):[/bold green]")
                    for idx, (item, torrent) in enumerate(encontrados, 1):
                        rd_tag = " [bold yellow]⚡ RD CACHED[/bold yellow]" if torrent.get('rd_cached') else ""
                        console.print(f"[bold blue][{idx}][/bold blue] [white]{item['title']} EP{item['episode']}[/white]{rd_tag}")
                        console.print(f"   ↳ [yellow]{torrent['titulo']}[/yellow] | Seeds: [green]{torrent['seeds']}[/green]")
                    
                    console.print("\n[bold]Opção ([T]udo, [N]enhum, [I]gnorar, [ID]):[/bold]")
                    try: resp = Prompt.ask("Escolha").strip().upper()
                    except: resp = "N"

                    torrents_dl = []
                    if resp == "T":
                        for i, t in encontrados:
                            torrents_dl.append({'magnet': t['magnet'], 'titulo': t['titulo']})
                            history[i['media_id']] = i['episode']
                            agendamento_buscas.pop(i['media_id'], None)
                    elif resp == "I":
                        for i, t in encontrados: 
                            history[i['media_id']] = i['episode']
                            agendamento_buscas.pop(i['media_id'], None)
                    elif resp.isdigit() or "," in resp:
                        idxs = [int(x.strip())-1 for x in resp.split(",") if x.strip().isdigit()]
                        for idx in idxs:
                            if 0 <= idx < len(encontrados):
                                i, t = encontrados[idx]
                                torrents_dl.append({'magnet': t['magnet'], 'titulo': t['titulo']})
                                history[i['media_id']] = i['episode']
                                agendamento_buscas.pop(i['media_id'], None)
                    
                    salvar_historico(history)
                    if torrents_dl:
                        baixar_multiplos_torrents(torrents_dl)
                        last_anilist_sync = 0
                        continue

        time.sleep(60)

def parse_nome_busca(nome_input):
    if not nome_input:
        return "", None, None
        
    m_se = re.search(r'(?i)\b(?:s|season|temporada)?\s*(\d+)\s*(?:e|ep|episode)\s*(\d+)\b', nome_input)
    if m_se:
        return nome_input[:m_se.start()].strip(), int(m_se.group(1)), int(m_se.group(2))
        
    m_s = re.search(r'(?i)\b(?:s|season|temporada)\s*(\d+)\b$', nome_input)
    if m_s:
        return nome_input[:m_s.start()].strip(), int(m_s.group(1)), None
        
    m_e = re.search(r'(?i)\b(?:e|ep|episode)?\s*(\d+)\b$', nome_input)
    if m_e:
        return nome_input[:m_e.start()].strip(), None, int(m_e.group(1))
        
    return nome_input.strip(), None, None

def main():
    os.system('cls' if os.name == 'nt' else 'clear')
    args = sys.argv[1:]
    if "--monitor" in args:
        monitor_anilist()
        return
    global USE_NYAA_PATH
    args = sys.argv[1:]
    nome_parts = []
    for arg in args:
        if arg == "--nyaa": USE_NYAA_PATH = True
        else: nome_parts.append(arg)
    nome = " ".join(nome_parts)
    path, mode = get_base_folder()
    fontes = "[bright_white]Nyaa[/bright_white], [magenta]Sukebei[/magenta], [bright_red]1337x[/bright_red], [green]TPB[/green], [blue]BitSearch[/blue], [yellow]SolidTorrents[/yellow]"
    
    rd_status = "[bold yellow]Ativado ⚡[/bold yellow]" if RD_API_KEY else "[dim]Desativado[/dim]"
    
    console.print(Panel(f"[bold cyan]UNIVERSAL TORRENT SEARCHER[/bold cyan]\n{mode}\n[small]Fontes suportadas: {fontes}[/small]\nReal-Debrid: {rd_status}", expand=False))
    
    if not nome: 
        nome = console.input("[bold yellow]Obra, Link Magnet ou Nome para Busca: [/bold yellow]")
        
    nome_eng = None
    if "anilist.co/anime/" in nome:
        console.print("\n[cyan]🔍 Extraindo dados no AniList...[/cyan]")
        titulo_romaji, titulo_english = buscar_titulo_anilist(nome)
        if titulo_romaji:
            console.print(f"[bold green]Termo de busca gerado:[/bold green] {titulo_romaji}\n")
            nome = titulo_romaji
            nome_eng = titulo_english
        else:
            console.print("[red]Falha ao obter dados do AniList. Buscando pelo texto fornecido...[/red]\n")
            
    elif nome.strip().startswith("magnet:?"):
        titulo_torrent = extract_display_name(nome)
        gerenciar_downloads([{'magnet': nome, 'titulo': titulo_torrent, 'rd_cached': False}], 0)
        return
        
    else:
        clean_nome, s_num, e_num = parse_nome_busca(nome)
        console.print(f"\n[cyan]🔍 Consultando AniList para a entrada: '{clean_nome}'...[/cyan]")
        
        t_romaji, t_english = auto_buscar_anilist(clean_nome, s_num, e_num)
        if t_romaji:
            console.print(f"[bold green]Buscando por:[/bold green] {t_romaji}\n")
            nome = t_romaji
            nome_eng = t_english
        else:
            console.print("[yellow]Não encontrado no AniList. Buscando outras fontes.[/yellow]\n")
            
    with console.status("[green]Buscando..."): resultados = buscar_universal(nome, nome_eng)
    
    if not resultados:
        console.print("[red]Nada encontrado.[/red]")
        return
        
    table = Table(title=f"Resultados para: {nome}", show_header=True, header_style="bold magenta", expand=True, box=box.ROUNDED)
    table.add_column("Fonte", justify="center", ratio=1)
    table.add_column("Título (Resumo)", ratio=3)
    table.add_column("Sub%", justify="center", ratio=1)
    table.add_column("Aud%", justify="center", ratio=1)
    
    for res in resultados[:5]:
        t = (res['titulo'][:40] + '..') if len(res['titulo']) > 40 else res['titulo']
        sc = "green" if res['sub'] > 70 else "yellow" if res['sub'] > 30 else "red"
        ac = "green" if res['audio'] > 70 else "yellow" if res['audio'] > 30 else "red"
        
        fonte_display = f"[cyan]{res.get('source', 'N/A')}[/cyan]"
        if res.get('rd_cached'):
            fonte_display += " [bold yellow]⚡ RD[/bold yellow]"
            
        table.add_row(fonte_display, t, f"[{sc}]{res['sub']}%[/{sc}]", f"[{ac}]{res['audio']}%[/{ac}]")
        
    console.print(table)
    
    melhor = resultados[0]
    fonte_melhor = f"[cyan]{melhor.get('source', 'N/A')}[/cyan]"
    if melhor.get('rd_cached'):
        fonte_melhor += " [bold yellow]⚡ (RD CACHED)[/bold yellow]"
        
    console.print(f"\n[bold cyan]🏆 MELHOR:[/bold cyan] ({fonte_melhor}) [yellow]{melhor['titulo']}[/yellow]")
    print(melhor['magnet'])
    console.print(f"[bold green]Peers (Seeds): {melhor.get('seeds', 0)}[/bold green]")
    console.print("\n[bold]O que deseja fazer?[/bold]")
    
    btn = "Baixar p/ Nyaa" if USE_NYAA_PATH else "Baixar (Fila Inteligente)"
    console.print(f"[1] [bold green]{btn}[/bold green]\n[2] Listar outros resultados (Top 15)\n[3] Sair")
    opt = Prompt.ask("Opção", choices=["1","2","3"], default="1")
    
    start_idx = -1
    if opt == "1": start_idx = 0
    elif opt == "2":
        console.print("\n[bold magenta]OUTROS RESULTADOS:[/bold magenta]")
        for i, r in enumerate(resultados[1:16], 2):
            rd_mark = " [bold yellow]⚡ (RD CACHED)[/bold yellow]" if r.get('rd_cached') else ""
            console.print(f"\n[{i}] ([cyan]{r.get('source', 'N/A')}[/cyan]){rd_mark} [yellow]{r['titulo']}[/yellow]")
            print(r['magnet'])
            sc = "green" if r['sub'] > 70 else "red"
            ac = "green" if r['audio'] > 70 else "red"
            cor_p = "green" if r.get('seeds',0) > 10 else "yellow" if r.get('seeds',0) > 0 else "red"
            console.print(f"   ↳ Legenda: [{sc}]{r['sub']}%[/{sc}] | Áudio: [{ac}]{r['audio']}%[/{ac}] | [bold {cor_p}]Peers: {r.get('seeds', 0)}[/bold {cor_p}]")
        try:
            idx = int(Prompt.ask("\nNúmero da opção desejada", default="0"))
            if 1 <= idx <= len(resultados): start_idx = idx - 1
        except: pass
        
    if start_idx != -1: 
        gerenciar_downloads(resultados, start_idx)

if __name__ == "__main__":
    main()