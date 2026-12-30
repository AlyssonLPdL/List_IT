#!/usr/bin/env python3
"""
cli.py — CLI interativo com suporte a banco de espera, criação interativa de linhas,
verificação da API AniList e migração.
"""

import os
import shlex
import sys
import time
import threading
import unicodedata
import random
import json
from openpyxl import Workbook
from openpyxl.styles import PatternFill
import re

try:
    import requests
except Exception:
    print("Dependência 'requests' não encontrada. Instale com: pip install requests")
    sys.exit(1)

try:
    import colorama
    colorama.init(autoreset=True)
except Exception:
    colorama = None

def strip_ansi(text):
    """Remove códigos ANSI de uma string, inclusive sequências literais como [1;92m."""
    if not isinstance(text, str):
        return ""

    text = re.sub(r'\x1b\[[0-9;]*m', '', text)
    text = re.sub(r'\[(?:[0-9]{1,2}(?:;[0-9]{1,2})*)m', '', text)
    return text

ANSI_COLORS = {
    "black": "30",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "blue": "34",
    "magenta": "35",
    "cyan": "36",
    "white": "37",
    "bright_black": "90",
    "bright_red": "91",
    "bright_green": "92",
    "bright_yellow": "93",
    "bright_blue": "94",
    "bright_magenta": "95",
    "bright_cyan": "96",
    "bright_white": "97"
}

ANSI_STYLES = {
    "bright": "1",
    "dim": "2",
    "normal": "22"
}


def supports_color():
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def color_text(text, color=None, style=None):
    sanitized_text = strip_ansi(str(text))
    if not color or not supports_color():
        return sanitized_text
    codes = []
    if style and style in ANSI_STYLES:
        codes.append(ANSI_STYLES[style])
    if color in ANSI_COLORS:
        codes.append(ANSI_COLORS[color])
    if not codes:
        return sanitized_text
    return f"\033[{';'.join(codes)}m{sanitized_text}\033[0m"


def colored_prompt(text, color="green", style="bright"):
    return color_text(text, color=color, style=style)


def print_info(text, speed=0.0):
    typewriter_print(f"ℹ️  {text}", speed=speed, color="bright_blue", style="bright")


def print_success(text, speed=0.0):
    typewriter_print(f"✅ {text}", speed=speed, color="bright_green", style="bright")


def print_warning(text, speed=0.0):
    typewriter_print(f"⚠️  {text}", speed=speed, color="bright_yellow", style="bright")


def print_error(text, speed=0.0):
    typewriter_print(f"❌ {text}", speed=speed, color="bright_red", style="bright")


API_BASE = os.environ.get("API_BASE", "http://localhost:5000")

def api_request(method, path_or_url, **kwargs):
    """Chama a API local do List-IT (com auth opcional, igual ao web).

    Não usar para a AniList: a senha do List-IT nunca vai para fora.
    """
    url = path_or_url
    if not str(url).startswith(("http://", "https://")):
        url = f"{API_BASE.rstrip('/')}/{str(url).lstrip('/')}"
    password = os.environ.get("LIST_IT_PASSWORD")
    if password and "auth" not in kwargs:
        kwargs["auth"] = (os.environ.get("LIST_IT_USERNAME", "admin"), password)
    return requests.request(method, url, **kwargs)

def api_json(method, path, **kwargs):
    """api_request devolvendo (dados, erro) no padrão dos fetch_*."""
    try:
        r = api_request(method, path, **kwargs)
        if r.status_code >= 400:
            try:
                data = r.json()
                msg = data.get("error") or data.get("erro") or data.get("message") or r.text
            except Exception:
                msg = r.text
            return None, f"Erro {r.status_code}: {msg}"
        try:
            return r.json(), None
        except Exception:
            return {}, None
    except requests.exceptions.ConnectionError:
        return None, f"Erro de rede: não foi possível conectar ao servidor em {API_BASE}."
    except Exception as e:
        return None, f"Erro de rede: {e}"
PROMPT_MAIN = color_text("┌─[menu]─", **{"color": "bright_cyan", "style": "bright"}) + color_text("$ ", **{"color": "bright_yellow", "style": "bright"})

OPINIAO_PRIORIDADES = {
    "Favorito": 0,
    "Muito Bom": 1,
    "Recomendo": 2,
    "Bom": 3,
    "Mediano": 4,
    "Ruim": 5,
    "Horrível": 6,
    "Horrivel": 6,
    "Não Vi": 7,
    "Nao Vi": 7
}

# ==================== ESTILOS DE COR ====================
STYLE = {
    "header": {"color": "bright_cyan", "style": "bright"},
    "command": {"color": "bright_yellow", "style": "bright"},
    "arg": {"color": "bright_green", "style": "bright"},
    "number": {"color": "bright_magenta", "style": "bright"},
    "error": {"color": "bright_red", "style": "bright"},
    "success": {"color": "bright_green", "style": "bright"},
    "info": {"color": "bright_blue", "style": "bright"},
    "warning": {"color": "bright_magenta", "style": "bright"},
    "dim": {"color": "white", "style": "dim"},
    "highlight": {"color": "bright_yellow", "style": "bright"},
}

# -------------------------
# Utilitários visuais/UX
# -------------------------
def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")

def spinner_worker(text, stop_event):
    symbols = ["⠋","⠙","⠹","⠸","⠼","⠴","⠦","⠧","⠇","⠏"]
    i = 0
    while not stop_event.is_set():
        sys.stdout.write(color_text(f"\r⏳ {text} ", color="bright_cyan", style="bright") + color_text(symbols[i % len(symbols)], color="bright_yellow", style="bright"))
        sys.stdout.flush()
        time.sleep(0.12)
        i += 1
    sys.stdout.write("\r" + " " * (len(text) + 10) + "\r")
    sys.stdout.flush()

def with_minimum_spinner(fn, text="Processando", min_seconds=0.5, *args, **kwargs):
    stop_event = threading.Event()
    t = threading.Thread(target=spinner_worker, args=(text, stop_event), daemon=True)
    start = time.time()
    t.start()
    try:
        result = fn(*args, **kwargs)
    finally:
        elapsed = time.time() - start
        remaining = max(0, min_seconds - elapsed)
        if remaining > 0:
            time.sleep(remaining)
        stop_event.set()
        t.join()
    return result

def typewriter_print(text, speed=0.002, color=None, style=None):
    text = color_text(text, color=color, style=style)
    for ch in str(text):
        sys.stdout.write(ch)
        sys.stdout.flush()
        time.sleep(speed)
    sys.stdout.write("\n")
    sys.stdout.flush()

def fancy_header(lines, color="bright_cyan", border_char="═"):
    clear_screen()
    width = 80
    top = "╔" + border_char * (width - 2) + "╗"
    bottom = "╚" + border_char * (width - 2) + "╝"
    print(color_text(top, color=color, style="bright"))
    for ln in lines:
        ln_str = str(ln)
        if len(ln_str) > width - 4:
            ln_str = ln_str[:width - 7] + "..."
        padded = f"║ {ln_str.center(width - 4)} ║"
        print(color_text(padded, color=color, style="bright"))
    print(color_text(bottom, color=color, style="bright"))

# -------------------------
# Helpers: normalização
# -------------------------
def _strip_accents(s: str) -> str:
    if not isinstance(s, str):
        return ""
    nk = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in nk if not unicodedata.combining(ch))

def _norm(s: str) -> str:
    if not isinstance(s, str):
        return ""
    return _strip_accents(s).lower().strip()

def _norm_command_name(s: str) -> str:
    if not isinstance(s, str):
        return ""
    return _norm(s.replace("_", " ").replace("-", " "))

def search_items(itens, termo):
    termo_norm = _norm(termo)
    resultados = []
    for it in itens:
        if not isinstance(it, dict):
            continue
        nome = it.get("nome") or it.get("name") or ""
        alias = it.get("alias") or ""
        sinonimos = it.get("sinonimos") or []
        if isinstance(sinonimos, str):
            sinonimos = [sinonimos]
        if (termo_norm in _norm(nome) or termo_norm in _norm(alias)
                or any(termo_norm in _norm(str(s)) for s in sinonimos)):
            resultados.append(it)
    return resultados


def enrich_created_line_from_anilist(line_id, nome, content_type, is_waiting=False):
    """Enriquece uma linha recém-criada com imagem, sinopse e sinônimos do AniList."""
    if is_waiting:
        return True, None

    media_type = "anime" if str(content_type).casefold() in ["anime", "filme"] else "manga"
    try:
        image_resp = api_request(
            "GET", "/search_image",
            params={"q": nome, "type": media_type},
            timeout=10,
        )
        if image_resp.ok:
            image_url = image_resp.json().get("image_url")
            if image_url:
                api_request(
                    "PUT", f"/linhas/{line_id}/imagem",
                    json={"imagem_url": image_url},
                    timeout=8,
                )

        details_resp = api_request(
            "GET", "/search_details",
            params={"q": nome, "type": media_type},
            timeout=10,
        )
        if details_resp.ok:
            details = details_resp.json()
            sinopse = details.get("sinopse")
            sinonimos = details.get("sinonimos")
            if sinopse is not None and sinonimos is not None:
                api_request(
                    "PUT", f"/linhas/{line_id}/details",
                    json={"sinopse": sinopse, "sinonimos": sinonimos},
                    timeout=8,
                )
        return True, None
    except Exception as e:
        return False, str(e)


def _split_tags_field(tags_field):
    if not isinstance(tags_field, str):
        return []
    parts = [p.strip() for p in tags_field.split(",") if p.strip()]
    return [(_norm(p), p) for p in parts]

def tags_contains(item, tag_check):
    if not isinstance(item, dict):
        return False
    tags_field = item.get("tags") or ""
    norm_tag_check = _norm(tag_check)
    for norm, orig in _split_tags_field(tags_field):
        if norm == norm_tag_check:
            return True
    return False

# ============================================================
# SISTEMA DE TAGS LOCAL (do tagsSystem.js)

TAG_CATEGORIES = {
    "Romance": [
        "Romance", "Beijo", "Namoro", "Casamento", "Noivado",
        "Romance do bom", "Fez Filho(s)", "Gravidez"
    ],
    "Ação": [
        "Ação", "Poder", "Aventura", "Overpower", "Dungeon", "Mecha", "Demônio", "Monstros"
    ],
    "Fantasia": [
        "Magia", "Fantasia", "Sobrenatural", "Deuses", "Reencarnar", "Kemonomimi", "Medieval", "Goat", "Isekai", "MC Vilão"
    ],
    "Emocional": [
        "Drama", "Tristeza", "Vergonhoso", "Fofo"
    ],
    "Slice of Life": [
        "Slice of Life", "Vida Escolar", "Dormitorios", "Morar Juntos"
    ],
    "Tematico": [
        "Esporte", "Musical", "Terror", "Gore", "Comédia", "SciFi", "VR/Jogo", "System"
    ],
    "Gênero": [
        "Shounen", "Shoujo-ai", "Mahou Shoujo", "Yuri", "Gender bender"
    ],
    "Adulto": [
        "Ecchi", "Nudez", "Sexo", "Incesto", "NTR", "Harem", "Censurado", "Hentai"
    ],
}


def get_all_tags_flat():
    """Retorna todas as tags em uma lista plana."""
    tags = []
    for category_tags in TAG_CATEGORIES.values():
        tags.extend(category_tags)
    return tags


def print_tags_table(tags, cols=3):
    """Exibe tags em 3 colunas com numeração colorida."""
    if not tags:
        print(color_text("Nenhuma tag encontrada.", **STYLE["dim"]))
        return
    
    sorted_tags = sorted(tags)
    rows = (len(sorted_tags) + cols - 1) // cols
    
    for r in range(rows):
        line = ""
        for c in range(cols):
            idx = r + c * rows
            if idx < len(sorted_tags):
                tag = sorted_tags[idx]
                display_tag = tag[:18] + ".." if len(tag) > 18 else tag
                num = color_text(f"{idx+1:3d}", **STYLE["number"])
                tag_colored = color_text(f"- {display_tag:20s}", color="bright_white", style="bright")
                line += f"{num} {tag_colored}"
            else:
                line += " " * 24
        print(line)

# -------------------------
# Help / documentação
# -------------------------
def print_help_main():
    fancy_header(["🚀 COMANDOS - MENU PRINCIPAL"], color="bright_cyan")
    commands = [
        ("show_lists", "Lista todas as listas disponíveis."),
        ("show_wait_lists", "Lista todas as listas no banco de espera."),
        ("create_list <nome>", "Cria uma nova lista no banco principal."),
        ("create_wait_list <nome>", "Cria uma nova lista no banco de espera."),
        ("open <id|nome>", "Abre uma lista pelo ID ou nome (principal)."),
        ("open_wait <id|nome>", "Abre uma lista do banco de espera."),
        ("delete_list <id|nome>", "Deleta uma lista (principal)."),
        ("delete_wait_list <id|nome>", "Deleta uma lista do banco de espera."),
        ("migrate_wait <id>", "Migra seletivamente itens de uma lista de espera para o principal."),
        ("migrate_all_wait [id] [--dry-run]", "Migra tudo da espera (ou de uma lista) de uma vez."),
        ("clear_wait", "Limpa todo o banco de espera (com confirmação)."),
        ("show_sequences", "Lista as sequências e quantos itens cada uma tem."),
        ("create_sequence <nome>", "Cria uma sequência (pergunta a descrição)."),
        ("open_sequence <id|nome>", "Mostra os itens de uma sequência, na ordem."),
        ("delete_sequence <id|nome>", "Apaga uma sequência (os itens ficam)."),
        ("sequence_add <seq_id> <item_id,...>", "Adiciona item(ns) do principal a uma sequência."),
        ("sequence_remove <seq_id> <item_id,...>", "Remove item(ns) de uma sequência."),
        ("sequence_order <seq_id> <item_id,...>", "Define a ordem completa de uma sequência."),
        ("admin_stats", "Estatísticas do Admin: total, sem imagem/sinopse/sequência."),
        ("duplicates", "Acha possíveis duplicados e exclui os excedentes."),
        ("export_json [arquivo.json]", "Exporta todos os itens do principal em JSON."),
        ("refresh_images", "Busca capa de novo pra quem está sem/placeholder."),
        ("refresh_details", "Busca sinopse/sinônimos de novo pra quem está faltando."),
        ("verify_api", "Verifica se a API do AniList está respondendo."),
        ("help | ?", "Mostra este help."),
        ("clear | cls", "Limpa a tela."),
        ("exit | quit", "Sai do CLI."),
        ("move", "Move itens entre listas do banco principal."),
    ]
    for cmd, desc in commands:
        cmd_col = color_text(cmd.ljust(max(len(c) for c, _ in commands) + 2), **STYLE["command"])
        desc_col = color_text(desc, **STYLE["dim"])
        print(f"  {cmd_col}  {desc_col}")
    print()

def print_help_list():
    fancy_header(["📋 COMANDOS - LISTA ABERTA"], color="bright_green")
    commands = [
        ("show_lines [filtro]", "Exibe as linhas da lista."),
        ("show_tags", "Mostra todas as tags disponíveis."),
        ("highlights", "Itens pendentes de verificação (20+ dias sem check)."),
        ("verify_highlights [posições]", "Marca highlights como verificados."),
        ("show_missing | faltantes", "Itens sem capa, sinopse ou sinônimos suficientes."),
        ("fix_missing", "Corrige os faltantes buscando na AniList (em massa)."),
        ("stats", "Contagens da lista: tipo, status, opinião, faltantes."),
        ("bulk", "Ação em massa nos itens da exibição (Admin)."),
        ("toggle_censure", "Liga/desliga esconder itens com tag Hentai."),
        ("show_classe <classe>", "Filtra pela classe especial (Love, Goat, Putaria...)."),
        ("search_<termo>", "Busca itens pelo nome."),
        ("test_api_img <nome>", "Busca imagens na API AniList para um título (exibe URLs)."),
        ("open <nome>|<numero>", "Abre item por nome ou posição exibida."),
        ("show_<tag>", "Exibe itens da tag indicada."),
        ("show_anime|show_filme|...", "Filtra por conteúdo."),
        ("show_<status>", "Filtra por status."),
        ("sort_0-9 | sort_9-0", "Ordena por ID."),
        ("sort_a-z | sort_z-a", "Ordena por nome."),
        ("sort_rate [-r]", "Ordena por opinião."),
        ("sort_ep | sort_ep-desc", "Ordena por episódio/capítulo."),
        ("next | prev", "Navega páginas."),
        ("<numero>", "Vai para a página indicada."),
        ("export_list [arquivo.xlsx]", "Exporta a exibição atual para XLSX."),
        ("export_json [arquivo.json]", "Exporta a exibição atual em JSON."),
        ("show_sequences | open_sequence <id>", "Sequências também daqui de dentro."),
        ("create_line <nome>", "Cria uma nova linha interativamente na lista atual."),
        ("back | b", "Volta ao menu principal."),
        ("help | ?", "Mostra este help."),
        ("clear | cls", "Limpa a tela."),
        ("exit | quit", "Sai do CLI."),
    ]
    for cmd, desc in commands:
        cmd_col = color_text(cmd.ljust(max(len(c) for c, _ in commands) + 2), **STYLE["command"])
        desc_col = color_text(desc, **STYLE["dim"])
        print(f"  {cmd_col}  {desc_col}")
    print()

def print_help_item():
    fancy_header(["📌 COMANDOS - ITEM ABERTO"], color="bright_magenta")
    commands = [
        ("next | n", "Abre o próximo item."),
        ("prev | p", "Abre o item anterior."),
        ("show_details", "Mostra detalhes completos."),
        ("edit <campo> <novo_valor>", "Edita um campo localmente."),
        ("edit", "Modo interativo de edição."),
        ("save", "Salva as alterações no servidor."),
        ("refresh", "Recarrega o item do servidor."),
        ("delete", "Exclui o item (com confirmação)."),
        ("check", "Atualiza o highlight."),
        ("show_sequences", "Sequências das quais este item faz parte."),
        ("sequence_add", "Adiciona este item a uma sequência."),
        ("sequence_remove", "Remove este item de uma sequência."),
        ("fix_media", "Busca capa/sinopse/sinônimos que estiverem faltando."),
        ("search_image", "Busca capas na AniList e aplica a escolhida."),
        ("translate_sinopse", "Traduz a sinopse (e salva, se confirmar)."),
        ("back | b", "Volta para a lista."),
        ("help | ?", "Mostra este help."),
        ("clear | cls", "Limpa a tela."),
        ("exit | quit", "Sai do CLI."),
    ]
    for cmd, desc in commands:
        cmd_col = color_text(cmd.ljust(max(len(c) for c, _ in commands) + 2), **STYLE["command"])
        desc_col = color_text(desc, **STYLE["dim"])
        print(f"  {cmd_col}  {desc_col}")
    print()

# -------------------------
# HTTP Requests
# -------------------------
def fetch_lists_request():
    url = f"{API_BASE.rstrip('/')}/listas"
    try:
        r = api_request("GET", url, timeout=6)
        if r.status_code >= 400:
            return None, f"Erro {r.status_code}: {r.text}"
        return r.json(), None
    except requests.exceptions.ConnectionError:
        return None, f"Erro de rede: não foi possível conectar ao servidor em {url}."
    except requests.exceptions.RequestException as e:
        return None, f"Erro de rede: {e}"

def fetch_wait_lists_request():
    url = f"{API_BASE.rstrip('/')}/wait/listas"
    try:
        r = api_request("GET", url, timeout=6)
        if r.status_code >= 400:
            return None, f"Erro {r.status_code}: {r.text}"
        return r.json(), None
    except Exception as e:
        return None, f"Erro: {e}"

def fetch_lines_request(list_id):
    url = f"{API_BASE.rstrip('/')}/linhas/{list_id}"
    try:
        r = api_request("GET", url, timeout=8)
        if r.status_code >= 400:
            return None, f"Erro {r.status_code}: {r.text}"
        return r.json(), None
    except Exception as e:
        return None, f"Erro: {e}"

def fetch_wait_lines_request(list_id):
    url = f"{API_BASE.rstrip('/')}/wait/linhas/{list_id}"
    try:
        r = api_request("GET", url, timeout=8)
        if r.status_code >= 400:
            return None, f"Erro {r.status_code}: {r.text}"
        return r.json(), None
    except Exception as e:
        return None, f"Erro: {e}"

def verify_anilist_api():
    import time
    from datetime import datetime
    
    url = "https://graphql.anilist.co"
    test_title = "Naruto"
    
    # Cabeçalho
    print("\n" + color_text("╔" + "═" * 78 + "╗", **STYLE["header"]))
    print(color_text("║" + " " * 20 + "🔍 VERIFICAÇÃO DA API ANILIST" + " " * 30 + "║", **STYLE["header"]))
    print(color_text("╚" + "═" * 78 + "╝", **STYLE["header"]))
    print(color_text(f"  📅 {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}", **STYLE["dim"]))
    
    resultados = {
        "conectividade": False,
        "busca": False,
        "imagem": False,
        "sinopse": False,
        "sinonimos": False,
        "tempo_resposta": 0,
        "status_code": None,
        "erro": None,
        "detalhes": []
    }
    
    # 1) Teste de conectividade
    print(color_text("\n  📡 Testando conectividade...", **STYLE["info"]))
    try:
        start_time = time.time()
        
        test_query = """
        query {
          __typename
        }
        """
        
        r = requests.post(
            url,
            json={"query": test_query},
            timeout=5,
            headers={"Content-Type": "application/json"}
        )
        
        resultados["tempo_resposta"] = round((time.time() - start_time) * 1000, 2)
        resultados["status_code"] = r.status_code
        
        if r.status_code == 200:
            resultados["conectividade"] = True
            print(color_text(f"     ✅ Conectividade OK ({resultados['tempo_resposta']}ms)", **STYLE["success"]))
        else:
            print(color_text(f"     ⚠️ Resposta inesperada: HTTP {r.status_code}", **STYLE["warning"]))
            print(color_text(f"     📄 {r.text[:100]}", **STYLE["dim"]))
            resultados["erro"] = f"HTTP {r.status_code}"
            
    except requests.exceptions.ConnectionError:
        print(color_text("     ❌ FALHA - Sem conexão com a internet ou servidor bloqueado", **STYLE["error"]))
        resultados["erro"] = "Sem conexão com a internet"
    except requests.exceptions.Timeout:
        print(color_text("     ❌ FALHA - Tempo limite excedido (timeout)", **STYLE["error"]))
        resultados["erro"] = "Timeout"
    except Exception as e:
        print(color_text(f"     ❌ FALHA - {str(e)}", **STYLE["error"]))
        resultados["erro"] = str(e)
    
    # Se não houver conectividade, já exibe o relatório
    if not resultados["conectividade"]:
        print("\n" + color_text("╔" + "═" * 78 + "╗", **STYLE["header"]))
        print(color_text("║" + " " * 25 + "📊 RELATÓRIO DA API" + " " * 33 + "║", **STYLE["header"]))
        print(color_text("╚" + "═" * 78 + "╝", **STYLE["header"]))
        
        print(color_text("\n  🔴 STATUS GERAL: ❌ API INDISPONÍVEL", **STYLE["error"]))
        print(color_text(f"  🔴 Motivo: {resultados['erro']}", **STYLE["error"]))
        print(color_text("  🔴 Testes passados: 0/5", **STYLE["error"]))
        print(color_text(f"  🔴 Tempo de resposta: {resultados['tempo_resposta']}ms", **STYLE["error"]))
        
        print(color_text("\n  📋 Detalhamento:", **STYLE["info"]))
        print(color_text("     ❌ Conectividade com a API", **STYLE["error"]))
        print(color_text("     ❌ Busca por título", **STYLE["error"]))
        print(color_text("     ❌ Retorno de imagem", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinopse", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinônimos", **STYLE["error"]))
        
        print(color_text("\n  💡 RECOMENDAÇÃO:", **STYLE["warning"]))
        print(color_text("     ⚠️ A API do AniList está inacessível no momento.", **STYLE["warning"]))
        print(color_text("     📌 Use o banco de ESPERA para adicionar itens.", **STYLE["dim"]))
        print(color_text("     📌 Depois execute 'migrate_wait' quando a API voltar.", **STYLE["dim"]))
        print(color_text("     📌 Verifique sua conexão com a internet.", **STYLE["dim"]))
        print("\n" + color_text("═" * 80, **STYLE["dim"]))
        return False, resultados
    
    # 2) Query de busca
    query = """
    query($search: String) {
      Page(page: 1, perPage: 3) {
        media(search: $search, type: ANIME) {
          title { romaji english native }
          coverImage { large extraLarge }
          description
          synonyms
          status
          episodes
          averageScore
        }
      }
    }
    """
    
    print(color_text(f"\n  🔎 Buscando por: '{test_title}'...", **STYLE["info"]))
    
    try:
        start_time = time.time()
        response = requests.post(
            url,
            json={"query": query, "variables": {"search": test_title}},
            timeout=10,
            headers={"Content-Type": "application/json"}
        )
        response_time = round((time.time() - start_time) * 1000, 2)
        
        if response.status_code != 200:
            print(color_text(f"     ❌ Erro na busca: HTTP {response.status_code}", **STYLE["error"]))
            print(color_text(f"     📄 Resposta: {response.text[:150]}...", **STYLE["dim"]))
            resultados["erro"] = f"HTTP {response.status_code} na busca"
            resultados["status_code"] = response.status_code
            
            print("\n" + color_text("╔" + "═" * 78 + "╗", **STYLE["header"]))
            print(color_text("║" + " " * 25 + "📊 RELATÓRIO DA API" + " " * 33 + "║", **STYLE["header"]))
            print(color_text("╚" + "═" * 78 + "╝", **STYLE["header"]))
            
            print(color_text("\n  🔴 STATUS GERAL: ⚠️ API RESPONDEU MAS FALHOU NA BUSCA", **STYLE["warning"]))
            print(color_text(f"  🔴 Motivo: {resultados['erro']}", **STYLE["warning"]))
            print(color_text("  🔴 Testes passados: 1/5", **STYLE["warning"]))
            print(color_text(f"  🔴 Tempo de resposta: {resultados['tempo_resposta']}ms", **STYLE["warning"]))
            
            print(color_text("\n  📋 Detalhamento:", **STYLE["info"]))
            print(color_text("     ✅ Conectividade com a API", **STYLE["success"]))
            print(color_text("     ❌ Busca por título", **STYLE["error"]))
            print(color_text("     ❌ Retorno de imagem", **STYLE["error"]))
            print(color_text("     ❌ Retorno de sinopse", **STYLE["error"]))
            print(color_text("     ❌ Retorno de sinônimos", **STYLE["error"]))
            
            print(color_text("\n  💡 RECOMENDAÇÃO:", **STYLE["warning"]))
            print(color_text("     ⚠️ A API está respondendo mas a busca falhou.", **STYLE["warning"]))
            print(color_text("     📌 Pode ser um problema temporário. Tente novamente em alguns minutos.", **STYLE["dim"]))
            print(color_text("     📌 Use o banco de ESPERA para adicionar itens agora.", **STYLE["dim"]))
            print("\n" + color_text("═" * 80, **STYLE["dim"]))
            return False, resultados
        
        data = response.json()
        resultados["busca"] = True
        print(color_text(f"     ✅ Busca realizada com sucesso ({response_time}ms)", **STYLE["success"]))
        
    except requests.exceptions.Timeout:
        print(color_text("     ❌ Timeout na busca", **STYLE["error"]))
        resultados["erro"] = "Timeout na busca"
        
        print("\n" + color_text("╔" + "═" * 78 + "╗", **STYLE["header"]))
        print(color_text("║" + " " * 25 + "📊 RELATÓRIO DA API" + " " * 33 + "║", **STYLE["header"]))
        print(color_text("╚" + "═" * 78 + "╝", **STYLE["header"]))
        
        print(color_text("\n  🔴 STATUS GERAL: ⚠️ TIMEOUT NA BUSCA", **STYLE["warning"]))
        print(color_text("  🔴 Testes passados: 1/5", **STYLE["warning"]))
        print(color_text(f"  🔴 Tempo de resposta: {resultados['tempo_resposta']}ms", **STYLE["warning"]))
        
        print(color_text("\n  📋 Detalhamento:", **STYLE["info"]))
        print(color_text("     ✅ Conectividade com a API", **STYLE["success"]))
        print(color_text("     ❌ Busca por título (timeout)", **STYLE["error"]))
        print(color_text("     ❌ Retorno de imagem", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinopse", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinônimos", **STYLE["error"]))
        
        print(color_text("\n  💡 RECOMENDAÇÃO:", **STYLE["warning"]))
        print(color_text("     ⚠️ A API está lenta. Tente novamente mais tarde.", **STYLE["warning"]))
        print(color_text("     📌 Use o banco de ESPERA para adicionar itens agora.", **STYLE["dim"]))
        print("\n" + color_text("═" * 80, **STYLE["dim"]))
        return False, resultados
        
    except Exception as e:
        print(color_text(f"     ❌ Erro: {e}", **STYLE["error"]))
        resultados["erro"] = str(e)
        
        print("\n" + color_text("╔" + "═" * 78 + "╗", **STYLE["header"]))
        print(color_text("║" + " " * 25 + "📊 RELATÓRIO DA API" + " " * 33 + "║", **STYLE["header"]))
        print(color_text("╚" + "═" * 78 + "╝", **STYLE["header"]))
        
        print(color_text("\n  🔴 STATUS GERAL: ⚠️ ERRO NA BUSCA", **STYLE["warning"]))
        print(color_text(f"  🔴 Motivo: {resultados['erro']}", **STYLE["warning"]))
        print(color_text("  🔴 Testes passados: 1/5", **STYLE["warning"]))
        
        print(color_text("\n  📋 Detalhamento:", **STYLE["info"]))
        print(color_text("     ✅ Conectividade com a API", **STYLE["success"]))
        print(color_text("     ❌ Busca por título (erro)", **STYLE["error"]))
        print(color_text("     ❌ Retorno de imagem", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinopse", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinônimos", **STYLE["error"]))
        
        print(color_text("\n  💡 RECOMENDAÇÃO:", **STYLE["warning"]))
        print(color_text("     ⚠️ Ocorreu um erro inesperado.", **STYLE["warning"]))
        print(color_text("     📌 Use o banco de ESPERA para adicionar itens.", **STYLE["dim"]))
        print("\n" + color_text("═" * 80, **STYLE["dim"]))
        return False, resultados
    
    # 3) Analisar resultados da busca
    media = data.get("data", {}).get("Page", {}).get("media", [])
    
    if not media:
        print(color_text("     ⚠️ Nenhum resultado encontrado", **STYLE["warning"]))
        resultados["erro"] = "Nenhum resultado encontrado"
        
        print("\n" + color_text("╔" + "═" * 78 + "╗", **STYLE["header"]))
        print(color_text("║" + " " * 25 + "📊 RELATÓRIO DA API" + " " * 33 + "║", **STYLE["header"]))
        print(color_text("╚" + "═" * 78 + "╝", **STYLE["header"]))
        
        print(color_text("\n  🔴 STATUS GERAL: ⚠️ BUSCA SEM RESULTADOS", **STYLE["warning"]))
        print(color_text("  🔴 Testes passados: 2/5", **STYLE["warning"]))
        print(color_text(f"  🔴 Tempo de resposta: {resultados['tempo_resposta']}ms", **STYLE["warning"]))
        
        print(color_text("\n  📋 Detalhamento:", **STYLE["info"]))
        print(color_text("     ✅ Conectividade com a API", **STYLE["success"]))
        print(color_text("     ✅ Busca por título (mas sem resultados)", **STYLE["success"]))
        print(color_text("     ❌ Retorno de imagem", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinopse", **STYLE["error"]))
        print(color_text("     ❌ Retorno de sinônimos", **STYLE["error"]))
        
        print(color_text("\n  💡 RECOMENDAÇÃO:", **STYLE["warning"]))
        print(color_text("     ⚠️ A API respondeu mas não encontrou o título de teste.", **STYLE["warning"]))
        print(color_text("     📌 Pode ser um problema nos dados da API.", **STYLE["dim"]))
        print(color_text("     📌 Use o banco de ESPERA para adicionar itens.", **STYLE["dim"]))
        print("\n" + color_text("═" * 80, **STYLE["dim"]))
        return False, resultados
    
    # 4) Analisar dados do primeiro resultado
    primeiro = media[0]
    titulos = primeiro.get("title", {})
    romaji = titulos.get("romaji", "N/A")
    english = titulos.get("english", "")
    native = titulos.get("native", "")
    
    print(color_text(f"\n  📋 Resultado encontrado:", **STYLE["info"]))
    print(color_text(f"     📖 Título: {romaji}", color="bright_white", style="bright"))
    if english:
        print(color_text(f"     🌐 Inglês: {english}", **STYLE["dim"]))
    if native:
        print(color_text(f"     🇯🇵 Nativo: {native}", **STYLE["dim"]))
    
    # 4.1) Imagem
    cover = primeiro.get("coverImage", {})
    large = cover.get("large", "")
    extra = cover.get("extraLarge", "")
    
    if large:
        resultados["imagem"] = True
        print(color_text(f"     🖼️ Imagem: ✅ Disponível (large)", **STYLE["success"]))
        try:
            img_check = requests.head(large, timeout=3)
            if img_check.status_code == 200:
                print(color_text(f"        📸 URL válida (HTTP {img_check.status_code})", **STYLE["dim"]))
            else:
                print(color_text(f"        ⚠️ URL retornou HTTP {img_check.status_code}", **STYLE["warning"]))
        except:
            print(color_text(f"        ⚠️ Não foi possível verificar a URL", **STYLE["warning"]))
    elif extra:
        resultados["imagem"] = True
        print(color_text(f"     🖼️ Imagem: ✅ Disponível (extraLarge)", **STYLE["success"]))
    else:
        print(color_text(f"     🖼️ Imagem: ❌ NÃO DISPONÍVEL", **STYLE["error"]))
        resultados["detalhes"].append("Imagem não disponível")
    
    # 4.2) Sinopse
    desc = primeiro.get("description", "")
    if desc and len(desc) > 50:
        resultados["sinopse"] = True
        print(color_text(f"     📝 Sinopse: ✅ Disponível ({len(desc)} caracteres)", **STYLE["success"]))
        preview = desc[:120].replace("\n", " ").strip()
        print(color_text(f"        📄 {preview}...", **STYLE["dim"]))
    elif desc:
        resultados["sinopse"] = True
        print(color_text(f"     📝 Sinopse: ✅ Disponível (curta, {len(desc)} caracteres)", **STYLE["success"]))
    else:
        print(color_text(f"     📝 Sinopse: ❌ NÃO DISPONÍVEL", **STYLE["error"]))
        resultados["detalhes"].append("Sinopse não disponível")
    
    # 4.3) Sinônimos
    synonyms = primeiro.get("synonyms", [])
    if synonyms and len(synonyms) > 0:
        resultados["sinonimos"] = True
        print(color_text(f"     🔤 Sinônimos: ✅ Disponível ({len(synonyms)} sinônimo(s))", **STYLE["success"]))
        display = ", ".join(synonyms[:3])
        if len(synonyms) > 3:
            display += f" (+{len(synonyms)-3} mais)"
        print(color_text(f"        📌 {display}", **STYLE["dim"]))
    else:
        print(color_text(f"     🔤 Sinônimos: ❌ NÃO DISPONÍVEL", **STYLE["error"]))
        resultados["detalhes"].append("Sinônimos não disponíveis")
    
    # 4.4) Informações extras
    status = primeiro.get("status", "N/A")
    episodes = primeiro.get("episodes", "N/A")
    score = primeiro.get("averageScore", "N/A")
    
    print(color_text(f"\n  📊 Informações adicionais:", **STYLE["info"]))
    print(color_text(f"     📌 Status: {status}", **STYLE["dim"]))
    print(color_text(f"     📌 Episódios: {episodes}", **STYLE["dim"]))
    print(color_text(f"     📌 Score médio: {score}/100", **STYLE["dim"]))
    
    # 5) Sumário final
    print("\n" + color_text("╔" + "═" * 78 + "╗", **STYLE["header"]))
    print(color_text("║" + " " * 28 + "📊 RELATÓRIO DA API" + " " * 33 + "║", **STYLE["header"]))
    print(color_text("╚" + "═" * 78 + "╝", **STYLE["header"]))
    
    total_tests = 5
    passed = sum([
        resultados["conectividade"],
        resultados["busca"],
        resultados["imagem"],
        resultados["sinopse"],
        resultados["sinonimos"]
    ])
    
    if passed == 5:
        status_emoji = "🟢"
        status_text = "COMPLETAMENTE FUNCIONAL"
        status_color = "bright_green"
    elif passed >= 3:
        status_emoji = "🟡"
        status_text = "PARCIALMENTE FUNCIONAL"
        status_color = "bright_yellow"
    else:
        status_emoji = "🔴"
        status_text = "COM PROBLEMAS"
        status_color = "bright_red"
    
    print(color_text(f"\n  {status_emoji} STATUS GERAL: {status_text}", color=status_color, style="bright"))
    print(color_text(f"  📊 Testes passados: {passed}/{total_tests}", **STYLE["info"]))
    print(color_text(f"  ⏱️ Tempo de resposta: {resultados['tempo_resposta']}ms", **STYLE["info"]))
    
    if resultados.get("status_code"):
        print(color_text(f"  📡 HTTP Status: {resultados['status_code']}", **STYLE["info"]))
    
    print(color_text("\n  📋 Detalhamento:", **STYLE["info"]))
    print(color_text(f"     {'✅' if resultados['conectividade'] else '❌'} Conectividade com a API", **STYLE["success"] if resultados['conectividade'] else STYLE["error"]))
    print(color_text(f"     {'✅' if resultados['busca'] else '❌'} Busca por título", **STYLE["success"] if resultados['busca'] else STYLE["error"]))
    print(color_text(f"     {'✅' if resultados['imagem'] else '❌'} Retorno de imagem", **STYLE["success"] if resultados['imagem'] else STYLE["error"]))
    print(color_text(f"     {'✅' if resultados['sinopse'] else '❌'} Retorno de sinopse", **STYLE["success"] if resultados['sinopse'] else STYLE["error"]))
    print(color_text(f"     {'✅' if resultados['sinonimos'] else '❌'} Retorno de sinônimos", **STYLE["success"] if resultados['sinonimos'] else STYLE["error"]))
    
    if resultados["detalhes"]:
        print(color_text("\n  📌 Observações:", **STYLE["warning"]))
        for det in resultados["detalhes"]:
            print(color_text(f"     ⚠️ {det}", **STYLE["warning"]))
    
    # 6) Recomendações
    print(color_text("\n  💡 RECOMENDAÇÃO:", **STYLE["highlight"]))
    if passed == 5:
        print(color_text("     ✅ Tudo funcionando perfeitamente!", **STYLE["success"]))
        print(color_text("     ✅ Pode usar o banco PRINCIPAL normalmente.", **STYLE["success"]))
        print(color_text("     ✅ As imagens, sinopse e sinônimos estão disponíveis.", **STYLE["success"]))
    elif passed >= 3:
        print(color_text("     ⚠️ API está funcionando parcialmente.", **STYLE["warning"]))
        print(color_text("     📌 Alguns dados podem não estar disponíveis.", **STYLE["dim"]))
        print(color_text("     📌 Use o banco PRINCIPAL com cautela.", **STYLE["dim"]))
        if not resultados["imagem"]:
            print(color_text("     📌 Imagens não disponíveis. Considere adicionar manualmente.", **STYLE["dim"]))
        if not resultados["sinopse"]:
            print(color_text("     📌 Sinopse não disponível.", **STYLE["dim"]))
        if not resultados["sinonimos"]:
            print(color_text("     📌 Sinônimos não disponíveis.", **STYLE["dim"]))
    else:
        print(color_text("     🔴 API com problemas ou indisponível.", **STYLE["error"]))
        print(color_text("     📌 Use o banco de ESPERA para adicionar itens.", **STYLE["dim"]))
        print(color_text("     📌 Execute 'migrate_wait' quando a API normalizar.", **STYLE["dim"]))
        if resultados.get("erro"):
            print(color_text(f"     📌 Motivo: {resultados['erro']}", **STYLE["dim"]))
    
    print("\n" + color_text("═" * 80, **STYLE["dim"]))
    
    return passed >= 3, resultados


# -------------------------
# Paginação
# -------------------------
class PaginatedDisplay:
    def __init__(self, items, title, items_per_page=None):
        self.items = items or []
        self.title = title
        self.items_per_page = None if items_per_page is None else self._clamp(items_per_page)
        self.pagination_confirmed = self.items_per_page is not None
        self.current_page = 1
        self.total_pages = 1

    def _clamp(self, n):
        try:
            n = int(n)
        except Exception:
            return 5
        if n < 1:
            return 1
        return min(15, n)

    def _recalc_pages(self):
        ipp = self.items_per_page or 5
        self.total_pages = max(1, (len(self.items) + ipp - 1) // ipp)
        self.current_page = max(1, min(self.current_page, self.total_pages))

    def ask_items_per_page(self):
        prompt_default = 5
        while True:
            try:
                raw = input(color_text(f"Quantos itens por página? [1-15] (enter={prompt_default}): ", **STYLE["info"])).strip()
            except (KeyboardInterrupt, EOFError):
                print()
                raw = ""
            if raw == "":
                chosen = prompt_default
                break
            try:
                chosen = int(raw)
            except Exception:
                print(color_text("Entrada inválida — informe um número entre 1 e 15.", **STYLE["error"]))
                continue
            if 1 <= chosen <= 15:
                break
            else:
                print(color_text("Valor fora do intervalo. Informe entre 1 e 15.", **STYLE["error"]))
        return chosen

    def render_page(self, page_num=None):
        if not self.pagination_confirmed:
            chosen = self.ask_items_per_page()
            self.items_per_page = self._clamp(chosen)
            self.pagination_confirmed = True
            self._recalc_pages()

        if page_num:
            try:
                self.current_page = max(1, int(page_num))
            except Exception:
                self.current_page = 1

        self._recalc_pages()
        start_idx = (self.current_page - 1) * self.items_per_page
        end_idx = start_idx + self.items_per_page
        page_items = self.items[start_idx:end_idx]

        fancy_header([
            "════════════════════════════════════════════════════════════════════════════════",
            f"         {self.title}",
            f"         Página {self.current_page} de {self.total_pages}  (itens/pg: {self.items_per_page})",
            "════════════════════════════════════════════════════════════════════════════════",
        ], color="bright_cyan")

        if not page_items:
            print(color_text("(nenhum item encontrado nesta seleção)", color="bright_yellow", style="bright"))
        else:
            for idx, item in enumerate(page_items, start=start_idx + 1):
                self._pretty_print_item(idx, item)

        print(color_text("-" * 80, **STYLE["dim"]))
        print(color_text(self._compact_page_display(), **STYLE["highlight"]))
        print(color_text("Navegue com 'next', 'prev' ou digite o número da página. Use 'back' para voltar.", **STYLE["dim"]))
        print(color_text(f"Total: {len(self.items)} itens. (mostrando {self.items_per_page} por página)", **STYLE["dim"]))
        print(color_text("=" * 80, **STYLE["dim"]))

    def _compact_page_display(self):
        if self.total_pages <= 12:
            parts = []
            for p in range(1, self.total_pages + 1):
                if p == self.current_page:
                    parts.append(color_text(f"[{p}]", **STYLE["highlight"]))
                else:
                    parts.append(color_text(str(p), **STYLE["dim"]))
            return " ".join(parts)
        parts = []
        parts.append(color_text("1", **STYLE["highlight"]) if self.current_page == 1 else color_text("1", **STYLE["dim"]))
        if self.current_page > 4:
            parts.append(color_text("...", **STYLE["dim"]))
        start = max(2, self.current_page - 2)
        end = min(self.total_pages - 1, self.current_page + 2)
        for p in range(start, end + 1):
            if p == self.current_page:
                parts.append(color_text(f"[{p}]", **STYLE["highlight"]))
            else:
                parts.append(color_text(str(p), **STYLE["dim"]))
        if self.current_page < self.total_pages - 3:
            parts.append(color_text("...", **STYLE["dim"]))
        if self.current_page == self.total_pages:
            parts.append(color_text(f"[{self.total_pages}]", **STYLE["highlight"]))
        else:
            parts.append(color_text(str(self.total_pages), **STYLE["dim"]))
        return " ".join(parts)

    def _pretty_print_item(self, idx, item):
        if not isinstance(item, dict):
            print(f"{idx}. {item}")
            return
        
        WIDTH = 80
        MAX_NAME_LEN = 50
        
        nome = item.get("nome") or item.get("name") or str(item.get("id", "N/A"))
        migrated = item.get("migrated", 0)
        
        # ====== TRATA O NOME (corta se passar do limite) ======
        if len(nome) > MAX_NAME_LEN:
            nome_display = nome[:MAX_NAME_LEN - 3] + "..."
        else:
            nome_display = nome
        
        # ====== CORES ======
        idx_str = color_text(f"{idx:3d}.", **STYLE["number"])
        
        conteudo = item.get("conteudo", "").lower()
        if conteudo in ["anime", "filme"]:
            name_color = "bright_cyan"
        elif conteudo in ["manga", "manhwa", "webtoon"]:
            name_color = "bright_green"
        else:
            name_color = "white"
        
        nome_str = color_text(nome_display, color=name_color, style="bright")
        prefix = color_text("[M] ", **STYLE["warning"]) if migrated else ""
        
        # ====== STATUS (SÓ ELE) ======
        status = item.get("status")
        status_str = ""
        if status:
            status_color = "bright_yellow"
            if status.lower() in ["concluido", "finished"]:
                status_color = "bright_green"
            elif status.lower() in ["dropado", "cancelado"]:
                status_color = "bright_red"
            status_str = color_text(f"[{status}]", color=status_color, style="bright")
        
        # ====== MONTAGEM COM ALINHAMENTO ======
        # Parte esquerda (sem cores para cálculo)
        left_raw = f"{idx:3d}. {prefix}{nome_display}" if migrated else f"{idx:3d}. {nome_display}"
        
        # Parte direita (sem cores para cálculo)
        right_raw = f"  {status}" if status else ""
        
        # Padding
        padding = max(1, WIDTH - len(left_raw) - len(right_raw))
        
        # Linha final
        if status:
            line = f"{idx_str} {prefix}{nome_str}" + " " * padding + status_str
        else:
            line = f"{idx_str} {prefix}{nome_str}"
        
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    def handle_command(self, cmd, args):
        cmd = str(cmd).strip().lower()
        if cmd == "next" and self.current_page < self.total_pages:
            self.render_page(self.current_page + 1)
            return True
        if cmd == "prev" and self.current_page > 1:
            self.render_page(self.current_page - 1)
            return True
        if cmd.isdigit():
            page_num = int(cmd)
            if 1 <= page_num <= self.total_pages:
                self.render_page(page_num)
                return True
        return False

    def apply_sort(self, method):
        if not self.items:
            return "Nenhum item para ordenar."
        method = method.lower()
        try:
            if method == "0-9":
                def key_id(x):
                    if isinstance(x, dict):
                        v = x.get("id", x.get("Id", None))
                    else:
                        v = x
                    try:
                        return int(v)
                    except Exception:
                        return _norm(str(v))
                self.items = sorted(self.items, key=key_id)
                self.current_page = 1
                return "Ordenado por id crescente (0-9)."
            if method == "9-0":
                def key_id(x):
                    if isinstance(x, dict):
                        v = x.get("id", x.get("Id", None))
                    else:
                        v = x
                    try:
                        return int(v)
                    except Exception:
                        return _norm(str(v))
                self.items = sorted(self.items, key=key_id, reverse=True)
                self.current_page = 1
                return "Ordenado por id decrescente (9-0)."
            if method == "a-z":
                def key_name(x):
                    if isinstance(x, dict):
                        return _norm(x.get("nome") or x.get("name") or str(x.get("id","")))
                    return _norm(str(x))
                self.items = sorted(self.items, key=key_name)
                self.current_page = 1
                return "Ordenado A→Z."
            if method == "z-a":
                def key_name(x):
                    if isinstance(x, dict):
                        return _norm(x.get("nome") or x.get("name") or str(x.get("id","")))
                    return _norm(str(x))
                self.items = sorted(self.items, key=key_name, reverse=True)
                self.current_page = 1
                return "Ordenado Z→A."
            if method in ("ep", "ep-desc"):
                def ep_value(x):
                    try:
                        return float(x.get("episodio")) if isinstance(x, dict) and x.get("episodio") is not None else 0
                    except Exception:
                        return 0
                self.items = sorted(
                    self.items,
                    key=lambda x: (ep_value(x), _norm(x.get("nome") or "") if isinstance(x, dict) else ""),
                    reverse=(method == "ep-desc"),
                )
                self.current_page = 1
                return "Ordenado por episódio/capítulo decrescente." if method == "ep-desc" else "Ordenado por episódio/capítulo crescente."
            if method in ("rate", "rate -r"):
                opiniao_order = ["Favorito", "Muito Bom", "Recomendo", "Bom", "Mediano", "Ruim", "Horrivel", "Horrível", "Não Vi", "Nao Vi"]
                def get_priority(item):
                    tags_field = item.get("tags") if isinstance(item, dict) else ""
                    tags_norm = [t for (t, orig) in _split_tags_field(tags_field)]
                    def has_tag(t): return _norm(t) in tags_norm
                    has_relation = any(has_tag(x) for x in ("namoro", "casamento", "noivado"))
                    is_bestlove = has_tag("goat") and has_tag("beijo") and has_tag("romance do bom") and has_relation
                    if is_bestlove:
                        return 0
                    is_love = (has_tag("beijo") and has_tag("romance do bom") and has_relation)
                    if is_love and has_tag("goat"):
                        return 1
                    if has_tag("goat"):
                        return 2
                    opiniao_raw = item.get("opiniao") if isinstance(item, dict) else ""
                    opiniao_norm = _norm(opiniao_raw)
                    if is_love and opiniao_norm == _norm("Favorito"):
                        return 3
                    for idx, op in enumerate(opiniao_order):
                        if _norm(op) == opiniao_norm:
                            return 4 + idx
                    return 99
                def key_rate(x):
                    try:
                        return (get_priority(x), _norm(x.get("nome") or x.get("name") or str(x.get("id",""))))
                    except Exception:
                        return (99, _norm(str(x)))
                reverse = (method == "rate -r")
                self.items = sorted(self.items, key=key_rate, reverse=reverse)
                self.current_page = 1
                return "Ordenado por 'rate' (reverse)." if reverse else "Ordenado por 'rate'."
            return "Método de ordenação desconhecido."
        except Exception as e:
            return f"Erro ao ordenar: {e}"

# -------------------------
# Funções auxiliares de filtro e parser
# -------------------------
def extrair_tags_dos_itens(itens):
    todas_tags = set()
    for item in itens:
        if isinstance(item, dict) and item.get("tags"):
            tags = [tag.strip() for tag in item["tags"].split(",") if tag.strip()]
            todas_tags.update(tags)
    return sorted(todas_tags)

def filtrar_por_tag(itens, tag_procurada):
    alvo = _norm(tag_procurada)
    return [it for it in itens if isinstance(it, dict) and tags_contains(it, tag_procurada)]

def filtrar_por_status(itens, status_procurado):
    alvo = _norm(status_procurado)
    # "Assistindo" era o nome antigo do CLI; no web virou "Vendo".
    equivalentes = {"vendo": {"vendo", "assistindo"}, "assistindo": {"vendo", "assistindo"}}
    aceitos = equivalentes.get(alvo, {alvo})
    return [it for it in itens if isinstance(it, dict) and _norm(it.get("status") or "") in aceitos]

def filtrar_por_opiniao(itens, opiniao_procurada):
    alvo = _norm(opiniao_procurada)
    return [it for it in itens if isinstance(it, dict) and _norm(it.get("opiniao") or "") == alvo]

def filtrar_por_comparacao_opiniao(itens, expressao):
    operadores = [">=", "<=", ">", "<", "="]
    operador = None
    opiniao_ref = expressao
    for op in operadores:
        if expressao.startswith(op):
            operador = op
            opiniao_ref = expressao[len(op):].strip()
            break
    if opiniao_ref not in OPINIAO_PRIORIDADES:
        return []
    valor_ref = OPINIAO_PRIORIDADES[opiniao_ref]
    resultados = []
    for item in itens:
        if not isinstance(item, dict) or "opiniao" not in item:
            continue
        opiniao_item = item["opiniao"]
        if opiniao_item not in OPINIAO_PRIORIDADES:
            continue
        valor_item = OPINIAO_PRIORIDADES[opiniao_item]
        if operador == ">":
            if valor_item < valor_ref:
                resultados.append(item)
        elif operador == ">=":
            if valor_item <= valor_ref:
                resultados.append(item)
        elif operador == "<":
            if valor_item > valor_ref:
                resultados.append(item)
        elif operador == "<=":
            if valor_item >= valor_ref:
                resultados.append(item)
        elif operador == "=" or operador is None:
            if valor_item == valor_ref:
                resultados.append(item)
    return resultados

def parse_search_expression(expr_str):
    import shlex
    if not expr_str:
        return {
            "required_tags": set(),
            "excluded_tags": set(),
            "statuses": set(),
            "content_types": set(),
            "opiniao_cmp": None
        }
    CONTENT_TYPES = {"anime", "filme", "manga", "manhwa", "webtoon", "novel"}
    STATUS_SET = {"concluido", "vendo", "cancelado", "dropado", "lendo", "assistir", "ler", "conheco", "assistindo"}
    tokens = shlex.split(expr_str)
    required_tags = set()
    excluded_tags = set()
    content_types = set()
    statuses = set()
    opiniao_cmp = None
    opiniao_map = {k.casefold(): k for k in OPINIAO_PRIORIDADES.keys()}
    i = 0
    while i < len(tokens):
        tk = tokens[i]
        i += 1
        for op in (">=", "<=", ">", "<", "="):
            if tk.startswith(op):
                val = tk[len(op):].strip()
                if not val and i < len(tokens):
                    val = tokens[i]; i += 1
                key = val.casefold()
                if key in opiniao_map:
                    opiniao_cmp = op + opiniao_map[key]
                else:
                    opiniao_cmp = op + val
                tk = None
                break
        if tk is None:
            continue
        if tk.startswith("+") or tk.startswith("-"):
            sign = tk[0]
            val = tk[1:].strip()
            if "|" in val:
                parts = [p.strip().casefold() for p in val.split("|") if p.strip()]
                for p in parts:
                    if p in CONTENT_TYPES:
                        content_types.add(p)
                    elif p in STATUS_SET:
                        statuses.add(p)
                    elif p in opiniao_map:
                        opiniao_cmp = "=" + opiniao_map[p]
                continue
            plain = val.replace("_", " ").strip()
            low = plain.casefold()
            if low in CONTENT_TYPES:
                if sign == "+":
                    content_types.add(low)
                else:
                    excluded_tags.add(f"__conteudo__:{low}")
                continue
            if low in STATUS_SET:
                if sign == "+":
                    statuses.add(low)
                continue
            if low in opiniao_map:
                if sign == "+":
                    opiniao_cmp = "=" + opiniao_map[low]
                continue
            if sign == "+":
                required_tags.add(low)
            else:
                excluded_tags.add(low)
            continue
        plain = tk.replace("_", " ").strip()
        low = plain.casefold()
        if "|" in tk:
            parts = [p.strip().casefold() for p in tk.split("|") if p.strip()]
            for p in parts:
                if p in CONTENT_TYPES:
                    content_types.add(p)
                else:
                    required_tags.add(p)
            continue
        if low in CONTENT_TYPES:
            content_types.add(low)
            continue
        if low in STATUS_SET:
            statuses.add(low)
            continue
        if low in opiniao_map:
            opiniao_cmp = "=" + opiniao_map[low]
            continue
        required_tags.add(low)
    return {
        "required_tags": required_tags,
        "excluded_tags": excluded_tags,
        "statuses": statuses,
        "content_types": content_types,
        "opiniao_cmp": opiniao_cmp
    }

# -------------------------
# Contextos
# -------------------------
class OpenListContext:
    def __init__(self, list_obj, is_waiting=False):
        self.list_obj = list_obj
        self.id = str(list_obj.get("id") or "")
        self.name = list_obj.get("nome") or self.id or "lista"
        self.is_waiting = is_waiting
        self.lines = []
        self.current_display = None
        self.censure = False
        self.last_highlights = []
        self.last_missing = []

    def fetch_and_cache_lines(self):
        if self.is_waiting:
            lines, err = with_minimum_spinner(
                lambda: fetch_wait_lines_request(self.id),
                text=f"Buscando linhas da lista de espera '{self.name}'...",
                min_seconds=0.6
            )
        else:
            lines, err = with_minimum_spinner(
                lambda: fetch_lines_request(self.id),
                text=f"Buscando linhas da lista '{self.name}'...",
                min_seconds=0.6
            )
        if err:
            return False, err
        if not isinstance(lines, list):
            return False, "Resposta inesperada."
        def keyfn(it):
            if isinstance(it, dict):
                return (it.get("nome") or it.get("name") or "").casefold()
            return str(it).casefold()
        self.lines = sorted(lines, key=keyfn)
        return True, None

    def open_item_by_index(self, one_based_index):
        items = None
        if getattr(self, "current_display", None) and getattr(self.current_display, "items", None):
            items = self.current_display.items
        else:
            items = self.lines
        try:
            idx = int(one_based_index)
        except Exception:
            return None, "Índice inválido."
        if idx < 1 or idx > len(items):
            return None, f"Índice fora do intervalo (1..{len(items)})"
        item = items[idx - 1]
        return ItemContext(self, item, idx), None

    def open_item_by_name(self, nome):
        if not isinstance(nome, str) or not nome.strip():
            return None, "Nome inválido."
        nome_normalizado = _norm_command_name(nome)
        exact_match = None
        partial_matches = []
        for idx, item in enumerate(self.lines, start=1):
            if not isinstance(item, dict):
                continue
            item_name = item.get("nome") or item.get("name") or ""
            item_norm = _norm_command_name(item_name)
            if item_norm == nome_normalizado:
                exact_match = (idx, item)
                break
            if nome_normalizado in item_norm:
                partial_matches.append((idx, item))
        if exact_match:
            idx, item = exact_match
            return ItemContext(self, item, idx), None
        if len(partial_matches) == 1:
            idx, item = partial_matches[0]
            return ItemContext(self, item, idx), None
        if len(partial_matches) > 1:
            nomes = [f"{idx}:{item.get('nome') or item.get('name')}" for idx, item in partial_matches[:5]]
            return None, f"Vários itens correspondem a '{nome}': {', '.join(nomes)}"
        return None, f"Nenhum item encontrado com nome '{nome}'."

    def search_items_by_name(self, termo):
        itens = search_items(self.lines, termo)
        titulo = f"RESULTADOS DE BUSCA: \"{termo}\" - {self.name}"
        self.current_display = PaginatedDisplay(itens, titulo, items_per_page=None)
        self.current_display.render_page()

    def show_lines(self, filtro_expresao=None):
        itens = self._visible_lines()
        parsed = parse_search_expression(filtro_expresao) if filtro_expresao else None
        if parsed:
            if parsed["content_types"]:
                allowed = set(parsed["content_types"])
                itens = [it for it in itens if isinstance(it, dict) and it.get("conteudo") and it.get("conteudo").casefold() in allowed]
            if parsed["opiniao_cmp"]:
                itens = filtrar_por_comparacao_opiniao(itens, parsed["opiniao_cmp"])
            if parsed["statuses"]:
                sts = set(parsed["statuses"])
                if "assistindo" in sts:
                    sts.add("vendo")
                if "vendo" in sts:
                    sts.add("assistindo")
                itens = [it for it in itens if isinstance(it, dict) and _norm(it.get("status") or "") in sts]
            if parsed["excluded_tags"]:
                excl = set(parsed["excluded_tags"])
                def has_excluded(it):
                    if not isinstance(it, dict):
                        return False
                    tags = [_norm(t) for t in (it.get("tags") or "").split(",") if t.strip()]
                    for ex in excl:
                        if ex.startswith("__conteudo__:"):
                            need = ex.split(":",1)[1]
                            if (it.get("conteudo") or "").casefold() == need:
                                return True
                        if ex in tags:
                            return True
                    return False
                itens = [it for it in itens if not has_excluded(it)]
            if parsed["required_tags"]:
                req = set(parsed["required_tags"])
                def has_all_required(it):
                    if not isinstance(it, dict):
                        return False
                    tags = [_norm(t) for t in (it.get("tags") or "").split(",") if t.strip()]
                    return {_norm(r) for r in req}.issubset(set(tags))
                itens = [it for it in itens if has_all_required(it)]
        titulo = f"LINHAS DA LISTA: {self.name}"
        if filtro_expresao:
            titulo += f" [Filtro: {filtro_expresao}]"
        self.current_display = PaginatedDisplay(itens, titulo, items_per_page=None)
        self.current_display.render_page()

    def show_tags(self):
        tags = extrair_tags_dos_itens(self.lines)
        self.current_display = PaginatedDisplay(tags, f"TAGS DISPONÍVEIS - {self.name}", items_per_page=None)
        self.current_display.render_page()

    def show_por_tag(self, tag):
        itens = filtrar_por_tag(self.lines, tag)
        self.current_display = PaginatedDisplay(itens, f"ITENS COM TAG: {tag} - {self.name}", items_per_page=None)
        self.current_display.render_page()

    def show_por_status(self, status):
        itens = filtrar_por_status(self.lines, status)
        self.current_display = PaginatedDisplay(itens, f"ITENS {status.capitalize()} - {self.name}", items_per_page=None)
        self.current_display.render_page()

    def show_por_opiniao(self, opiniao):
        itens = filtrar_por_opiniao(self.lines, opiniao)
        self.current_display = PaginatedDisplay(itens, f"ITENS COM OPINIÃO: {opiniao.capitalize()} - {self.name}", items_per_page=None)
        self.current_display.render_page()

    def show_por_content(self, content_type_or_iter):
        if isinstance(content_type_or_iter, str):
            types = {content_type_or_iter.casefold()}
        else:
            types = {t.casefold() for t in content_type_or_iter}
        itens = [it for it in self.lines if isinstance(it, dict) and (it.get("conteudo") or "").casefold() in types]
        caps = ", ".join([t.capitalize() for t in types])
        self.current_display = PaginatedDisplay(itens, f"ITENS ({caps}) - {self.name}", items_per_page=None)
        self.current_display.render_page()

    # ============================================================
    # Funções que vieram do web/Admin
    # ============================================================
    def _visible_lines(self):
        itens = list(self.lines)
        if getattr(self, "censure", False):
            itens = [it for it in itens if not tags_contains(it, "Hentai")]
        return itens

    def toggle_censure(self):
        self.censure = not getattr(self, "censure", False)
        estado = "ligada (Hentai escondido)" if self.censure else "desligada (mostrando tudo)"
        print_info(f"Censura {estado}.")
        self.show_lines()

    def show_por_classe(self, classe):
        alvo = _norm(classe)
        itens = [it for it in self._visible_lines() if _norm(get_classe_extra(it)) == alvo]
        self.current_display = PaginatedDisplay(itens, f"ITENS DA CLASSE {classe} - {self.name}", items_per_page=None)
        self.current_display.render_page()

    def show_highlights(self):
        if self.is_waiting:
            print_warning("Highlights são do banco principal; esta lista é de espera.")
            return
        itens, err = api_json("GET", f"/to_highlight/{self.id}", timeout=8)
        if err:
            print_error(err)
            return
        itens = itens or []
        if getattr(self, "censure", False):
            itens = [it for it in itens
                     if not (get_classe_extra(it) == "Putaria" and _norm(it.get("conteudo") or "") == "manhwa")]
        self.last_highlights = itens
        self.current_display = PaginatedDisplay(itens, f"⏰ VERIFICAÇÕES PENDENTES - {self.name}", items_per_page=None)
        self.current_display.render_page()
        if itens:
            print_info("Use 'verify_highlights <posições>' (ex.: verify_highlights 1,3) ou 'verify_highlights all'.")

    def verify_highlights(self, raw=""):
        if self.is_waiting:
            print_warning("Highlights são do banco principal; esta lista é de espera.")
            return
        itens = getattr(self, "last_highlights", None)
        if not itens:
            self.show_highlights()
            itens = getattr(self, "last_highlights", [])
            if not itens:
                return
            raw = input(color_text("Quais posições marcar como verificadas? (ex.: 1,3 ou all; branco cancela): ", **STYLE["info"])).strip()
        if not raw:
            print_info("Nada marcado.")
            return
        if _norm(raw) in ("all", "todos", "todas"):
            escolhidos = list(itens)
        else:
            posicoes = _parse_positions(raw, len(itens))
            if posicoes is None:
                print_error(f"Posições inválidas. Use números de 1 a {len(itens)}, separados por vírgula.")
                return
            escolhidos = [itens[i - 1] for i in posicoes]
        ok = 0
        for it in escolhidos:
            _, err = api_json("POST", f"/highlighted/{it.get('id')}", timeout=8)
            if err:
                print_error(f"{it.get('nome')}: {err}")
            else:
                ok += 1
        print_success(f"{ok} item(ns) marcado(s) como verificado(s).")
        self.fetch_and_cache_lines()
        self.show_highlights()

    def _fetch_missing(self):
        if self.is_waiting:
            print_warning("Faltantes/correção são do banco principal; esta lista é de espera.")
            return None
        faltantes, err = api_json("GET", f"/linhas/{self.id}/faltantes", timeout=8)
        if err:
            print_error(err)
            return None
        return faltantes or []

    def show_missing(self):
        faltantes = self._fetch_missing()
        if faltantes is None:
            return
        por_id = {str(it.get("id")): it for it in self.lines if isinstance(it, dict)}
        itens = []
        for f in faltantes:
            base = dict(por_id.get(str(f.get("id")), {}))
            base.update({k: v for k, v in f.items() if v is not None})
            falta = []
            if not f.get("imagem_url") or "placeholder" in str(f.get("imagem_url")):
                falta.append("capa")
            if not str(f.get("sinopse") or "").strip():
                falta.append("sinopse")
            if len(f.get("sinonimos") or []) < 3:
                falta.append("sinônimos")
            base["status"] = "falta: " + ", ".join(falta) if falta else base.get("status")
            itens.append(base)
        self.last_missing = itens
        self.current_display = PaginatedDisplay(itens, f"🧩 FALTANTES - {self.name}", items_per_page=None)
        self.current_display.render_page()
        if itens:
            print_info("Use 'fix_missing' para buscar capa/sinopse/sinônimos de todos eles na AniList.")

    def fix_missing(self):
        faltantes = self._fetch_missing()
        if faltantes is None:
            return
        if not faltantes:
            print_success("Nenhum faltante nesta lista. 🎉")
            return
        ids = [f.get("id") for f in faltantes if f.get("id")]
        print_info(f"{len(ids)} item(ns) com algo faltando nesta lista.")
        confirm = input(color_text("Buscar na AniList e preencher o que falta? (s/N): ", **STYLE["highlight"])).strip().lower()
        if confirm != "s":
            print_info("Correção cancelada.")
            return
        total_ok = 0
        erros = []
        for i in range(0, len(ids), 100):
            lote = ids[i:i + 100]
            data, err = api_json("POST", "/admin/bulk-update",
                                 json={"item_ids": lote, "operations": [{"type": "refresh_media"}]},
                                 timeout=300)
            if err:
                print_error(err)
                break
            total_ok += (data or {}).get("updated", 0)
            erros.extend((data or {}).get("errors", []))
        print_success(f"{total_ok} item(ns) atualizado(s).")
        for erro in erros[:10]:
            print_warning(str(erro))
        self.fetch_and_cache_lines()
        self.show_missing()

    def show_stats(self):
        itens = self.lines
        def contar(campo):
            contagem = {}
            for it in itens:
                valor = str(it.get(campo) or "(vazio)")
                contagem[valor] = contagem.get(valor, 0) + 1
            return sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0].casefold()))
        sem_imagem = sum(1 for it in itens if not it.get("imagem_url") or "placeholder" in str(it.get("imagem_url")))
        sem_sinopse = sum(1 for it in itens if not str(it.get("sinopse") or "").strip())
        poucos_sinonimos = sum(1 for it in itens if len(it.get("sinonimos") or []) < 3)
        fancy_header([f"📊 ESTATÍSTICAS - {self.name}"], color="bright_cyan")
        print(color_text(f"  Total: {len(itens)} item(ns)", color="bright_white", style="bright"))
        for titulo, campo in (("Tipo", "conteudo"), ("Status", "status"), ("Opinião", "opiniao")):
            partes = ", ".join(f"{nome}: {qtd}" for nome, qtd in contar(campo))
            print(color_text(f"  {titulo}: {partes}", **STYLE["dim"]))
        classes = {}
        for it in itens:
            classe = get_classe_extra(it)
            if classe:
                classes[classe] = classes.get(classe, 0) + 1
        if classes:
            partes = ", ".join(f"{nome}: {qtd}" for nome, qtd in sorted(classes.items()))
            print(color_text(f"  Classes especiais: {partes}", **STYLE["dim"]))
        print(color_text(f"  Sem capa: {sem_imagem} · Sem sinopse: {sem_sinopse} · Sinônimos < 3: {poucos_sinonimos}", **STYLE["warning"]))

    def export_json(self, filename_arg=None):
        if not getattr(self, "current_display", None):
            return False, "Nenhuma exibição ativa. Use 'show_lines' primeiro."
        items = [it for it in (self.current_display.items or []) if isinstance(it, dict)]
        if not items:
            return False, "Nenhum item visível para exportar."
        return _write_json_export(items, filename_arg, default_name=f"{self.name}.json")

    def bulk_interactive(self):
        """Ação em massa do Admin, sobre a exibição atual (ou a lista toda)."""
        if self.is_waiting:
            print_warning("Ação em massa é do banco principal (Admin). Na espera, use migrate_wait/move.")
            return
        fonte = []
        if getattr(self, "current_display", None):
            fonte = [it for it in (self.current_display.items or []) if isinstance(it, dict)]
        if not fonte:
            fonte = list(self.lines)
        if not fonte:
            print_info("Nenhum item para aplicar ação em massa.")
            return
        fancy_header(["🧰 AÇÃO EM MASSA (Admin)"], color="bright_cyan")
        for idx, it in enumerate(fonte, start=1):
            print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {color_text(it.get('nome') or '', color='bright_white', style='bright')} {color_text('(ID:' + str(it.get('id')) + ')', **STYLE['dim'])}")
        raw = input(color_text("Quais posições? (ex.: 1,3,5 ou all; branco cancela): ", **STYLE["info"])).strip()
        if not raw:
            print_info("Ação em massa cancelada.")
            return
        if _norm(raw) in ("all", "todos", "todas"):
            escolhidos = list(fonte)
        else:
            posicoes = _parse_positions(raw, len(fonte))
            if posicoes is None:
                print_error(f"Posições inválidas. Use números de 1 a {len(fonte)}.")
                return
            escolhidos = [fonte[i - 1] for i in posicoes]
        operacoes = [
            ("Adicionar tags", "add_tags"),
            ("Remover tags", "remove_tags"),
            ("Definir tags (substitui)", "set_tags"),
            ("Definir status", "set_status"),
            ("Definir opinião", "set_opiniao"),
            ("Definir tipo", "set_conteudo"),
            ("Definir episódio/capítulo", "set_episodio"),
            ("Incrementar episódio/capítulo", "increment_episodio"),
            ("Mover para outra lista", "move_to_lista"),
            ("Adicionar a uma sequência", "add_to_sequence"),
            ("Remover de uma sequência", "remove_from_sequence"),
            ("Atualizar capa/sinopse/sinônimos (AniList)", "refresh_media"),
            ("Excluir itens", "delete"),
        ]
        print()
        for idx, (label, _) in enumerate(operacoes, start=1):
            print(color_text(f"{idx} - {label}", color="bright_white", style="bright"))
        escolha = input(color_text("Qual operação? (número): ", **STYLE["info"])).strip()
        if not escolha.isdigit() or not (1 <= int(escolha) <= len(operacoes)):
            print_error("Operação inválida.")
            return
        label, tipo = operacoes[int(escolha) - 1]
        operacao = {"type": tipo}
        if tipo in ("add_tags", "remove_tags", "set_tags"):
            bruto = input(color_text("Tags (separadas por vírgula): ", **STYLE["info"])).strip()
            tags = [t.strip() for t in bruto.split(",") if t.strip()]
            if not tags and tipo != "set_tags":
                print_error("Informe ao menos uma tag.")
                return
            operacao["value"] = tags
        elif tipo in ("set_status", "set_opiniao", "set_conteudo"):
            opcoes = {
                "set_status": ["Vendo", "Lendo", "Assistir", "Ler", "Concluido", "Dropado", "Cancelado", "Conheço"],
                "set_opiniao": ["Favorito", "Muito Bom", "Recomendo", "Bom", "Mediano", "Ruim", "Horrivel", "Não Vi"],
                "set_conteudo": ["Anime", "Filme", "Manga", "Manhwa", "Webtoon", "Novel"],
            }[tipo]
            valor = _choose_option(opcoes, "Novo valor")
            if valor is None:
                return
            operacao["value"] = valor
        elif tipo in ("set_episodio", "increment_episodio"):
            bruto = input(color_text("Valor: ", **STYLE["info"])).strip().replace(",", ".")
            try:
                numero = float(bruto)
            except ValueError:
                print_error("Valor inválido.")
                return
            operacao["value"] = int(numero) if numero.is_integer() else numero
        elif tipo == "move_to_lista":
            listas, err = fetch_lists_request()
            if err:
                print_error(err)
                return
            destino = _choose_from_list([l for l in (listas or []) if str(l.get("id")) != str(self.id)], "Lista destino")
            if destino is None:
                return
            operacao["value"] = destino.get("id")
        elif tipo in ("add_to_sequence", "remove_from_sequence"):
            sequencias, err = fetch_sequences_request()
            if err:
                print_error(err)
                return
            if not sequencias:
                print_info("Nenhuma sequência cadastrada. Use 'create_sequence <nome>'.")
                return
            destino = _choose_from_list(sequencias, "Sequência")
            if destino is None:
                return
            operacao["value"] = destino.get("id")
        nomes = ", ".join(str(it.get("nome")) for it in escolhidos[:5])
        if len(escolhidos) > 5:
            nomes += f" e mais {len(escolhidos) - 5}"
        print_warning(f"{label} em {len(escolhidos)} item(ns): {nomes}")
        confirm = input(color_text("Confirmar? (s/N): ", **STYLE["highlight"])).strip().lower()
        if confirm != "s":
            print_info("Ação em massa cancelada.")
            return
        ids = [it.get("id") for it in escolhidos]
        data, err = api_json("POST", "/admin/bulk-update",
                             json={"item_ids": ids, "operations": [operacao]},
                             timeout=300 if tipo == "refresh_media" else 60)
        if err:
            print_error(err)
            return
        print_success(f"{(data or {}).get('updated', 0)} item(ns) atualizado(s).")
        for erro in (data or {}).get("errors", [])[:10]:
            print_warning(str(erro))
        self.fetch_and_cache_lines()
        self.show_lines()

    def export_current_display(self, filename_arg=None):
        if not getattr(self, "current_display", None):
            return False, "Nenhuma exibição ativa. Use 'show_lines' primeiro."
        items = list(self.current_display.items or [])
        if not items:
            return False, "Nenhum item visível para exportar."
        default_fname = f"{self.name}.xlsx"
        if filename_arg:
            filename = filename_arg.strip()
        else:
            raw = input(color_text(f"Nome do arquivo (enter={default_fname}): ", **STYLE["info"])).strip()
            filename = raw or default_fname
        if not filename.lower().endswith(".xlsx"):
            filename = filename + ".xlsx"

        def ask_opt(prompt, default=True):
            yn = "Y/n" if default else "y/N"
            raw = input(color_text(f"{prompt} [{yn}]: ", **STYLE["info"])).strip().lower()
            if raw == "":
                return default
            return raw[0] == "y"

        opts = {
            "id": ask_opt("Incluir ID?", True),
            "nome": ask_opt("Incluir Nome?", True),
            "sinonimos": ask_opt("Incluir Sinônimos?", True),
            "tag": ask_opt("Incluir Tag?", True),
            "opiniao": ask_opt("Incluir Opinião?", True),
            "episodio": ask_opt("Incluir Ep/Cap?", True),
            "status": ask_opt("Incluir Status?", True),
            "sinopse": ask_opt("Incluir Sinopse?", True),
            "conteudo": ask_opt("Incluir Conteúdo?", True),
            "image": ask_opt("Incluir Imagem (URL)?", True),
        }

        color_map = {}
        used = set()
        def rand_color():
            while True:
                r = random.randint(0, 200)
                g = random.randint(0, 200)
                b = random.randint(0, 200)
                hexc = "{:02X}{:02X}{:02X}".format(r, g, b)
                if hexc not in used:
                    used.add(hexc)
                    return "FF" + hexc
        for it in items:
            key = str(it.get("id", str(id(it)))) if isinstance(it, dict) else str(it)
            color_map[key] = rand_color()

        header_keys = []
        if opts["id"]: header_keys.append("ID")
        if opts["nome"]: header_keys.append("Nome")
        if opts["sinonimos"]: header_keys.append("Sinonimos")
        if opts["tag"]: header_keys.append("Tag")
        if opts["opiniao"]: header_keys.append("Opinião")
        if opts["episodio"]: header_keys.append("Ep/Cap")
        if opts["status"]: header_keys.append("Status")
        if opts["sinopse"]: header_keys.append("Sinopse")
        if opts["conteudo"]: header_keys.append("Conteudo")
        if opts["image"]: header_keys.append("Imagem")

        wb = Workbook()
        ws = wb.active
        ws.title = "Export"
        ws.append(header_keys)

        total = len(items)
        current = 0

        for it in items:
            key = str(it.get("id", str(id(it)))) if isinstance(it, dict) else str(it)
            bg = color_map.get(key, "FFDDDDDD")
            tags_field = ""
            if isinstance(it, dict):
                tags_field = it.get("tags") or ""
            if tags_field:
                tags = [t.strip() for t in tags_field.split(",") if t.strip()]
                if not tags:
                    tags = [""]
            else:
                tags = [""]

            for tag in tags:
                row = []
                if opts["id"]:
                    row.append(it.get("id") if isinstance(it, dict) else "")
                if opts["nome"]:
                    row.append(it.get("nome") if isinstance(it, dict) else str(it))
                if opts["sinonimos"]:
                    val = ""
                    if isinstance(it, dict):
                        s = it.get("sinonimos")
                        if isinstance(s, (list, tuple)):
                            val = "; ".join(s)
                        else:
                            val = s or ""
                    row.append(val)
                if opts["tag"]:
                    row.append(tag)
                if opts["opiniao"]:
                    row.append(it.get("opiniao") if isinstance(it, dict) else "")
                if opts["episodio"]:
                    row.append(it.get("episodio") if isinstance(it, dict) else "")
                if opts["status"]:
                    row.append(it.get("status") if isinstance(it, dict) else "")
                if opts["sinopse"]:
                    row.append(it.get("sinopse") if isinstance(it, dict) else "")
                if opts["conteudo"]:
                    row.append(it.get("conteudo") if isinstance(it, dict) else "")
                if opts["image"]:
                    row.append(it.get("imagem_url") if isinstance(it, dict) else "")

                ws.append(row)
                last_row_idx = ws.max_row
                fill = PatternFill(start_color=bg, end_color=bg, fill_type="solid")
                for col_idx in range(1, len(header_keys) + 1):
                    cell = ws.cell(row=last_row_idx, column=col_idx)
                    cell.fill = fill

            current += 1
            pct = int((current / total) * 100)
            sys.stdout.write(color_text(f"\rExportando... {current}/{total} ({pct}%)", **STYLE["info"]))
            sys.stdout.flush()

        wb.save(filename)
        print()
        return True, f"Arquivo salvo: {os.path.abspath(filename)}"

    # ============================================================
    # Criação interativa de linha (CORRIGIDA E ESTILIZADA)
    # ============================================================

    def interactive_create_line(self, nome, is_waiting=False):
        """
        Realiza o fluxo interativo de criação de uma nova linha.
        USANDO TAGS DO ARQUIVO LOCAL (não busca do banco).
        """
        
        # 1) Usar tags do arquivo local
        all_tags = get_all_tags_flat()
        
        # 2) Exibir tags em colunas (5 colunas)
        fancy_header([f"📝 CRIANDO NOVA LINHA: {nome}"], color="bright_yellow")
        print(color_text("\n📋 TAGS DISPONÍVEIS (do sistema):", **STYLE["info"]))
        print(color_text("-" * 80, **STYLE["dim"]))
        
        # Pergunta tags
        print_tags_table(all_tags)
        print(color_text("-" * 80, **STYLE["dim"]))
        tag_choice = input(color_text("Quais tags essa linha vai ter? (números ou nomes, separados por vírgula, ou deixe em branco): ", **STYLE["info"])).strip()
        selected_tags = []
        if tag_choice:
            sorted_tags = sorted(all_tags)
            for part in tag_choice.split(','):
                part = part.strip()
                if not part:
                    continue
                if part.isdigit():
                    idx = int(part) - 1
                    if 0 <= idx < len(sorted_tags):
                        selected_tags.append(sorted_tags[idx])
                    else:
                        print(color_text(f"⚠️ Número {part} inválido (fora do range). Ignorando.", **STYLE["warning"]))
                else:
                    # nome de tag (do sistema ou personalizada, igual ao Admin)
                    known = next((t for t in all_tags if _norm(t) == _norm(part)), None)
                    selected_tags.append(known or part)
            if selected_tags:
                print(color_text(f"✅ Tags selecionadas: {', '.join(selected_tags)}", **STYLE["success"]))
            else:
                print(color_text("ℹ️ Nenhuma tag válida selecionada.", **STYLE["dim"]))
        
        tags_str = ", ".join(selected_tags) if selected_tags else ""
        input(color_text("\nPressione ENTER para continuar...", **STYLE["dim"]))

        # 3) Tipo de mídia
        fancy_header([f"🎬 TIPO DE MÍDIA para '{nome}'"], color="bright_cyan")
        media_options = [
            ("Anime", "Anime"),
            ("Filme", "Filme"),
            ("Manga", "Manga"),
            ("Manhwa", "Manhwa"),
            ("Webtoon", "Webtoon"),
            ("Novel", "Novel")
        ]
        for i, (label, _) in enumerate(media_options, 1):
            print(color_text(f"{i} - {label}", color="bright_white", style="bright"))
        while True:
            choice = input(color_text("Escolha o tipo (número): ", **STYLE["info"])).strip()
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(media_options):
                    conteudo = media_options[idx][1]
                    break
            print(color_text("Opção inválida. Tente novamente.", **STYLE["error"]))

        # 4) Status (baseado no tipo)
        fancy_header([f"📊 STATUS para '{nome}'"], color="bright_magenta")
        if conteudo in ["Anime", "Filme"]:
            status_options = [
                ("Vendo", "Vendo"),
                ("Concluído", "Concluido"),
                ("Assistir", "Assistir"),
                ("Cancelado", "Cancelado"),
                ("Dropado", "Dropado"),
                ("Conheço", "Conheço")
            ]
        else:
            status_options = [
                ("Lendo", "Lendo"),
                ("Concluído", "Concluido"),
                ("Ler", "Ler"),
                ("Cancelado", "Cancelado"),
                ("Dropado", "Dropado"),
                ("Conheço", "Conheço")
            ]
        for i, (label, _) in enumerate(status_options, 1):
            print(color_text(f"{i} - {label}", color="bright_white", style="bright"))
        while True:
            choice = input(color_text("Escolha o status (número): ", **STYLE["info"])).strip()
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(status_options):
                    status = status_options[idx][1]
                    break
            print(color_text("Opção inválida. Tente novamente.", **STYLE["error"]))

        # 5) Episódio/Capítulo
        fancy_header([f"📖 EPISÓDIO/CAPÍTULO para '{nome}'"], color="bright_green")
        episodio_input = input(color_text("Em qual episódio/capítulo você parou? (deixe em branco se não aplicável): ", **STYLE["info"])).strip()
        episodio = None
        if episodio_input:
            try:
                episodio = int(episodio_input)
            except ValueError:
                try:
                    episodio = float(episodio_input)
                except ValueError:
                    print(color_text("⚠️ Valor inválido. Será salvo como vazio.", **STYLE["warning"]))
                    episodio = None

        # 6) Opinião
        fancy_header([f"⭐ OPINIÃO sobre '{nome}'"], color="bright_yellow")
        opiniao_options = [
            ("Favorito", "Favorito"),
            ("Muito Bom", "Muito Bom"),
            ("Recomendo", "Recomendo"),
            ("Bom", "Bom"),
            ("Mediano", "Mediano"),
            ("Ruim", "Ruim"),
            ("Horrível", "Horrivel"),
            ("Não Vi", "Não Vi")
        ]
        for i, (label, _) in enumerate(opiniao_options, 1):
            print(color_text(f"{i} - {label}", color="bright_white", style="bright"))
        while True:
            choice = input(color_text("Escolha a opinião (número): ", **STYLE["info"])).strip()
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(opiniao_options):
                    opiniao = opiniao_options[idx][1]
                    break
            print(color_text("Opção inválida. Tente novamente.", **STYLE["error"]))

        # 7) Alias (opcional)
        fancy_header([f"🏷️ ALIAS para '{nome}'"], color="bright_cyan")
        alias = input(color_text("Alias/apelido (deixe em branco se não tiver): ", **STYLE["info"])).strip() or None

        # 8) Confirmar e enviar
        fancy_header(["📋 RESUMO DA CRIAÇÃO"], color="bright_cyan")
        print(color_text(f"📌 Nome: {nome}", color="bright_white", style="bright"))
        print(color_text(f"🏷️ Tags: {tags_str or '(nenhuma)'}", **STYLE["dim"]))
        print(color_text(f"📺 Tipo: {conteudo}", color="bright_cyan", style="bright"))
        print(color_text(f"📊 Status: {status}", **STYLE["info"]))
        print(color_text(f"📖 Episódio/Cap: {episodio if episodio is not None else '(não informado)'}", **STYLE["dim"]))
        print(color_text(f"⭐ Opinião: {opiniao}", color="bright_yellow", style="bright"))
        if alias:
            print(color_text(f"🏷️ Alias: {alias}", **STYLE["dim"]))
        print(color_text("=" * 80, **STYLE["dim"]))
        confirm = input(color_text("Criar esta linha? (s/N): ", **STYLE["highlight"])).strip().lower()
        if confirm != 's':
            print(color_text("❌ Criação cancelada.", **STYLE["error"]))
            return

        # 9) Enviar para o servidor
        payload = {
            "lista_id": int(self.id),
            "nome": nome,
            "tags": tags_str,
            "conteudo": conteudo,
            "status": status,
            "episodio": episodio,
            "opiniao": opiniao,
            "alias": alias
        }
        
        if is_waiting:
            url = f"{API_BASE.rstrip('/')}/wait/linhas"
        else:
            url = f"{API_BASE.rstrip('/')}/linhas"

        try:
            print(color_text("\n⏳ Enviando para o servidor...", **STYLE["info"]))
            r = api_request("POST", url, json=payload, timeout=8)
            if r.status_code >= 400:
                print(color_text(f"❌ Erro ao criar linha: {r.status_code} - {r.text}", **STYLE["error"]))
            else:
                print(color_text("✅ Linha criada com sucesso!", **STYLE["success"]))
                if not is_waiting:
                    created = r.json()
                    line_id = created.get("id")
                    if line_id:
                        print(color_text("⏳ Buscando dados do AniList para imagem, sinopse e sinônimos...", **STYLE["info"]))
                        ok, err = enrich_created_line_from_anilist(
                            line_id,
                            nome,
                            conteudo,
                            is_waiting=is_waiting,
                        )
                        if not ok:
                            print(color_text(f"⚠️ Não foi possível enriquecer a linha no momento: {err}", **STYLE["warning"]))
                self.fetch_and_cache_lines()
                self.show_lines()
        except Exception as e:
            print(color_text(f"❌ Erro de rede: {e}", **STYLE["error"]))

    def _print_tags_table(self, tags):
        """Exibe tags em 3 colunas com numeração."""
        if not tags:
            print(color_text("Nenhuma tag encontrada no sistema.", **STYLE["dim"]))
            return
        cols = 3
        rows = (len(tags) + cols - 1) // cols
        for r in range(rows):
            line = ""
            for c in range(cols):
                idx = r + c * rows
                if idx < len(tags):
                    tag = tags[idx]
                    display_tag = tag[:18] + ".." if len(tag) > 18 else tag
                    num = color_text(f"{idx+1:2d}", **STYLE["number"])
                    line += f"{num} - {display_tag:20s}"
                else:
                    line += " " * 24
            print(line)

    def test_api_image(self, nome):
        """Busca imagens para um título via API AniList e exibe os links."""
        if not nome or not nome.strip():
            print_error("Digite um nome para buscar.")
            return

        # Determina o tipo baseado no contexto? Vamos perguntar.
        print(color_text("📸 Buscando imagens para:", **STYLE["info"]))
        print(color_text(f"   Título: {nome}", color="bright_white", style="bright"))

        # Pergunta o tipo de mídia
        media_options = [
            ("Anime", "anime"),
            ("Manga", "manga"),
        ]
        print(color_text("\nEscolha o tipo de mídia:", **STYLE["info"]))
        for i, (label, _) in enumerate(media_options, 1):
            print(color_text(f"{i} - {label}", color="bright_white", style="bright"))
        while True:
            choice = input(color_text("Número (1-2): ", **STYLE["info"])).strip()
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(media_options):
                    media_type = media_options[idx][1]
                    break
            print_error("Opção inválida. Digite 1 para Anime ou 2 para Manga.")

        # Chamar a API
        url = f"{API_BASE.rstrip('/')}/search_images"
        params = {"q": nome, "type": media_type}
        try:
            resp = api_request("GET", url, params=params, timeout=10)
            if resp.status_code != 200:
                print_error(f"Erro na API: {resp.status_code} - {resp.text}")
                return

            data = resp.json()
            if data.get("error"):
                print_error(f"Erro: {data['error']}")
                return

            image_urls = data.get("image_urls", [])
            if not image_urls:
                print_warning(f"Nenhuma imagem encontrada para '{nome}' ({media_type}).")
                return

            # Exibir resultados
            fancy_header([f"📸 IMAGENS ENCONTRADAS - {nome} ({media_type.upper()})"], color="bright_cyan")
            print(color_text(f"  Total: {len(image_urls)} imagem(ens)", **STYLE["info"]))
            print(color_text("-" * 80, **STYLE["dim"]))

            for idx, url in enumerate(image_urls, 1):
                # Exibe número e URL com cor
                num = color_text(f"{idx:2d}.", **STYLE["number"])
                link = color_text(url, color="bright_blue")
                print(f"  {num} {link}")

            print(color_text("-" * 80, **STYLE["dim"]))
            print(color_text("  Use a URL desejada ao criar/editar a linha (campo imagem_url).", **STYLE["dim"]))

        except requests.exceptions.RequestException as e:
            print_error(f"Erro de rede: {e}")
        except Exception as e:
            print_error(f"Erro inesperado: {e}")

class ItemContext:
    def __init__(self, parent_ctx, item, idx_in_view):
        self.parent = parent_ctx
        self.item = dict(item) if isinstance(item, dict) else {"nome": str(item)}
        self.index_in_view = int(idx_in_view)
        self.name = str(self.item.get("id") or self.item.get("nome") or f"item{self.index_in_view}")
        self.modified = False

    def show_details(self):
        i = self.item
        clear_screen()
        
        # Cores suaves
        label_color = "bright_black"  # Cinza claro para os rótulos
        value_color = "white"         # Branco para os valores
        header_color = "bright_cyan"  # Ciano suave para o cabeçalho
        
        # ====== CABEÇALHO ======
        print(color_text("═" * 80, color="bright_black", style="dim"))
        print(color_text(f"  📌 ITEM #{self.index_in_view}  |  ID: {i.get('id')}", color=header_color, style="bright"))
        print(color_text("═" * 80, color="bright_black", style="dim"))
        
        # ====== LINHA 1: Nome ======
        print(f"  {color_text('Nome:', color=label_color)}  {color_text(i.get('nome') or 'N/A', color=value_color, style='bright')}")
        if i.get('alias'):
            print(f"  {color_text('Alias:', color=label_color)}  {color_text(i.get('alias'), color=value_color)}")
        classe = get_classe_extra(i)
        if classe:
            print(f"  {color_text('Classe:', color=label_color)}  {color_text(classe, color='bright_magenta', style='bright')}")
        if i.get('last_highlight') or i.get('created_at'):
            print(f"  {color_text('Último check:', color=label_color)}  {color_text(i.get('last_highlight') or '-', color=value_color)}  |  {color_text('Criado em:', color=label_color)}  {color_text(i.get('created_at') or '-', color=value_color)}")
        
        # ====== LINHA 2: Conteúdo + Status + Opinião ======
        conteudo = i.get('conteudo') or 'N/A'
        status = i.get('status') or 'N/A'
        opiniao = i.get('opiniao') or 'N/A'
        
        # Cor do conteúdo
        conteudo_color = "bright_cyan" if conteudo.lower() in ["anime", "filme"] else "bright_green"
        
        # Cor do status
        status_color = "bright_green" if status.lower() in ["concluido", "finished"] else "bright_yellow"
        if status.lower() in ["dropado", "cancelado"]:
            status_color = "bright_red"
        
        # Cor da opinião
        opiniao_color = "white"
        if opiniao == "Favorito":
            opiniao_color = "bright_magenta"
        elif opiniao in ["Muito Bom", "Recomendo"]:
            opiniao_color = "bright_green"
        
        print(f"  {color_text('Conteúdo:', color=label_color)}  {color_text(conteudo, color=conteudo_color, style='bright')}  |  {color_text('Status:', color=label_color)}  {color_text(status, color=status_color, style='bright')}  |  {color_text('Opinião:', color=label_color)}  {color_text(opiniao, color=opiniao_color, style='bright')}")
        
        # ====== LINHA 3: Episódio/Capítulo ======
        episodio = i.get('episodio')
        episodio_str = str(episodio) if episodio is not None else 'N/A'
        print(f"  {color_text('Episódio/Capítulo:', color=label_color)}  {color_text(episodio_str, color=value_color, style='bright')}")
        
        # ====== LINHA 4: Tags ======
        tags = i.get('tags') or ''
        if tags:
            # Colore cada tag individualmente
            tag_list = [t.strip() for t in tags.split(',') if t.strip()]
            colored_tags = []
            for tag in tag_list:
                # Cores aleatórias mas suaves para tags
                tag_colors = ["bright_cyan", "bright_green", "bright_yellow", "bright_magenta", "bright_blue"]
                tag_color = tag_colors[hash(tag) % len(tag_colors)]
                colored_tags.append(color_text(tag, color=tag_color, style="bright"))
            tags_display = "  ".join(colored_tags)
        else:
            tags_display = color_text("(nenhuma)", color="bright_black")
        
        print(f"  {color_text('Tags:', color=label_color)}  {tags_display}")
        
        # ====== LINHA 5: Sinônimos ======
        sinonimos = i.get('sinonimos')
        if sinonimos:
            if isinstance(sinonimos, list):
                sinonimos_str = "  ".join(sinonimos)
            else:
                sinonimos_str = str(sinonimos)
        else:
            sinonimos_str = color_text("(nenhum)", color="bright_black")
        print(f"  {color_text('Sinônimos:', color=label_color)}  {color_text(sinonimos_str, color=value_color)}")
        
        # ====== LINHA 6: Imagem URL ======
        imagem = i.get('imagem_url') or i.get('image') or ''
        if imagem:
            # Mostra a URL encurtada visualmente mas mantém o texto completo
            display_url = imagem
            print(f"  {color_text('Imagem:', color=label_color)}  {color_text(display_url, color='bright_blue')}")
        else:
            print(f"  {color_text('Imagem:', color=label_color)}  {color_text('(nenhuma)', color='bright_black')}")
        
        # ====== LINHA 7: Sinopse ======
        sinopse = i.get('sinopse') or ''
        print(f"  {color_text('Sinopse:', color=label_color)}")
        if sinopse:
            # Quebra a sinopse em linhas de 76 caracteres
            lines = []
            for j in range(0, len(sinopse), 76):
                lines.append(f"    {sinopse[j:j+76]}")
            for line in lines:
                print(color_text(line, color=value_color))
        else:
            print(f"    {color_text('(sem sinopse)', color='bright_black')}")
        
        # ====== RODAPÉ ======
        print(color_text("═" * 80, color="bright_black", style="dim"))
        print(color_text("  Comandos: next | prev | edit | save | refresh | delete | check | back", color="bright_black", style="dim"))
        print(color_text("            show_sequences | sequence_add | sequence_remove | fix_media | search_image | translate_sinopse", color="bright_black", style="dim"))
        print(color_text("═" * 80, color="bright_black", style="dim"))

    def edit_field(self, field, new_value):
        field = field.strip().lower()
        if not field:
            return "Campo inválido."
        aliases = {
            "ep": "episodio",
            "episode": "episodio",
            "image": "imagem_url",
            "imagem": "imagem_url",
            "sinonyms": "sinonimos",
            "sinonym": "sinonimos",
            "name": "nome",
        }
        field = aliases.get(field, field)
        editaveis = ("nome", "alias", "conteudo", "status", "episodio", "opiniao",
                     "tags", "sinopse", "imagem_url", "sinonimos")
        if field not in editaveis:
            return f"Campo '{field}' não editável. Campos: {', '.join(editaveis)}."
        if field == "sinonimos":
            separador = ";" if ";" in new_value else ","
            new_value = [parte.strip() for parte in new_value.split(separador) if parte.strip()]
        elif new_value.strip() in ("-", "none", "null", "limpar"):
            new_value = None if field in ("alias", "episodio") else ""
        self.item[field] = new_value
        self.modified = True
        return f"Campo '{field}' atualizado localmente. Use 'save' para gravar."

    def interactive_edit(self):
        editable = ["nome","alias","conteudo","status","episodio","opiniao","tags","sinopse","imagem_url","sinonimos"]
        print(color_text("Modo interativo — deixe em branco para manter o valor atual.", **STYLE["info"]))
        for f in editable:
            cur = self.item.get(f, "")
            raw = input(color_text(f"{f} (atual: {cur}) => ", **STYLE["info"])).rstrip("\n")
            if raw != "":
                if raw.strip() in ("-", "none", "null", "limpar"):
                    self.item[f] = None if f in ("alias", "episodio") else ""
                elif f == "sinonimos":
                    separador = ";" if ";" in raw else ","
                    self.item[f] = [parte.strip() for parte in raw.split(separador) if parte.strip()]
                else:
                    self.item[f] = raw
                self.modified = True
        return "Edição local concluída."

    def save(self):
        if "id" not in self.item:
            return False, "Item sem ID, não é possível salvar."
        tags_value = self.item.get("tags")
        if isinstance(tags_value, (list, tuple)):
            tags_value = ", ".join(str(x).strip() for x in tags_value if x is not None)
        episodio_value = self.item.get("episodio")
        if isinstance(episodio_value, str):
            episodio_value = episodio_value.strip()
            if episodio_value in ("", "-", "none", "null"):
                episodio_value = None
            else:
                try:
                    episodio_value = int(episodio_value)
                except ValueError:
                    try:
                        episodio_value = float(episodio_value)
                    except ValueError:
                        return False, "Episódio/capítulo inválido."
        sinonimos = self.item.get("sinonimos") or []
        if isinstance(sinonimos, str):
            sinonimos = [parte.strip() for parte in sinonimos.replace(";", ",").split(",") if parte.strip()]
        core = {
            "nome": self.item.get("nome"),
            "alias": self.item.get("alias"),
            "conteudo": self.item.get("conteudo"),
            "status": self.item.get("status"),
            "episodio": episodio_value,
            "opiniao": self.item.get("opiniao"),
            "tags": tags_value,
        }
        if self._is_waiting():
            payload = dict(core)
            payload["sinopse"] = self.item.get("sinopse") or ""
            payload["imagem_url"] = self.item.get("imagem_url") or ""
            payload["sinonimos"] = sinonimos
            _, err = api_json("PUT", f"/wait/linhas/{self.item['id']}", json=payload, timeout=8)
            if err:
                return False, err
        else:
            # No principal cada parte tem sua rota: núcleo, detalhes e capa.
            _, err = api_json("PUT", f"/linhas/{self.item['id']}", json=core, timeout=8)
            if err:
                return False, err
            _, err = api_json("PUT", f"/linhas/{self.item['id']}/details",
                              json={"sinopse": self.item.get("sinopse") or "", "sinonimos": sinonimos},
                              timeout=8)
            if err:
                return False, f"Núcleo salvo, mas detalhes falharam: {err}"
            imagem = str(self.item.get("imagem_url") or "").strip()
            if imagem:
                _, err = api_json("PUT", f"/linhas/{self.item['id']}/imagem",
                                  json={"imagem_url": imagem}, timeout=8)
                if err:
                    return False, f"Núcleo/detalhes salvos, mas a capa falhou: {err}"
        self.modified = False
        return True, f"Salvo com sucesso: {self.item['id']}"

    def refresh(self):
        if "id" not in self.item:
            return False, "Item sem ID."
        # Não há GET de item solto: recarrega a lista do pai e acha o item.
        ok, err = self.parent.fetch_and_cache_lines()
        if not ok:
            return False, err or "Erro ao recarregar a lista."
        for linha in self.parent.lines:
            if str(linha.get("id")) == str(self.item.get("id")):
                self.item = dict(linha)
                self.modified = False
                return True, "Dados atualizados do servidor."
        return False, "Item não encontrado mais na lista (foi excluído/movido?)."

    def delete(self):
        if "id" not in self.item:
            return False, "Item sem ID."
        path = f"/wait/linhas/{self.item['id']}" if self._is_waiting() else f"/linhas/{self.item['id']}"
        _, err = api_json("DELETE", path, timeout=8)
        if err:
            return False, err
        return True, "Excluído com sucesso."

    def check(self):
        if "id" not in self.item:
            return False, "Item sem ID."
        if self._is_waiting():
            return False, "Highlight é do banco principal; este item é de espera."
        data, err = api_json("POST", f"/highlighted/{self.item['id']}", timeout=8)
        if err:
            return False, err
        if isinstance(data, dict) and data.get("last_highlight"):
            self.item["last_highlight"] = data["last_highlight"]
        return True, "Highlight atualizado com sucesso."

    # ============================================================
    # Sequências / correção / tradução (funções que vieram do web)
    # ============================================================
    def _is_waiting(self):
        return bool(getattr(self.parent, "is_waiting", False))

    def show_sequences(self):
        if self._is_waiting():
            print_warning("Sequências são do banco principal; este item é de espera.")
            return
        data, err = api_json("GET", f"/linhas/{self.item.get('id')}/sequencias", timeout=8)
        if err:
            print_error(err)
            return
        sequencias = (data or {}).get("sequencias", [])
        fancy_header([f"🔗 SEQUÊNCIAS DE '{self.item.get('nome')}'"], color="bright_cyan")
        if not sequencias:
            print_info("Este item não está em nenhuma sequência.")
            return
        for seq in sequencias:
            print(f"{color_text(str(seq.get('id')).rjust(3), **STYLE['number'])}. {color_text(seq.get('nome') or '', color='bright_white', style='bright')} {color_text('(ordem ' + str(seq.get('ordem')) + ')', **STYLE['dim'])}")

    def sequence_add(self):
        if self._is_waiting():
            print_warning("Sequências são do banco principal; este item é de espera.")
            return
        sequencias, err = fetch_sequences_request()
        if err:
            print_error(err)
            return
        if not sequencias:
            print_info("Nenhuma sequência cadastrada. Use 'create_sequence <nome>' no menu principal.")
            return
        destino = _choose_from_list(sequencias, "Adicionar a qual sequência?")
        if destino is None:
            return
        _, err = api_json("POST", f"/sequencias/{destino.get('id')}/itens",
                          json={"linha_id": self.item.get("id")}, timeout=8)
        if err:
            print_error(err)
            return
        print_success(f"Adicionado a '{destino.get('nome')}'.")

    def sequence_remove(self):
        if self._is_waiting():
            print_warning("Sequências são do banco principal; este item é de espera.")
            return
        data, err = api_json("GET", f"/linhas/{self.item.get('id')}/sequencias", timeout=8)
        if err:
            print_error(err)
            return
        sequencias = (data or {}).get("sequencias", [])
        if not sequencias:
            print_info("Este item não está em nenhuma sequência.")
            return
        destino = _choose_from_list(sequencias, "Remover de qual sequência?")
        if destino is None:
            return
        _, err = api_json("DELETE", f"/sequencias/{destino.get('id')}/itens/{self.item.get('id')}", timeout=8)
        if err:
            print_error(err)
            return
        print_success(f"Removido de '{destino.get('nome')}'.")

    def fix_media(self):
        """Igual ao corrigirItem do web: só preenche capa/sinopse/sinônimos que faltam."""
        if self._is_waiting():
            print_warning("Correção pela AniList é do banco principal; este item é de espera.")
            return False, "Item de espera."
        data, err = api_json("POST", "/admin/bulk-update",
                             json={"item_ids": [self.item.get("id")],
                                   "operations": [{"type": "refresh_media"}]},
                             timeout=120)
        if err:
            return False, err
        if (data or {}).get("errors"):
            return False, "; ".join(str(e) for e in data["errors"])
        if not (data or {}).get("updated"):
            return True, "Nada faltando (ou a AniList não retornou dados novos)."
        ok, msg = self.refresh()
        return True, "Capa/sinopse/sinônimos atualizados." if ok else f"Atualizado, mas não recarreguei: {msg}"

    def search_image_and_set(self):
        nome = self.item.get("nome") or ""
        media_type = "anime" if _norm(self.item.get("conteudo") or "") in ("anime", "filme") else "manga"
        data, err = api_json("GET", "/search_images", params={"q": nome, "type": media_type}, timeout=15)
        if err:
            print_error(err)
            return
        urls = (data or {}).get("image_urls", [])
        fancy_header([f"📸 CAPAS PARA '{nome}'"], color="bright_cyan")
        for idx, url in enumerate(urls, start=1):
            print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {color_text(url, color='bright_blue')}")
        if not urls:
            print_warning("Nenhuma capa encontrada na AniList.")
        escolha = input(color_text("Número da capa, uma URL colada, ou branco cancela: ", **STYLE["info"])).strip()
        if not escolha:
            print_info("Cancelado.")
            return
        if escolha.isdigit() and 1 <= int(escolha) <= len(urls):
            nova_url = urls[int(escolha) - 1]
        elif escolha.startswith(("http://", "https://")):
            nova_url = escolha
        else:
            print_error("Escolha inválida.")
            return
        if self._is_waiting():
            _, err = api_json("PUT", f"/wait/linhas/{self.item.get('id')}",
                              json={"imagem_url": nova_url}, timeout=8)
        else:
            _, err = api_json("PUT", f"/linhas/{self.item.get('id')}/imagem",
                              json={"imagem_url": nova_url}, timeout=8)
        if err:
            print_error(err)
            return
        self.item["imagem_url"] = nova_url
        print_success("Capa atualizada.")

    def translate_sinopse(self):
        sinopse = str(self.item.get("sinopse") or "").strip()
        if not sinopse:
            print_warning("Este item não tem sinopse para traduzir.")
            return
        data, err = api_json("POST", "/translate", json={"text": sinopse, "target_lang": "pt"}, timeout=30)
        if err:
            print_error(err)
            return
        traducao = (data or {}).get("traducao") or ""
        if not traducao:
            print_warning("A tradução voltou vazia.")
            return
        fancy_header(["🌐 SINOPSE TRADUZIDA"], color="bright_cyan")
        for j in range(0, len(traducao), 76):
            print(color_text(f"    {traducao[j:j + 76]}", color="white"))
        confirm = input(color_text("Substituir a sinopse pela tradução e salvar? (s/N): ", **STYLE["highlight"])).strip().lower()
        if confirm != "s":
            print_info("Tradução não salva.")
            return
        self.item["sinopse"] = traducao
        self.modified = True
        ok, msg = self.save()
        if ok:
            print_success("Sinopse traduzida e salva.")
        else:
            print_error(f"Erro ao salvar: {msg}")

    def open_adjacent(self, offset):
        target_idx = self.index_in_view - 1 + offset
        items = self.parent.current_display.items if getattr(self.parent, "current_display", None) else self.parent.lines
        if target_idx < 0 or target_idx >= len(items):
            return None
        return ItemContext(self.parent, items[target_idx], target_idx + 1)

# -------------------------
# Funções de abertura e criação de listas
# -------------------------
def cmd_open_list(raw_name, is_waiting=False):
    key = raw_name.strip()
    key_norm = _norm_command_name(key)
    if is_waiting:
        (listas, err) = with_minimum_spinner(
            lambda: fetch_wait_lists_request(),
            text=f"Procurando lista de espera '{key}'...",
            min_seconds=0.6
        )
    else:
        (listas, err) = with_minimum_spinner(
            lambda: fetch_lists_request(),
            text=f"Procurando lista '{key}'...",
            min_seconds=0.6
        )
    if err:
        fancy_header([f"❌ Erro: {err}"], color="bright_red")
        return None
    match = None
    partial_matches = []
    for item in listas or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("id")) == key:
            match = item
            break
        nome = item.get("nome") or ""
        nome_norm = _norm_command_name(nome)
        if nome_norm == key_norm:
            match = item
            break
        if key_norm and key_norm in nome_norm:
            partial_matches.append(item)
    if not match:
        if len(partial_matches) == 1:
            match = partial_matches[0]
        elif len(partial_matches) > 1:
            nomes = [item.get('nome') or str(item.get('id')) for item in partial_matches[:5]]
            fancy_header([f"⚠️ Várias listas correspondem a '{key}': {', '.join(nomes)}"], color="bright_yellow")
            return None
    if not match:
        fancy_header([f"❌ Não encontrei a lista '{key}'.", "Use 'show_lists' para ver todas."], color="bright_red")
        return None
    ctx = OpenListContext(match, is_waiting=is_waiting)
    ok, fetch_err = ctx.fetch_and_cache_lines()
    if not ok:
        fancy_header([f"❌ Erro ao carregar linhas: {fetch_err}"], color="bright_red")
        return None
    fancy_header([f"✅ LISTA '{match.get('nome') or match.get('id')}' ABERTA" +
                  (" (ESPERA)" if is_waiting else "")], color="bright_green")
    return ctx

def cmd_delete_list(raw_name, is_waiting=False):
    key = raw_name.strip()
    key_norm = _norm_command_name(key)
    buscar = fetch_wait_lists_request if is_waiting else fetch_lists_request
    (listas, err) = with_minimum_spinner(lambda: buscar(), text=f"Procurando lista '{key}'...", min_seconds=0.6)
    if err:
        print_error(f"Erro ao buscar listas: {err}")
        return False
    match = None
    partial_matches = []
    for item in listas or []:
        if not isinstance(item, dict):
            continue
        id_str = str(item.get("id") or "")
        name = item.get("nome") or item.get("name") or ""
        if key_norm == _norm_command_name(id_str) or key_norm == _norm_command_name(name):
            match = item
            break
        if key_norm in _norm_command_name(name) or key_norm in _norm_command_name(id_str):
            partial_matches.append(item)
    if not match:
        if len(partial_matches) == 1:
            match = partial_matches[0]
        elif partial_matches:
            print_warning("Várias correspondências encontradas:")
            for it in partial_matches:
                print(color_text(f" - {it.get('id')} : {it.get('nome')}", **STYLE["dim"]))
            print(color_text("Seja mais específico.", **STYLE["info"]))
            return False
        else:
            print_error("Lista não encontrada.")
            return False
    confirm = input(color_text(f"⚠️ Tem certeza que deseja deletar a lista '{match.get('nome')}' (ID {match.get('id')})? [y/N]: ", **STYLE["warning"])).strip().lower()
    if confirm != 'y':
        print_info("Operação cancelada.")
        return False
    url = f"{API_BASE.rstrip('/')}/{'wait/listas' if is_waiting else 'listas'}/{match.get('id')}"
    try:
        r = api_request("DELETE", url, timeout=8)
        if r.status_code >= 400:
            print_error(f"Erro ao deletar lista: HTTP {r.status_code} - {getattr(r, 'text', '')}")
            return False
        print_success(f"Lista '{match.get('nome')}' deletada com sucesso.")
        return True
    except requests.exceptions.RequestException as e:
        print_error(f"Erro de requisição: {e}")
        return False

def cmd_create_list(nome, is_waiting=False):
    """Cria uma nova lista (principal ou espera)."""
    url = f"{API_BASE.rstrip('/')}/wait/listas" if is_waiting else f"{API_BASE.rstrip('/')}/listas"
    try:
        r = api_request("POST", url, json={"nome": nome}, timeout=6)
        if r.status_code >= 400:
            print_error(f"Erro ao criar lista: {r.status_code} - {r.text}")
        else:
            data = r.json()
            print_success(f"Lista '{nome}' criada com sucesso (ID: {data.get('id')})")
    except Exception as e:
        print_error(f"Erro de rede: {e}")

def cmd_migrate_wait(wait_list_id=None):
    """
    Migração seletiva: exibe linhas da lista de espera, usuário escolhe quais
    pela posição (número) e para qual lista principal.
    """
    if not wait_list_id:
        print_error("Uso: migrate_wait <id_lista_espera>")
        return

    # 1. Buscar lista de espera
    listas_espera, err = fetch_wait_lists_request()
    if err:
        print_error(f"Erro ao buscar listas de espera: {err}")
        return
    wait_list = next((l for l in listas_espera if str(l.get('id')) == str(wait_list_id)), None)
    if not wait_list:
        print_error(f"Lista de espera com ID {wait_list_id} não encontrada.")
        return

    # 2. Buscar linhas da lista de espera
    linhas, err = fetch_wait_lines_request(wait_list_id)
    if err:
        print_error(f"Erro ao buscar linhas: {err}")
        return
    if not linhas:
        print_info("Esta lista de espera está vazia.")
        return

    linhas_ordenadas = sorted(linhas, key=lambda x: x.get('nome', '').casefold())

    # 3. Exibir linhas numeradas com indicador de migração
    fancy_header([f"📋 LISTA DE ESPERA: {wait_list['nome']} (ID {wait_list_id})"], color="bright_cyan")
    for idx, linha in enumerate(linhas_ordenadas, start=1):
        migrado = linha.get('migrated', 0)
        marcador = color_text("[M] ", **STYLE["warning"]) if migrado else "    "
        id_colored = color_text(f"(ID:{linha['id']})", **STYLE["dim"])
        print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {marcador}{color_text(linha['nome'], color='bright_white', style='bright')} {id_colored}")
    print(color_text("-" * 80, **STYLE["dim"]))

    # 4. Perguntar quais linhas migrar (por POSIÇÃO)
    while True:
        raw = input(color_text("Quais linhas você quer migrar? (digite os números de posição separados por vírgula, ex: 1,3,5): ", **STYLE["info"])).strip()
        if not raw:
            print_info("Nenhum número informado. Operação cancelada.")
            return
        indices = []
        for part in raw.split(','):
            part = part.strip()
            if part.isdigit():
                indices.append(int(part))
        if not indices:
            print_error("Números inválidos. Tente novamente.")
            continue
        invalidos = [i for i in indices if i < 1 or i > len(linhas_ordenadas)]
        if invalidos:
            print_error(f"Números fora do intervalo (1..{len(linhas_ordenadas)}): {', '.join(map(str, invalidos))}")
            continue
        linhas_selecionadas = [linhas_ordenadas[i-1] for i in indices]
        ja_migrados = [l for l in linhas_selecionadas if l.get('migrated', 0) == 1]
        if ja_migrados:
            nomes = [l['nome'] for l in ja_migrados]
            print_warning(f"As seguintes linhas já foram migradas anteriormente: {', '.join(nomes)}")
            continuar = input(color_text("Deseja continuar apenas com as não migradas? (s/N): ", **STYLE["warning"])).strip().lower()
            if continuar != 's':
                continue
            linhas_selecionadas = [l for l in linhas_selecionadas if l.get('migrated', 0) == 0]
        if not linhas_selecionadas:
            print_info("Nenhuma linha válida para migrar. Cancelando.")
            return
        break

    # 5. Buscar listas principais
    listas_principais, err = fetch_lists_request()
    if err:
        print_error(f"Erro ao buscar listas principais: {err}")
        return
    if not listas_principais:
        print_info("Nenhuma lista principal disponível. Crie uma primeiro.")
        return

    # 6. Exibir listas principais numeradas
    fancy_header(["📋 LISTAS PRINCIPAIS DISPONÍVEIS"], color="bright_green")
    for idx, lista in enumerate(listas_principais, start=1):
        id_colored = color_text(f"(ID:{lista['id']})", **STYLE["dim"])
        print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {color_text(lista['nome'], color='bright_white', style='bright')} {id_colored}")
    print(color_text("-" * 80, **STYLE["dim"]))

    while True:
        escolha = input(color_text("Para qual lista do banco principal você deseja migrar? (número): ", **STYLE["info"])).strip()
        if escolha.isdigit():
            idx = int(escolha) - 1
            if 0 <= idx < len(listas_principais):
                main_list = listas_principais[idx]
                break
        print_error("Opção inválida. Tente novamente.")

    # 7. Confirmar
    fancy_header(["📋 RESUMO DA MIGRAÇÃO SELETIVA"], color="bright_cyan")
    print(color_text(f"📌 Lista de espera: {wait_list['nome']}", color="bright_white", style="bright"))
    print(color_text(f"📌 Linhas a migrar: {', '.join(l['nome'] for l in linhas_selecionadas)}", **STYLE["info"]))
    print(color_text(f"📌 Lista destino: {main_list['nome']} (ID {main_list['id']})", color="bright_green", style="bright"))
    print(color_text("=" * 80, **STYLE["dim"]))
    confirm = input(color_text("Confirmar migração? (s/N): ", **STYLE["highlight"])).strip().lower()
    if confirm != 's':
        print_info("Migração cancelada.")
        return

    # 8. Chamar o endpoint seletivo
    url = f"{API_BASE.rstrip('/')}/migrate/wait/to/main/selective"
    payload = {
        "wait_list_id": wait_list_id,
        "linha_ids": [l['id'] for l in linhas_selecionadas],
        "main_list_id": main_list['id']
    }
    try:
        print(color_text("\n⏳ Migrando...", **STYLE["info"]))
        r = api_request("POST", url, json=payload, timeout=60)
        if r.status_code != 200:
            print_error(f"Erro na migração: {r.status_code} - {r.text}")
            return
        data = r.json()
        print_success(f"Migrados com sucesso: {data.get('migrados', 0)} itens.")
        if data.get('erros'):
            print_warning("Erros:")
            for erro in data['erros']:
                print(color_text(f"  - {erro}", **STYLE["dim"]))
    except Exception as e:
        print_error(f"Erro de rede: {e}")

def cmd_move():
    """
    Comando interativo para mover itens entre listas do banco principal.
    O usuário escolhe os itens pelo número de ordem (posição) exibido na lista.
    """
    listas, err = fetch_lists_request()
    if err:
        print_error(f"Erro ao buscar listas: {err}")
        return
    if not listas:
        print_info("Nenhuma lista principal disponível.")
        return

    fancy_header(["📋 LISTAS PRINCIPAIS DISPONÍVEIS"], color="bright_green")
    for idx, lista in enumerate(listas, start=1):
        id_colored = color_text(f"(ID:{lista['id']})", **STYLE["dim"])
        print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {color_text(lista['nome'], color='bright_white', style='bright')} {id_colored}")
    print(color_text("-" * 80, **STYLE["dim"]))

    while True:
        escolha = input(color_text("Qual lista você quer usar como ORIGEM? (número): ", **STYLE["info"])).strip()
        if escolha.isdigit():
            idx = int(escolha) - 1
            if 0 <= idx < len(listas):
                origem = listas[idx]
                break
        print_error("Opção inválida. Tente novamente.")

    linhas, err = fetch_lines_request(origem['id'])
    if err:
        print_error(f"Erro ao buscar linhas: {err}")
        return
    if not linhas:
        print_info("Esta lista está vazia.")
        return

    linhas_ordenadas = sorted(linhas, key=lambda x: x.get('nome', '').casefold())
    fancy_header([f"📋 LISTA ORIGEM: {origem['nome']} (ID {origem['id']})"], color="bright_cyan")
    for idx, linha in enumerate(linhas_ordenadas, start=1):
        id_colored = color_text(f"(ID:{linha['id']})", **STYLE["dim"])
        print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {color_text(linha['nome'], color='bright_white', style='bright')} {id_colored}")
    print(color_text("-" * 80, **STYLE["dim"]))

    while True:
        raw = input(color_text("Quais itens você quer mover? (digite os números de posição separados por vírgula, ex: 1,3,5): ", **STYLE["info"])).strip()
        if not raw:
            print_info("Nenhum número informado. Operação cancelada.")
            return
        indices = []
        for part in raw.split(','):
            part = part.strip()
            if part.isdigit():
                indices.append(int(part))
        if not indices:
            print_error("Números inválidos. Tente novamente.")
            continue
        invalidos = [i for i in indices if i < 1 or i > len(linhas_ordenadas)]
        if invalidos:
            print_error(f"Números fora do intervalo (1..{len(linhas_ordenadas)}): {', '.join(map(str, invalidos))}")
            continue
        ids_selecionados = [linhas_ordenadas[i-1]['id'] for i in indices]
        break

    listas_destino = [l for l in listas if l['id'] != origem['id']]
    if not listas_destino:
        print_info("Não há outra lista para mover. Operação cancelada.")
        return

    fancy_header(["📋 LISTAS DESTINO DISPONÍVEIS (excluindo origem)"], color="bright_green")
    for idx, lista in enumerate(listas_destino, start=1):
        id_colored = color_text(f"(ID:{lista['id']})", **STYLE["dim"])
        print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {color_text(lista['nome'], color='bright_white', style='bright')} {id_colored}")
    print(color_text("-" * 80, **STYLE["dim"]))

    while True:
        escolha = input(color_text("Para qual lista você deseja mover? (número): ", **STYLE["info"])).strip()
        if escolha.isdigit():
            idx = int(escolha) - 1
            if 0 <= idx < len(listas_destino):
                destino = listas_destino[idx]
                break
        print_error("Opção inválida. Tente novamente.")

    fancy_header(["📋 RESUMO DA MOVIMENTAÇÃO"], color="bright_cyan")
    print(color_text(f"📌 Origem: {origem['nome']} (ID {origem['id']})", color="bright_white", style="bright"))
    print(color_text(f"📌 Itens a mover (posições): {', '.join(str(i) for i in indices)}", **STYLE["info"]))
    print(color_text(f"📌 Destino: {destino['nome']} (ID {destino['id']})", color="bright_green", style="bright"))
    print(color_text("=" * 80, **STYLE["dim"]))
    confirm = input(color_text("Confirmar movimentação? (s/N): ", **STYLE["highlight"])).strip().lower()
    if confirm != 's':
        print_info("Movimentação cancelada.")
        return

    url = f"{API_BASE.rstrip('/')}/move/items"
    payload = {
        "origem_lista_id": origem['id'],
        "destino_lista_id": destino['id'],
        "item_ids": ids_selecionados
    }
    try:
        print(color_text("\n⏳ Movendo...", **STYLE["info"]))
        r = api_request("POST", url, json=payload, timeout=60)
        if r.status_code != 200:
            print_error(f"Erro na movimentação: {r.status_code} - {r.text}")
            return
        data = r.json()
        print_success(f"Movidos com sucesso: {data.get('movidos', 0)} itens.")
        if data.get('erros'):
            print_warning("Erros:")
            for erro in data['erros']:
                print(color_text(f"  - {erro}", **STYLE["dim"]))
    except Exception as e:
        print_error(f"Erro de rede: {e}")

# -------------------------
# Sequências, Admin e utilidades (funções que vieram do web)
# -------------------------
def get_classe_extra(item):
    """Classe especial do item, igual ao getClasseExtra do web (utils.js)."""
    if not isinstance(item, dict):
        return ""
    tags = {t.strip() for t in (item.get("tags") or "").split(",") if t.strip()}
    def has(*nomes):
        return any(n in tags for n in nomes)
    romance_forte = has("Beijo") and has("Romance do bom") and has("Namoro", "Casamento", "Noivado")
    if has("Goat") and romance_forte:
        return "BestLove"
    if has("Goat"):
        return "Goat"
    if str(item.get("status") or "").strip() == "Cancelado":
        return "Cancelado"
    if romance_forte:
        return "Love"
    if has("Ecchi") and has("Nudez", "Censurado") and (
        has("Incesto", "Sexo", "Yuri", "Vida Escolar", "Dormitorios")
        or str(item.get("opiniao") or "").strip() in ("Mediano", "Ruim", "Horrivel")
    ):
        return "Putaria"
    if has("Ação", "Shounen") and has("Ação") and has("Shounen") \
            and str(item.get("opiniao") or "").strip() in ("Recomendo", "Muito Bom", "Bom", "Favorito") \
            and not has("Dormitorio", "Dormitorios") \
            and not (has("Fez Filho(s)") and has("Gravidez")):
        return "Pika"
    return ""

def _parse_positions(raw, total):
    """'1,3,5' -> [1,3,5] válido dentro de 1..total, ou None."""
    posicoes = []
    for parte in str(raw).replace(";", ",").split(","):
        parte = parte.strip()
        if not parte:
            continue
        if not parte.isdigit():
            return None
        numero = int(parte)
        if numero < 1 or numero > total:
            return None
        if numero not in posicoes:
            posicoes.append(numero)
    return posicoes or None

def _parse_ids(raw):
    ids = []
    for parte in str(raw).replace(";", ",").replace(" ", ",").split(","):
        parte = parte.strip()
        if not parte:
            continue
        if not parte.isdigit() or int(parte) <= 0:
            return None
        if int(parte) not in ids:
            ids.append(int(parte))
    return ids or None

def _choose_option(opcoes, titulo):
    print(color_text(f"\n{titulo}:", **STYLE["info"]))
    for idx, opcao in enumerate(opcoes, start=1):
        print(color_text(f"{idx} - {opcao}", color="bright_white", style="bright"))
    escolha = input(color_text("Número (branco cancela): ", **STYLE["info"])).strip()
    if not escolha:
        print_info("Cancelado.")
        return None
    if escolha.isdigit() and 1 <= int(escolha) <= len(opcoes):
        return opcoes[int(escolha) - 1]
    print_error("Opção inválida.")
    return None

def _choose_from_list(itens, titulo):
    if not itens:
        print_info(f"Nenhum item em {titulo}.")
        return None
    print(color_text(f"\n{titulo}:", **STYLE["info"]))
    for idx, item in enumerate(itens, start=1):
        extra = ""
        if item.get("total_itens") is not None:
            extra = f" ({item.get('total_itens')} item(ns))"
        print(f"{color_text(str(idx).rjust(3), **STYLE['number'])}. {color_text(item.get('nome') or '', color='bright_white', style='bright')}{extra} {color_text('(ID:' + str(item.get('id')) + ')', **STYLE['dim'])}")
    escolha = input(color_text("Número (branco cancela): ", **STYLE["info"])).strip()
    if not escolha:
        print_info("Cancelado.")
        return None
    if escolha.isdigit() and 1 <= int(escolha) <= len(itens):
        return itens[int(escolha) - 1]
    print_error("Opção inválida.")
    return None

def _write_json_export(items, filename_arg=None, default_name="itens.json"):
    if filename_arg:
        filename = filename_arg.strip()
    else:
        raw = input(color_text(f"Nome do arquivo (enter={default_name}): ", **STYLE["info"])).strip()
        filename = raw or default_name
    if not filename.lower().endswith(".json"):
        filename += ".json"
    try:
        with open(filename, "w", encoding="utf-8") as fh:
            json.dump(items, fh, ensure_ascii=False, indent=2)
    except OSError as e:
        return False, f"Erro ao salvar: {e}"
    return True, f"{len(items)} item(ns) exportado(s): {os.path.abspath(filename)}"

def fetch_sequences_request():
    return api_json("GET", "/sequencias", timeout=8)

def _resolve_sequence(key):
    sequencias, err = fetch_sequences_request()
    if err:
        print_error(err)
        return None
    key = str(key).strip()
    key_norm = _norm_command_name(key)
    parciais = []
    for seq in sequencias or []:
        if str(seq.get("id")) == key or _norm_command_name(seq.get("nome") or "") == key_norm:
            return seq
        if key_norm and key_norm in _norm_command_name(seq.get("nome") or ""):
            parciais.append(seq)
    if len(parciais) == 1:
        return parciais[0]
    if len(parciais) > 1:
        print_warning("Várias sequências correspondem: " + ", ".join(
            f"{s.get('id')}:{s.get('nome')}" for s in parciais[:5]))
        return None
    print_error(f"Sequência '{key}' não encontrada. Use 'show_sequences'.")
    return None

def cmd_show_sequences():
    sequencias, err = fetch_sequences_request()
    if err:
        print_error(err)
        return
    fancy_header(["🔗 SEQUÊNCIAS"], color="bright_cyan")
    if not sequencias:
        print_info("Nenhuma sequência cadastrada. Use 'create_sequence <nome>'.")
        return
    for seq in sequencias:
        print(f"{color_text(str(seq.get('id')).rjust(3), **STYLE['number'])}. {color_text(seq.get('nome') or '', color='bright_white', style='bright')} {color_text('(' + str(seq.get('total_itens', 0)) + ' item(ns))', **STYLE['dim'])}")
        if seq.get("descricao"):
            print(color_text(f"     {seq['descricao']}", **STYLE["dim"]))

def cmd_create_sequence(nome):
    descricao = input(color_text("Descrição (opcional, branco pula): ", **STYLE["info"])).strip()
    data, err = api_json("POST", "/sequencias", json={"nome": nome, "descricao": descricao}, timeout=8)
    if err:
        print_error(err)
        return
    print_success(f"Sequência '{nome}' criada (ID: {(data or {}).get('id')}).")

def cmd_open_sequence(key):
    seq = _resolve_sequence(key)
    if not seq:
        return
    data, err = api_json("GET", f"/sequencias/{seq.get('id')}", timeout=8)
    if err:
        print_error(err)
        return
    itens = (data or {}).get("itens", [])
    fancy_header([f"🔗 SEQUÊNCIA: {seq.get('nome')} (ID {seq.get('id')})"], color="bright_cyan")
    if seq.get("descricao"):
        print(color_text(f"  {seq['descricao']}", **STYLE["dim"]))
    if not itens:
        print_info("Sequência vazia. Adicione com 'sequence_add <seq_id> <item_id,...>'.")
        return
    for it in itens:
        ep = f" · {it.get('episodio')}" if it.get("episodio") is not None else ""
        print(f"{color_text(str(it.get('ordem')).rjust(3), **STYLE['number'])}. {color_text(it.get('nome') or '', color='bright_white', style='bright')} {color_text('[' + str(it.get('conteudo') or '') + ' · ' + str(it.get('status') or '') + ep + ' · ' + str(it.get('opiniao') or '') + ']', **STYLE['dim'])} {color_text('(ID:' + str(it.get('id')) + ', lista ' + str(it.get('lista_id')) + ')', **STYLE['dim'])}")

def cmd_delete_sequence(key):
    seq = _resolve_sequence(key)
    if not seq:
        return
    confirm = input(color_text(f"⚠️ Apagar a sequência '{seq.get('nome')}'? Os itens continuam nas listas. (y/N): ", **STYLE["warning"])).strip().lower()
    if confirm != "y":
        print_info("Operação cancelada.")
        return
    _, err = api_json("DELETE", f"/sequencias/{seq.get('id')}", timeout=8)
    if err:
        print_error(err)
        return
    print_success(f"Sequência '{seq.get('nome')}' apagada.")

def cmd_sequence_items(action, seq_key, ids_raw):
    seq = _resolve_sequence(seq_key)
    if not seq:
        return
    ids = _parse_ids(ids_raw)
    if not ids:
        print_error("Informe os IDs dos itens separados por vírgula. Ex.: sequence_add 2 10,11,12")
        return
    ok = 0
    for item_id in ids:
        if action == "add":
            _, err = api_json("POST", f"/sequencias/{seq.get('id')}/itens",
                              json={"linha_id": item_id}, timeout=8)
        else:
            _, err = api_json("DELETE", f"/sequencias/{seq.get('id')}/itens/{item_id}", timeout=8)
        if err:
            print_error(f"Item {item_id}: {err}")
        else:
            ok += 1
    verbo = "adicionado(s) a" if action == "add" else "removido(s) de"
    print_success(f"{ok} item(ns) {verbo} '{seq.get('nome')}'.")

def cmd_sequence_order(seq_key, ids_raw):
    seq = _resolve_sequence(seq_key)
    if not seq:
        return
    ids = _parse_ids(ids_raw)
    if not ids:
        print_error("Informe a ordem completa com os IDs separados por vírgula.")
        return
    payload = [{"linha_id": item_id, "nova_ordem": ordem} for ordem, item_id in enumerate(ids, start=1)]
    _, err = api_json("PUT", f"/sequencias/{seq.get('id')}/ordem", json=payload, timeout=8)
    if err:
        print_error(err + " (a ordem precisa incluir todos os itens da sequência, sem extras)")
        return
    print_success(f"Ordem de '{seq.get('nome')}' atualizada.")
    cmd_open_sequence(str(seq.get("id")))

def _fetch_admin_data():
    data, err = api_json("GET", "/admin/data", timeout=15)
    if err:
        print_error(err)
        return None
    return data or {}

def cmd_admin_stats():
    data = _fetch_admin_data()
    if data is None:
        return
    items = data.get("items", [])
    sem_imagem = sum(1 for i in items if not i.get("imagem_url") or "placeholder" in str(i.get("imagem_url")))
    sem_sinopse = sum(1 for i in items if not str(i.get("sinopse") or "").strip())
    sem_sequencia = sum(1 for i in items if not i.get("sequencias"))
    fancy_header(["🛠️ ADMIN - ESTATÍSTICAS"], color="bright_cyan")
    print(color_text(f"  Total: {len(items)} item(ns) em {len(data.get('listas', []))} lista(s) e {len(data.get('sequencias', []))} sequência(s)", color="bright_white", style="bright"))
    print(color_text(f"  Sem imagem: {sem_imagem} · Sem sinopse: {sem_sinopse} · Sem sequência: {sem_sequencia}", **STYLE["warning"]))
    for titulo, campo in (("Tipo", "conteudo"), ("Status", "status"), ("Opinião", "opiniao")):
        contagem = {}
        for it in items:
            valor = str(it.get(campo) or "(vazio)")
            contagem[valor] = contagem.get(valor, 0) + 1
        partes = ", ".join(f"{nome}: {qtd}" for nome, qtd in sorted(contagem.items(), key=lambda kv: -kv[1]))
        print(color_text(f"  {titulo}: {partes}", **STYLE["dim"]))

def _normalize_dup_name(nome):
    """Mesma normalização do Admin: sem acento/pontuação e sem numeral romano solto."""
    texto = _norm(nome or "")
    texto = re.sub(r"\b(i{1,3}|iv|v|vi{0,3}|ix|x)\b", "", texto)
    texto = re.sub(r"[^\w\s]", "", texto)
    return re.sub(r"\s+", " ", texto).strip()

def cmd_duplicates():
    data = _fetch_admin_data()
    if data is None:
        return
    grupos = {}
    for item in data.get("items", []):
        grupos.setdefault(_normalize_dup_name(item.get("nome")), []).append(item)
    duplicados = [g for g in grupos.values() if len(g) > 1]
    fancy_header([f"👯 POSSÍVEIS DUPLICADOS ({len(duplicados)} grupo(s))"], color="bright_yellow")
    if not duplicados:
        print_success("Nenhum duplicado encontrado. 🎉")
        return
    numerados = []
    for grupo in duplicados:
        print(color_text(f"  Normalizado: {_normalize_dup_name(grupo[0].get('nome'))}", **STYLE["dim"]))
        for item in grupo:
            numerados.append(item)
            print(f"{color_text(str(len(numerados)).rjust(3), **STYLE['number'])}. #{item.get('id')} · {color_text(item.get('nome') or '', color='bright_white', style='bright')} {color_text('(' + str(item.get('lista_nome') or '') + ' · ' + str(item.get('conteudo') or '') + ' · ' + str(item.get('status') or '') + ')', **STYLE['dim'])}")
        print()
    excedentes = []
    posicao = 0
    for grupo in duplicados:
        for _ in grupo:
            posicao += 1
        excedentes.extend(range(posicao - len(grupo) + 2, posicao + 1))
    print_info(f"Sugestão (mantém o 1º de cada grupo): excluir posições {', '.join(map(str, excedentes))}")
    raw = input(color_text("Quais posições excluir? (ex.: 2,5; branco cancela): ", **STYLE["info"])).strip()
    if not raw:
        print_info("Nada excluído.")
        return
    posicoes = _parse_positions(raw, len(numerados))
    if posicoes is None:
        print_error("Posições inválidas.")
        return
    ids = [numerados[i - 1].get("id") for i in posicoes]
    for grupo in duplicados:
        if all(item.get("id") in ids for item in grupo):
            print_error("Mantenha ao menos um item de cada grupo.")
            return
    confirm = input(color_text(f"⚠️ Excluir {len(ids)} duplicado(s) definitivamente? (y/N): ", **STYLE["warning"])).strip().lower()
    if confirm != "y":
        print_info("Operação cancelada.")
        return
    data, err = api_json("POST", "/admin/bulk-update",
                         json={"item_ids": ids, "operations": [{"type": "delete"}]}, timeout=60)
    if err:
        print_error(err)
        return
    print_success(f"{(data or {}).get('updated', 0)} duplicado(s) excluído(s).")

def cmd_export_json_global(filename_arg=None):
    data = _fetch_admin_data()
    if data is None:
        return
    ok, msg = _write_json_export(data.get("items", []), filename_arg, default_name="list-it-itens.json")
    if ok:
        print_success(msg)
    else:
        print_error(msg)

def cmd_migrate_all_wait(args):
    dry_run = any(_norm(a) in ("--dry-run", "dry-run", "simular") for a in args)
    lista_id = None
    for arg in args:
        if str(arg).isdigit():
            lista_id = int(arg)
    payload = {"dry_run": dry_run}
    if lista_id:
        payload["lista_id"] = lista_id
    alvo = f"a lista de espera {lista_id}" if lista_id else "todas as listas de espera"
    if dry_run:
        print_info(f"Simulando migração de {alvo} (nada será alterado)...")
    else:
        confirm = input(color_text(f"⚠️ Migrar {alvo} para o principal de uma vez? (s/N): ", **STYLE["warning"])).strip().lower()
        if confirm != "s":
            print_info("Migração cancelada.")
            return
        print_info("Migrando... isso pode demorar se houver muita busca na AniList.")
    data, err = api_json("POST", "/migrate/wait/to/main", json=payload, timeout=600)
    if err:
        print_error(err)
        return
    data = data or {}
    print_success(data.get("mensagem") or "Migração concluída.")
    print_info(f"Listas: {data.get('listas_migradas', 0)} · Linhas: {data.get('linhas_migradas', 0)} · Erros: {data.get('linhas_com_erro', 0)}")
    for detalhe in data.get("detalhes", [])[:20]:
        print(color_text(f"  - {detalhe}", **STYLE["dim"]))
    for erro in data.get("erros", [])[:10]:
        print_warning(str(erro))

def cmd_refresh_global(kind):
    if kind == "images":
        path, texto = "/refresh_images", "Buscar capa de novo pra todos os itens sem imagem/placeholder?"
    else:
        path, texto = "/refresh_details", "Buscar sinopse/sinônimos de novo pra todos os itens faltando?"
    confirm = input(color_text(f"⚠️ {texto} Pode demorar. (s/N): ", **STYLE["warning"])).strip().lower()
    if confirm != "s":
        print_info("Operação cancelada.")
        return
    print_info("Buscando na AniList...")
    data, err = api_json("POST", path, json={}, timeout=600)
    if err:
        print_error(err)
        return
    data = data or {}
    print_success(data.get("mensagem") or f"{data.get('updated', 0)} item(ns) atualizado(s).")

def print_welcome_banner():
    ascii_art = r"""
   ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄ 
  ▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌
  ▐░█▀▀▀▀▀▀▀▀▀ ▐░█▀▀▀▀▀▀▀█░▌▐░█▀▀▀▀▀▀▀█░▌▐░█▀▀▀▀▀▀▀▀▀ ▐░█▀▀▀▀▀▀▀▀▀ 
  ▐░▌          ▐░▌       ▐░▌▐░▌       ▐░▌▐░▌          ▐░▌          
  ▐░█▄▄▄▄▄▄▄▄▄ ▐░▌       ▐░▌▐░▌       ▐░▌▐░▌          ▐░▌          
  ▐░░░░░░░░░░░▌▐░▌       ▐░▌▐░▌       ▐░▌▐░▌          ▐░▌          
   ▀▀▀▀▀▀▀▀▀█░▌▐░▌       ▐░▌▐░▌       ▐░▌▐░▌          ▐░▌          
            ▐░▌▐░▌       ▐░▌▐░▌       ▐░▌▐░▌          ▐░▌          
   ▄▄▄▄▄▄▄▄▄█░▌▐░█▄▄▄▄▄▄▄█░▌▐░█▄▄▄▄▄▄▄█░▌▐░█▄▄▄▄▄▄▄▄▄ ▐░█▄▄▄▄▄▄▄▄▄ 
  ▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌
   ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀ 
    """
    lines = ascii_art.split('\n')
    for line in lines:
        if line.strip():
            print(color_text(line, color="bright_cyan", style="bright"))
    print(color_text("⚡ Bem-vindo ao List-IT CLI - Gerenciador de Listas Interativo ⚡", color="bright_yellow", style="bright"))
    print(color_text("   Digite 'help' para ver os comandos disponíveis.", **STYLE["dim"]))
    print()

def cmd_clear_wait():
    confirm = input(color_text("⚠️ Tem certeza que deseja limpar todo o banco de espera? (y/N): ", **STYLE["warning"])).strip().lower()
    if confirm == "y":
        url = f"{API_BASE.rstrip('/')}/wait/clear?confirm=true"
        try:
            r = api_request("DELETE", url, timeout=10)
            if r.status_code == 200:
                print_success("Banco de espera limpo com sucesso.")
            else:
                print_error(f"Erro: {r.status_code}")
        except Exception as e:
            print_error(f"Erro: {e}")
    else:
        print_info("Operação cancelada.")

# DEPOIS - Parser mais robusto

def parse_command(line):
    """
    Parseia o comando de forma mais robusta.
    Suporta comandos com aspas simples e duplas.
    """
    line = line.strip()
    if not line:
        return None, []
    
    parts = line.split(' ', 1)
    cmd = parts[0].lower()
    
    if len(parts) == 1:
        return cmd, []
    
    args_str = parts[1]
    args = []
    current = ''
    in_quotes = False
    quote_char = ''
    i = 0
    
    while i < len(args_str):
        ch = args_str[i]
        
        if not in_quotes:
            if ch == '"' or ch == "'":
                in_quotes = True
                quote_char = ch
                i += 1
                continue
            elif ch == ' ':
                if current:
                    args.append(current)
                    current = ''
                i += 1
                continue
            else:
                current += ch
                i += 1
        else:
            if ch == quote_char:
                in_quotes = False
                quote_char = ''
                i += 1
                continue
            else:
                current += ch
                i += 1
    
    if current:
        args.append(current)
    
    return cmd, args

# -------------------------
# Loop principal
# -------------------------
def handle_global_command(cmd, args):
    """Comandos de sequências/Admin/migração, válidos em qualquer contexto.

    Retorna True se o comando foi tratado aqui.
    """
    if cmd == "delete_wait_list":
        if not args:
            print_error("Uso: delete_wait_list <id|nome>")
        else:
            cmd_delete_list(" ".join(args), is_waiting=True)
        return True
    if cmd == "migrate_all_wait":
        cmd_migrate_all_wait(args)
        return True
    if cmd == "show_sequences":
        cmd_show_sequences()
        return True
    if cmd == "create_sequence":
        if not args:
            print_error("Uso: create_sequence <nome>")
        else:
            cmd_create_sequence(" ".join(args))
        return True
    if cmd == "open_sequence":
        if not args:
            print_error("Uso: open_sequence <id|nome>")
        else:
            cmd_open_sequence(" ".join(args))
        return True
    if cmd == "delete_sequence":
        if not args:
            print_error("Uso: delete_sequence <id|nome>")
        else:
            cmd_delete_sequence(" ".join(args))
        return True
    if cmd in ("sequence_add", "sequence_remove", "sequence_order"):
        if len(args) < 2:
            print_error(f"Uso: {cmd} <seq_id> <item_id,item_id,...>")
        elif cmd == "sequence_order":
            cmd_sequence_order(args[0], ",".join(args[1:]))
        else:
            cmd_sequence_items("add" if cmd == "sequence_add" else "remove",
                               args[0], ",".join(args[1:]))
        return True
    if cmd == "admin_stats":
        cmd_admin_stats()
        return True
    if cmd == "duplicates":
        cmd_duplicates()
        return True
    if cmd == "refresh_images":
        cmd_refresh_global("images")
        return True
    if cmd == "refresh_details":
        cmd_refresh_global("details")
        return True
    return False

def main():
    
    current_ctx = None
    print_welcome_banner()
    while True:
        try:
            if current_ctx:
                prompt = color_text(f"┌─[{current_ctx.name}]─", **STYLE["header"]) + color_text("$ ", **STYLE["command"])
            else:
                prompt = PROMPT_MAIN
            line = input(prompt).strip()
            if not line:
                continue
            cmd, args = parse_command(line)

            if cmd in ("help", "?"):
                if current_ctx is None:
                    print_help_main()
                elif isinstance(current_ctx, ItemContext):
                    print_help_item()
                else:
                    print_help_list()
                continue

            # --- Comandos globais ---
            if not current_ctx:
                if cmd == "show_lists":
                    (listas, err) = with_minimum_spinner(lambda: fetch_lists_request(), text="Buscando listas...", min_seconds=0.6)
                    fancy_header(["📋 LISTAS DISPONÍVEIS"], color="bright_cyan")
                    if err:
                        print_error(f"Erro: {err}")
                    else:
                        display = PaginatedDisplay(listas or [], "LISTAS DISPONÍVEIS", items_per_page=None)
                        display.render_page()
                    continue

                if cmd == "show_wait_lists":
                    (listas, err) = with_minimum_spinner(lambda: fetch_wait_lists_request(), text="Buscando listas de espera...", min_seconds=0.6)
                    fancy_header(["📋 LISTAS DE ESPERA"], color="bright_magenta")
                    if err:
                        print_error(f"Erro: {err}")
                    else:
                        display = PaginatedDisplay(listas or [], "LISTAS DE ESPERA", items_per_page=None)
                        display.render_page()
                    continue

                if cmd == "create_list":
                    if not args:
                        print_error("Uso: create_list <nome>")
                        continue
                    nome = " ".join(args)
                    cmd_create_list(nome, is_waiting=False)
                    continue

                if cmd == "create_wait_list":
                    if not args:
                        print_error("Uso: create_wait_list <nome>")
                        continue
                    nome = " ".join(args)
                    cmd_create_list(nome, is_waiting=True)
                    continue

                if cmd == "delete_list":
                    if not args:
                        print_error("Uso: delete_list <id|nome>")
                        continue
                    key = " ".join(args)
                    cmd_delete_list(key)
                    continue

                if cmd == "open":
                    if not args:
                        print_error("Uso: open <id|nome>")
                        continue
                    listkey = " ".join(args)
                    ctx = cmd_open_list(listkey, is_waiting=False)
                    if ctx:
                        current_ctx = ctx
                    continue

                if cmd == "open_wait":
                    if not args:
                        print_error("Uso: open_wait <id|nome>")
                        continue
                    listkey = " ".join(args)
                    ctx = cmd_open_list(listkey, is_waiting=True)
                    if ctx:
                        current_ctx = ctx
                    continue

                if cmd == "verify_api":
                    verify_anilist_api()
                    continue

                if cmd == "migrate_wait":
                    lista_id = args[0] if args else None
                    cmd_migrate_wait(lista_id)
                    continue

                if cmd == "move":
                    cmd_move()
                    continue

                if cmd == "clear_wait":
                    cmd_clear_wait()
                    continue

                if cmd == "export_json":
                    cmd_export_json_global(args[0] if args else None)
                    continue

                if handle_global_command(cmd, args):
                    continue

                if cmd in ("clear", "cls"):
                    clear_screen()
                    continue

                if cmd in ("exit", "quit"):
                    print(color_text("👋 Saindo... Até logo!", **STYLE["dim"]))
                    break

                print_error(f"Comando inválido: {cmd}")
                continue

            # --- Contexto de lista ou item ---

            # Comandos de criação de linha (dentro do contexto)
            if cmd == "create_line":
                if not args:
                    print_error("Uso: create_line <nome>")
                    continue
                nome = " ".join(args)
                if isinstance(current_ctx, OpenListContext):
                    current_ctx.interactive_create_line(nome, is_waiting=current_ctx.is_waiting)
                else:
                    print_error("Este comando só pode ser usado dentro de uma lista aberta.")
                continue

            if cmd == "test_api_img":
                if not args:
                    print_error("Uso: test_api_img <nome>")
                    continue
                nome = " ".join(args)
                if isinstance(current_ctx, OpenListContext):
                    current_ctx.test_api_image(nome)
                else:
                    print_error("Este comando só pode ser usado dentro de uma lista aberta. No item, use 'search_image'.")
                continue

            if cmd == "create_wait_line":
                if not args:
                    print_error("Uso: create_wait_line <nome>")
                    continue
                nome = " ".join(args)
                if isinstance(current_ctx, OpenListContext):
                    print_info("Use create_line; a lista atual já define se será criado no banco principal ou de espera.")
                    current_ctx.interactive_create_line(nome, is_waiting=current_ctx.is_waiting)
                else:
                    print_error("Este comando só pode ser usado dentro de uma lista aberta.")
                continue

            # Se estamos dentro de um ItemContext, tratar comandos específicos
            if isinstance(current_ctx, ItemContext):
                # nav
                if cmd in ("next", "n"):
                    nxt = current_ctx.open_adjacent(1)
                    if nxt:
                        current_ctx = nxt
                        current_ctx.show_details()
                    else:
                        print_info("Não há próximo item.")
                    continue
                if cmd in ("prev", "p"):
                    prev = current_ctx.open_adjacent(-1)
                    if prev:
                        current_ctx = prev
                        current_ctx.show_details()
                    else:
                        print_info("Não há item anterior.")
                    continue

                if cmd == "show_details":
                    current_ctx.show_details()
                    continue

                if cmd == "edit" and args:
                    field = args[0]
                    newval = " ".join(args[1:]) if len(args) > 1 else ""
                    if newval == "":
                        print_info("Uso: edit <campo> <novo_valor>  (ou só 'edit' para modo interativo)")
                        continue
                    msg = current_ctx.edit_field(field, newval)
                    typewriter_print(msg, speed=0.003, **STYLE["info"])
                    continue

                if cmd == "edit":
                    msg = current_ctx.interactive_edit()
                    typewriter_print(msg, speed=0.003, **STYLE["info"])
                    continue

                if cmd == "save":
                    ok, msg = current_ctx.save()
                    if ok:
                        print_success(msg)
                        try:
                            pid = current_ctx.item.get("id")
                            parent_items = current_ctx.parent.lines
                            for i, it in enumerate(parent_items):
                                if str(it.get("id")) == str(pid):
                                    parent_items[i] = current_ctx.item
                                    break
                        except Exception:
                            pass
                    else:
                        print_error(f"Erro ao salvar: {msg}")
                    continue

                if cmd == "refresh":
                    ok, msg = current_ctx.refresh()
                    if ok:
                        print_success(msg)
                    else:
                        print_error(f"Erro: {msg}")
                    continue

                if cmd == "delete":
                    confirm = input(color_text("Confirmar exclusão deste item? (y/N): ", **STYLE["warning"])).strip().lower()
                    if confirm == "y":
                        ok, msg = current_ctx.delete()
                        if ok:
                            print_success("Item excluído.")
                            parent = current_ctx.parent
                            parent.fetch_and_cache_lines()
                            current_ctx = parent
                        else:
                            print_error(f"Erro: {msg}")
                    else:
                        print_info("Exclusão cancelada.")
                    continue

                if cmd == "check":
                    ok, msg = current_ctx.check()
                    if ok:
                        print_success(msg)
                    else:
                        print_error(f"Erro: {msg}")
                    continue

                if cmd == "show_sequences":
                    current_ctx.show_sequences()
                    continue

                if cmd == "sequence_add" and not args:
                    current_ctx.sequence_add()
                    continue

                if cmd == "sequence_remove" and not args:
                    current_ctx.sequence_remove()
                    continue

                if cmd == "fix_media":
                    ok, msg = current_ctx.fix_media()
                    if ok:
                        print_success(msg)
                    else:
                        print_error(msg)
                    continue

                if cmd == "search_image":
                    current_ctx.search_image_and_set()
                    continue

                if cmd == "translate_sinopse":
                    current_ctx.translate_sinopse()
                    continue

                if cmd in ("back", "b"):
                    fancy_header([f"⬅️ Voltando para '{current_ctx.parent.name}'"], color="bright_cyan")
                    current_ctx = current_ctx.parent
                    continue

                # se não tratado, cai no próximo bloco

            if isinstance(current_ctx, ItemContext) and handle_global_command(cmd, args):
                continue

            # Comandos de lista (OpenListContext)
            if isinstance(current_ctx, OpenListContext):
                # Tratamento de navegação da exibição atual
                if current_ctx.current_display and current_ctx.current_display.handle_command(cmd, args):
                    continue

                if cmd in ("highlights", "show_highlights"):
                    current_ctx.show_highlights()
                    continue

                if cmd == "verify_highlights":
                    current_ctx.verify_highlights(" ".join(args))
                    continue

                if cmd in ("show_missing", "faltantes"):
                    current_ctx.show_missing()
                    continue

                if cmd == "fix_missing":
                    current_ctx.fix_missing()
                    continue

                if cmd == "stats":
                    current_ctx.show_stats()
                    continue

                if cmd == "bulk":
                    current_ctx.bulk_interactive()
                    continue

                if cmd == "toggle_censure":
                    current_ctx.toggle_censure()
                    continue

                if cmd == "show_classe":
                    if not args:
                        print_info("Uso: show_classe <Love|BestLove|Goat|Putaria|Pika|Cancelado>")
                    else:
                        current_ctx.show_por_classe(" ".join(args))
                    continue

                if cmd == "export_json":
                    ok, msg = current_ctx.export_json(args[0] if args else None)
                    if ok:
                        print_success(msg)
                    else:
                        print_error(f"Erro: {msg}")
                    continue

                if handle_global_command(cmd, args):
                    continue

                if cmd.startswith("sort_"):
                    if not current_ctx.current_display:
                        print_info("Nenhuma exibição ativa para ordenar. Use 'show_lines' primeiro.")
                        continue
                    method = cmd[len("sort_"):]
                    reverse_flag = False
                    if args:
                        if "-r" in args or "--reverse" in args:
                            reverse_flag = True
                    method_key = method
                    if method == "rate" and reverse_flag:
                        method_key = "rate -r"
                    if method_key in ("0-9", "9-0", "a-z", "z-a", "rate", "rate -r", "ep", "ep-desc"):
                        msg = current_ctx.current_display.apply_sort(method_key)
                        print_info(msg)
                        current_ctx.current_display.render_page(1)
                    else:
                        print_error("Método de sort desconhecido.")
                    continue

                if cmd.startswith("open_"):
                    key = line[len("open_"):].strip()
                    if not key and args:
                        key = " ".join(args)
                    if key.isdigit():
                        item_ctx, err = current_ctx.open_item_by_index(int(key))
                    else:
                        item_ctx, err = current_ctx.open_item_by_name(key)
                    if err:
                        print_error(f"Erro: {err}")
                    else:
                        current_ctx = item_ctx
                        current_ctx.show_details()
                    continue

                # Suporte a 'open <id|nome>' dentro do contexto de lista
                if cmd == "open":
                    if not args:
                        print_info("Uso: open <id|nome>")
                        continue
                    key = " ".join(args)
                    if key.isdigit():
                        item_ctx, err = current_ctx.open_item_by_index(int(key))
                    else:
                        item_ctx, err = current_ctx.open_item_by_name(key)
                    if err:
                        print_error(f"Erro: {err}")
                    else:
                        current_ctx = item_ctx
                        current_ctx.show_details()
                    continue

                if cmd == "show_lines":
                    filtro = " ".join(args) if args else None
                    current_ctx.show_lines(filtro)
                    continue

                if cmd == "show_tags":
                    current_ctx.show_tags()
                    continue

                if cmd.startswith("search_"):
                    termo = cmd[len("search_"):] or (args[0] if args else "")
                    if not termo:
                        print_info("Uso: search_<nome> (ex.: search_Naruto)")
                    else:
                        current_ctx.search_items_by_name(termo)
                    continue

                if cmd.startswith("show_"):
                    resto_comando = cmd[5:]
                    if resto_comando:
                        tags_disponiveis = [tag.lower() for tag in extrair_tags_dos_itens(current_ctx.lines)]
                        tag_correspondente = None
                        for tag in tags_disponiveis:
                            if resto_comando.replace('_', ' ').lower() == tag.lower():
                                tag_correspondente = tag
                                break
                        if tag_correspondente:
                            current_ctx.show_por_tag(tag_correspondente)
                            continue
                    content_commands = {"anime":"anime","filme":"filme","manga":"manga","manhwa":"manhwa","webtoon":"webtoon","novel":"novel"}
                    if resto_comando in content_commands:
                        current_ctx.show_por_content(content_commands[resto_comando])
                        continue
                    status_commands = {"seeing":"vendo","vendo":"vendo","assistindo":"vendo","finished":"concluido","concluido":"concluido","canceled":"cancelado","cancelado":"cancelado","see":"assistir","assistir":"assistir","ler":"ler","know":"conheço","conheco":"conheço","dropped":"dropado","dropado":"dropado","lendo":"lendo"}
                    if resto_comando in status_commands:
                        current_ctx.show_por_status(status_commands[resto_comando])
                        continue
                    opiniao_commands = {"favorito":"Favorito","muito_bom":"Muito Bom","recomendo":"Recomendo","bom":"Bom","mediano":"Mediano","ruim":"Ruim","horrivel":"Horrível","nao_vi":"Não Vi"}
                    if resto_comando in opiniao_commands:
                        current_ctx.show_por_opiniao(opiniao_commands[resto_comando])
                        continue
                    print_error(f"Comando não reconhecido: {cmd}")
                    continue

                if cmd == "export_list":
                    filename_arg = args[0] if args else None
                    ok, msg = current_ctx.export_current_display(filename_arg)
                    if ok:
                        print_success(msg)
                    else:
                        print_error(f"Erro: {msg}")
                    continue

                if cmd == "next":
                    if current_ctx.current_display:
                        current_ctx.current_display.handle_command("next", [])
                    else:
                        print_info("Nenhuma exibição ativa. Use 'show_lines' primeiro.")
                    continue

                if cmd == "prev":
                    if current_ctx.current_display:
                        current_ctx.current_display.handle_command("prev", [])
                    else:
                        print_info("Nenhuma exibição ativa. Use 'show_lines' primeiro.")
                    continue

                if cmd.isdigit():
                    if current_ctx.current_display:
                        current_ctx.current_display.handle_command(cmd, [])
                    else:
                        print_info("Nenhuma exibição ativa. Use 'show_lines' primeiro.")
                    continue

                if cmd in ("back", "b"):
                    fancy_header([f"⬅️ Saindo do contexto '{current_ctx.name}'"], color="bright_cyan")
                    current_ctx = None
                    continue

                if cmd in ("clear", "cls"):
                    clear_screen()
                    continue

                if cmd in ("exit", "quit"):
                    print(color_text("👋 Saindo... Até logo!", **STYLE["dim"]))
                    break

                print_error(f"Comando inválido em '{current_ctx.name}': {cmd}")

        except (KeyboardInterrupt, EOFError):
            print()
            print(color_text("👋 Saindo... Até logo!", **STYLE["dim"]))
            break

if __name__ == "__main__":
    main()