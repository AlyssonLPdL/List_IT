from flask import Flask, Response, render_template, request, jsonify, abort
import sqlite3
import requests
import re
from datetime import datetime, timedelta, timezone
import subprocess
import json
from deep_translator import GoogleTranslator
import traceback
import time
from flask_caching import Cache
import threading
import os
import sys
from pathlib import Path
from urllib.parse import urlparse
import ipaddress
import socket
import hmac
from contextlib import closing

BASE_DIR = Path(__file__).resolve().parent
MAIN_DB = os.environ.get('LIST_IT_DB', str(BASE_DIR / 'list_it.db'))
WAITING_DB_PATH = os.environ.get('LIST_IT_WAITING_DB', str(BASE_DIR / 'waiting_list.db'))
app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024

@app.before_request
def _optional_auth():
    password = os.environ.get('LIST_IT_PASSWORD')
    if not password or request.endpoint == 'static':
        return None
    username = os.environ.get('LIST_IT_USERNAME', 'admin')
    auth = request.authorization
    if not auth or not hmac.compare_digest(auth.username or '', username) or not hmac.compare_digest(auth.password or '', password):
        return Response('Autenticação necessária', 401, {'WWW-Authenticate': 'Basic realm="List-IT"'})
    return None

@app.after_request
def _security_headers(resp):
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    resp.headers.setdefault('Referrer-Policy', 'same-origin')
    resp.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    return resp

def json_dict():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None

def clean_str(value, max_len=500):
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:max_len] if value else None

def valid_ids(value):
    if not isinstance(value, list):
        return None
    out=[]
    for item in value:
        if isinstance(item, bool):
            return None
        try:
            item=int(item)
        except (TypeError, ValueError):
            return None
        if item <= 0:
            return None
        if item not in out:
            out.append(item)
    return out

def parse_episode(value):
    if value in (None, ''):
        return None, True
    if isinstance(value, bool):
        return None, False
    try:
        number=float(value)
    except (TypeError, ValueError):
        return None, False
    if number < 0 or number > 100000:
        return None, False
    return (int(number) if number.is_integer() else number), True

def normalize_tags(value):
    if value is None:
        return ''
    if isinstance(value, (list, tuple)):
        raw=[str(x).strip() for x in value]
    elif isinstance(value, str):
        raw=[x.strip() for x in value.split(',')]
    else:
        return None
    out=[]; seen=set()
    for tag in raw:
        key=tag.casefold()
        if tag and key not in seen:
            seen.add(key); out.append(tag[:80])
    return ', '.join(out)

def parse_sinonimos(value):
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    if not value:
        return []
    if isinstance(value, str):
        try:
            parsed=json.loads(value)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
            if parsed:
                return [str(parsed).strip()]
        except (json.JSONDecodeError, TypeError):
            return [x.strip().strip('[]"\'') for x in re.split(r'[,;|]', value) if x.strip()]
    return [str(value).strip()]

def connect_db(path):
    conn=sqlite3.connect(path, timeout=10)
    conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA busy_timeout = 10000')
    try:
        conn.execute('PRAGMA journal_mode = WAL')
    except sqlite3.Error:
        pass
    return conn

index_tracker = {}
index_tracker_manga = {}

_git_lock = threading.Lock()

def safe_git_commit(message, max_retries=2):
    """Commita apenas os bancos, sem reset destrutivo. Push falho mantém commit local."""
    if os.environ.get('LIST_IT_GIT_BACKUP', '1') == '0':
        return True
    db_files=[]
    for path in (MAIN_DB, WAITING_DB_PATH):
        try:
            db_files.append(str(Path(path).resolve().relative_to(BASE_DIR)))
        except ValueError:
            continue
    if not db_files:
        return True
    with _git_lock:
        for attempt in range(max_retries):
            try:
                status = subprocess.run(['git','status','--porcelain','--',*db_files], cwd=BASE_DIR,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, text=True)
                if status.returncode != 0:
                    return False
                if status.stdout.strip():
                    add = subprocess.run(['git','add','--',*db_files], cwd=BASE_DIR,
                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10, text=True)
                    if add.returncode != 0:
                        return False
                    commit = subprocess.run(['git','commit','-m',message,'--',*db_files], cwd=BASE_DIR,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, text=True)
                    if commit.returncode != 0 and 'nothing to commit' not in (commit.stdout+commit.stderr).lower():
                        return False
                push = subprocess.run(['git','push'], cwd=BASE_DIR,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, text=True)
                if push.returncode == 0:
                    return True
                # Nunca resetar: o commit local preserva os dados para sincronização manual.
                print_warning(f'Git push falhou; commit local preservado. {push.stderr.strip()[:300]}')
                return False
            except (subprocess.TimeoutExpired, OSError) as e:
                print_warning(f'Backup Git indisponível: {e}')
                return False
    return False

# ===== LOGS ESTILIZADOS (para terminal) =====
try:
    import colorama
    colorama.init(autoreset=True)
except ImportError:
    colorama = None

def _color_text(text, color=None, style=None):
    if not colorama or not hasattr(sys.stdout, 'isatty') or not sys.stdout.isatty():
        return str(text)
    colors = {
        "black": "30", "red": "31", "green": "32", "yellow": "33",
        "blue": "34", "magenta": "35", "cyan": "36", "white": "37",
        "bright_black": "90", "bright_red": "91", "bright_green": "92",
        "bright_yellow": "93", "bright_blue": "94", "bright_magenta": "95",
        "bright_cyan": "96", "bright_white": "97"
    }
    styles = {"bright": "1", "dim": "2", "normal": "22"}
    codes = []
    if style and style in styles:
        codes.append(styles[style])
    if color and color in colors:
        codes.append(colors[color])
    if not codes:
        return str(text)
    return f"\033[{';'.join(codes)}m{text}\033[0m"

def print_info(text):
    print(_color_text(f"ℹ️  {text}", color="bright_blue", style="bright"))

def print_success(text):
    print(_color_text(f"✅ {text}", color="bright_green", style="bright"))

def print_warning(text):
    print(_color_text(f"⚠️  {text}", color="bright_yellow", style="bright"))

def print_error(text):
    print(_color_text(f"❌ {text}", color="bright_red", style="bright"))

def ensure_columns(db_path, table, columns):
    conn = connect_db(db_path)
    try:
        cur = conn.cursor()
        cur.execute(f"PRAGMA table_info({table})")
        existing = {row[1] for row in cur.fetchall()}
        if not existing:
            return
        for col_name, col_type in columns:
            if col_name not in existing:
                try:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")
                    print_success(f"Migração: coluna '{col_name}' adicionada em {table} ({db_path})")
                except sqlite3.OperationalError as e:
                    print_error(f"Erro ao adicionar coluna '{col_name}': {e}")
        conn.commit()
    finally:
        conn.close()

def init_db():
    """Cria as tabelas do banco de dados SQLite, caso não existam."""
    conn = connect_db(MAIN_DB)
    try:
        cursor = conn.cursor()
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS listas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS linhas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lista_id INTEGER NOT NULL,
                nome TEXT NOT NULL,
                alias TEXT,
                tags TEXT,
                conteudo TEXT NOT NULL,
                status TEXT NOT NULL,
                episodio INTEGER,
                opiniao TEXT NOT NULL,
                imagem_url TEXT,
                last_highlight TEXT,
                sinonimos TEXT,
                sinopse TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (lista_id) REFERENCES listas(id)
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sequencias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                descricao TEXT
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sequencia_itens (
                sequencia_id INTEGER NOT NULL,
                linha_id INTEGER NOT NULL,
                ordem INTEGER NOT NULL,
                PRIMARY KEY (sequencia_id, linha_id),
                FOREIGN KEY (sequencia_id) REFERENCES sequencias(id) ON DELETE CASCADE,
                FOREIGN KEY (linha_id) REFERENCES linhas(id) ON DELETE CASCADE
            )
        """)
        
        conn.commit()
    finally:
        conn.close()

init_db()

def get_db_connection():
    return connect_db(MAIN_DB)

# ============================================================
# NOVO: Banco de dados de espera (waiting_list.db)
# ============================================================

WAITING_DB = WAITING_DB_PATH

def init_waiting_db():
    """Cria as tabelas do banco de espera, com a coluna migrated."""
    with closing(connect_db(WAITING_DB)) as conn:
        cursor = conn.cursor()
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS listas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS linhas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lista_id INTEGER NOT NULL,
                nome TEXT NOT NULL,
                alias TEXT,
                tags TEXT,
                conteudo TEXT NOT NULL,
                status TEXT NOT NULL,
                episodio INTEGER,
                opiniao TEXT NOT NULL,
                imagem_url TEXT,
                last_highlight TEXT,
                sinonimos TEXT,
                sinopse TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                migrated INTEGER DEFAULT 0,   -- NOVA COLUNA
                FOREIGN KEY (lista_id) REFERENCES listas(id)
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sequencias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                descricao TEXT
            )
        """)
        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sequencia_itens (
                sequencia_id INTEGER NOT NULL,
                linha_id INTEGER NOT NULL,
                ordem INTEGER NOT NULL,
                PRIMARY KEY (sequencia_id, linha_id),
                FOREIGN KEY (sequencia_id) REFERENCES sequencias(id) ON DELETE CASCADE,
                FOREIGN KEY (linha_id) REFERENCES linhas(id) ON DELETE CASCADE
            )
        """)
        
        conn.commit()

init_waiting_db()

# --- Migrações do banco principal ---
ensure_columns(MAIN_DB, "linhas", [
    ("alias", "TEXT"),
    ("tags", "TEXT"),
    ("episodio", "INTEGER"),
    ("imagem_url", "TEXT"),
    ("last_highlight", "TEXT"),
    ("sinonimos", "TEXT"),
    ("sinopse", "TEXT"),
    ("created_at", "TIMESTAMP"),
])

# --- Migrações do banco de espera ---
ensure_columns(WAITING_DB_PATH, "linhas", [
    ("alias", "TEXT"),
    ("tags", "TEXT"),
    ("episodio", "INTEGER"),
    ("imagem_url", "TEXT"),
    ("last_highlight", "TEXT"),
    ("sinonimos", "TEXT"),
    ("sinopse", "TEXT"),
    ("created_at", "TIMESTAMP"),
    ("migrated", "INTEGER DEFAULT 0"),
])

# Preenche created_at e remove órfãos antigos de sequências
for _db in (MAIN_DB, WAITING_DB_PATH):
    _conn = connect_db(_db)
    try:
        _conn.execute("UPDATE linhas SET created_at = COALESCE(created_at, last_highlight, CURRENT_TIMESTAMP) WHERE created_at IS NULL")
        _conn.execute("DELETE FROM sequencia_itens WHERE linha_id NOT IN (SELECT id FROM linhas) OR sequencia_id NOT IN (SELECT id FROM sequencias)")
        _conn.commit()
    except Exception as e:
        print_warning(f"Manutenção inicial em {_db}: {e}")
    finally:
        _conn.close()


def get_waiting_db_connection():
    return connect_db(WAITING_DB)

# ============================================================
# ENDPOINTS: Listas de espera
# ============================================================

@app.route("/wait/listas", methods=["GET"])
@app.route("/waiting/listas", methods=["GET"])
def get_waiting_listas():
    conn = get_waiting_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM listas")
    listas = [{"id": row[0], "nome": row[1]} for row in cursor.fetchall()]
    conn.close()
    return jsonify(listas)

@app.route("/wait/listas", methods=["POST"])
@app.route("/waiting/listas", methods=["POST"])
def add_waiting_lista():
    data = json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    nome = clean_str(data.get("nome"),200)
    if not nome:
        return jsonify({"error": "Nome da lista é obrigatório"}), 400
    
    conn = get_waiting_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO listas (nome) VALUES (?)", (nome,))
    conn.commit(); lista_id=cursor.lastrowid; conn.close(); safe_git_commit(f"Criando lista de espera: {nome}")
    return jsonify({"id": lista_id, "nome": nome}),201

@app.route("/wait/listas/<int:lista_id>", methods=["DELETE"])
@app.route("/waiting/listas/<int:lista_id>", methods=["DELETE"])
def delete_waiting_lista(lista_id):
    conn = get_waiting_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT nome FROM listas WHERE id = ?", (lista_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"message": "Lista não encontrada."}), 404
    
    nome = row['nome']
    cursor.execute("DELETE FROM linhas WHERE lista_id = ?", (lista_id,))
    cursor.execute("DELETE FROM listas WHERE id = ?", (lista_id,))
    conn.commit(); conn.close(); safe_git_commit(f"Removendo lista de espera: {nome}")
    return jsonify({"message": f"Lista '{nome}' excluída com sucesso."})


# ============================================================
# ENDPOINTS: Linhas de espera
# ============================================================

@app.route("/wait/linhas/<int:lista_id>", methods=["GET"])
@app.route("/waiting/linhas/<int:lista_id>", methods=["GET"])
def get_waiting_linhas(lista_id):
    conn = get_waiting_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, lista_id, nome, alias, tags, conteudo, status, episodio,
            opiniao, imagem_url, last_highlight, sinopse, sinonimos, migrated, created_at
        FROM linhas WHERE lista_id = ? ORDER BY nome COLLATE NOCASE, id
    """, (lista_id,))
    linhas = []
    for row in cursor.fetchall():
        sinopse = row['sinopse'] or ""
        sinonimos = parse_sinonimos(row['sinonimos'])
        linhas.append({
            "id": row['id'],
            "lista_id": row['lista_id'],
            "nome": row['nome'], "alias": row['alias'],
            "tags": row['tags'] or "",
            "conteudo": row['conteudo'],
            "status": row['status'],
            "episodio": row['episodio'],
            "opiniao": row['opiniao'],
            "imagem_url": row['imagem_url'],
            "last_highlight": row['last_highlight'],
            "sinopse": sinopse,
            "sinonimos": sinonimos,
            "migrated": row['migrated'], "created_at": row['created_at']
        })
    conn.close()
    return jsonify(linhas)

@app.route("/wait/linhas", methods=["POST"])
@app.route("/waiting/linhas", methods=["POST"])
def add_waiting_linha():
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    lista_id=data.get('lista_id'); nome=clean_str(data.get('nome')); conteudo=clean_str(data.get('conteudo'),50); status=clean_str(data.get('status'),50); opiniao=clean_str(data.get('opiniao'),50)
    episodio,ok=parse_episode(data.get('episodio')); tags=normalize_tags(data.get('tags',''))
    if not isinstance(lista_id,int) or lista_id<=0 or not nome or not conteudo or not status or not opiniao or not ok or tags is None:
        return jsonify({"error":"Campos obrigatórios inválidos"}),400
    now=datetime.now(timezone.utc).isoformat()
    conn=get_waiting_db_connection(); cursor=conn.cursor()
    try:
        if not cursor.execute('SELECT 1 FROM listas WHERE id=?',(lista_id,)).fetchone():
            return jsonify({"error":"Lista não encontrada"}),404
        cursor.execute("""INSERT INTO linhas (lista_id,nome,alias,tags,conteudo,status,episodio,opiniao,imagem_url,sinonimos,sinopse,last_highlight,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",(lista_id,nome,clean_str(data.get('alias'),200),tags,conteudo,status,episodio,opiniao,
            clean_str(data.get('imagem_url'),2000) or '',json.dumps(parse_sinonimos(data.get('sinonimos',[])),ensure_ascii=False),
            str(data.get('sinopse') or '')[:10000],now,now))
        conn.commit(); linha_id=cursor.lastrowid
    finally: conn.close()
    safe_git_commit(f"Adicionando linha de espera: {nome}")
    return jsonify({"id":linha_id,"lista_id":lista_id,"nome":nome,"last_highlight":now}),201

@app.route("/wait/linhas/<int:linha_id>", methods=["PUT"])
@app.route("/waiting/linhas/<int:linha_id>", methods=["PUT"])
def update_waiting_linha(linha_id):
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    conn = get_waiting_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM linhas WHERE id = ?", (linha_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Linha não encontrada"}), 404
    
    updates = []
    params = []
    for field in ["nome","alias","tags","conteudo","status","episodio","opiniao","imagem_url","sinopse"]:
        if field in data:
            value=data[field]
            if field=='tags':
                value=normalize_tags(value)
                if value is None: conn.close(); return jsonify({"error":"tags inválidas"}),400
            elif field=='episodio':
                value,ok=parse_episode(value)
                if not ok: conn.close(); return jsonify({"error":"episodio inválido"}),400
            elif field in ('nome','conteudo','status','opiniao'):
                value=clean_str(value,500 if field=='nome' else 50)
                if not value: conn.close(); return jsonify({"error":f"{field} inválido"}),400
            elif field=='sinopse': value=str(value or '')[:10000]
            else: value=clean_str(value,2000)
            updates.append(f"{field} = ?"); params.append(value)
    
    if "sinonimos" in data:
        updates.append("sinonimos = ?")
        params.append(json.dumps(parse_sinonimos(data["sinonimos"]),ensure_ascii=False))
    
    if not updates:
        conn.close()
        return jsonify({"message": "Nenhum campo para atualizar"}), 200
    
    params.append(linha_id)
    cursor.execute(f"UPDATE linhas SET {', '.join(updates)} WHERE id = ?", params)
    conn.commit(); conn.close(); safe_git_commit(f"Atualizando linha de espera id: {linha_id}")
    return jsonify({"message": "Linha atualizada com sucesso!"})

@app.route("/wait/linhas/<int:linha_id>", methods=["DELETE"])
@app.route("/waiting/linhas/<int:linha_id>", methods=["DELETE"])
def delete_waiting_linha(linha_id):
    conn = get_waiting_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT nome FROM linhas WHERE id = ?", (linha_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"message": "Linha não encontrada."}), 404
    
    nome = row['nome']
    cursor.execute("DELETE FROM linhas WHERE id = ?", (linha_id,))
    conn.commit(); conn.close(); safe_git_commit(f"Removendo linha de espera: {nome}")
    return jsonify({"message": f"Linha '{nome}' excluída com sucesso."})

# ============================================================
# ENDPOINT: Tags globais (principal e waiting)
# ============================================================

@app.route("/tags/all", methods=["GET"])
def get_all_tags():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT tags FROM linhas")
    rows = cursor.fetchall()
    tags_set = set()
    for row in rows:
        if row['tags']:
            for tag in row['tags'].split(','):
                t = tag.strip()
                if t:
                    tags_set.add(t)
    conn.close()
    return jsonify(sorted(tags_set))

@app.route("/wait/tags/all", methods=["GET"])
@app.route("/waiting/tags/all", methods=["GET"])
def get_all_waiting_tags():
    conn = get_waiting_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT tags FROM linhas")
    rows = cursor.fetchall()
    tags_set = set()
    for row in rows:
        if row['tags']:
            for tag in row['tags'].split(','):
                t = tag.strip()
                if t:
                    tags_set.add(t)
    conn.close()
    return jsonify(sorted(tags_set))

# ============================================================
# MIGRAÇÃO: Banco de espera → Banco principal (com AniList)
# ============================================================

@app.route("/migrate/wait/to/main", methods=["POST"])
@app.route("/migrate/waiting/to/main", methods=["POST"])
def migrate_waiting_to_main():
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    dry_run=bool(data.get("dry_run",False)); lista_id_filter=data.get("lista_id")
    if lista_id_filter is not None and (not isinstance(lista_id_filter,int) or lista_id_filter<=0):
        return jsonify({"error":"lista_id inválido"}),400
    
    wait_conn = get_waiting_db_connection()
    main_conn = get_db_connection()
    wait_cursor = wait_conn.cursor()
    main_cursor = main_conn.cursor()
    
    if lista_id_filter is not None:
        wait_cursor.execute("SELECT id, nome FROM listas WHERE id = ?", (lista_id_filter,))
    else:
        wait_cursor.execute("SELECT id, nome FROM listas")
    
    waiting_lists = wait_cursor.fetchall()
    
    if not waiting_lists:
        wait_conn.close()
        main_conn.close()
        return jsonify({
            "mensagem": "Nenhuma lista no banco de espera.",
            "migrados": 0,
            "erros": []
        })
    
    resultados = {
        "listas_migradas": 0,
        "linhas_migradas": 0,
        "linhas_com_erro": 0,
        "erros": [],
        "detalhes": []
    }
    
    for wait_list in waiting_lists:
        wait_list_id = wait_list["id"]
        wait_list_nome = wait_list["nome"]
        
        main_cursor.execute("SELECT id FROM listas WHERE nome = ?", (wait_list_nome,))
        existing = main_cursor.fetchone()
        
        if dry_run:
            rows=wait_cursor.execute("SELECT nome FROM linhas WHERE lista_id=? AND COALESCE(migrated,0)=0 ORDER BY id",(wait_list_id,)).fetchall()
            resultados["detalhes"].append({"lista":wait_list_nome,"acao":"simularia criação" if not existing else "já existe","itens":[r['nome'] for r in rows],"total_itens":len(rows)})
            resultados["linhas_migradas"] += len(rows)
            continue
        
        if not existing:
            main_cursor.execute("INSERT INTO listas (nome) VALUES (?)", (wait_list_nome,))
            main_lista_id = main_cursor.lastrowid
            main_conn.commit()
        else:
            main_lista_id = existing["id"]
        
        wait_cursor.execute("""
            SELECT id, nome, alias, tags, conteudo, status, episodio, opiniao,
                   imagem_url, sinonimos, sinopse, last_highlight, created_at
              FROM linhas WHERE lista_id = ? AND COALESCE(migrated,0)=0 ORDER BY id
        """, (wait_list_id,))
        waiting_lines = wait_cursor.fetchall()
        
        for wl in waiting_lines:
            try:
                nome_item = wl["nome"]
                conteudo_type = wl["conteudo"]
                
                media_type = "ANIME" if conteudo_type.lower() in ["anime", "filme"] else "MANGA"
                imagem_url = wl["imagem_url"] or ""
                sinonimos = parse_sinonimos(wl["sinonimos"]); sinopse = wl["sinopse"] or ""
                details = fetch_media_details(nome_item, media_type) if (not imagem_url or 'placeholder' in imagem_url or len(sinonimos)<3 or not sinopse) else None
                if details:
                    if not imagem_url or 'placeholder' in imagem_url:
                        imagem_url = fetch_anime_image_url(nome_item) if media_type == "ANIME" else fetch_manga_image_url(nome_item)
                    if len(sinonimos)<3 and details.get("sinonimos"): sinonimos=details["sinonimos"]
                    if not sinopse and details.get("sinopse"): sinopse=details["sinopse"]
                
                main_cursor.execute("""
                    INSERT INTO linhas (lista_id,nome,alias,tags,conteudo,status,episodio,opiniao,imagem_url,sinonimos,sinopse,last_highlight,created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    main_lista_id, nome_item, wl["alias"], wl["tags"],
                    conteudo_type,
                    wl["status"],
                    wl["episodio"],
                    wl["opiniao"],
                    imagem_url,
                    json.dumps(sinonimos, ensure_ascii=False), sinopse, wl["last_highlight"], wl["created_at"]
                ))
                main_conn.commit()
                wait_cursor.execute("UPDATE linhas SET migrated=1 WHERE id=?", (wl["id"],)); wait_conn.commit()
                
                resultados["linhas_migradas"] += 1
                resultados["detalhes"].append({
                    "linha": nome_item,
                    "lista": wait_list_nome,
                    "status": "ok",
                    "imagem": "buscada" if details else "mantida"
                })
                
                wait_cursor.execute("DELETE FROM linhas WHERE id = ?", (wl["id"],))
                wait_conn.commit()
                
            except Exception as e:
                resultados["linhas_com_erro"] += 1
                resultados["erros"].append({
                    "linha": wl["nome"],
                    "lista": wait_list_nome,
                    "erro": str(e)
                })
                print_error(f"Erro ao migrar linha '{wl['nome']}': {e}")
        
        wait_cursor.execute("SELECT COUNT(*) FROM linhas WHERE lista_id = ?", (wait_list_id,))
        count = wait_cursor.fetchone()[0]
        if count == 0:
            wait_cursor.execute("DELETE FROM listas WHERE id = ?", (wait_list_id,))
            wait_conn.commit()
            resultados["listas_migradas"] += 1
    
    wait_conn.close(); main_conn.close()
    if not dry_run and (resultados["linhas_migradas"] or resultados["listas_migradas"]):
        safe_git_commit("Migração waiting -> main")
    return jsonify({
        "mensagem": "Simulação concluída!" if dry_run else "Migração concluída!",
        "listas_migradas": resultados["listas_migradas"],
        "linhas_migradas": resultados["linhas_migradas"],
        "linhas_com_erro": resultados["linhas_com_erro"],
        "erros": resultados["erros"],
        "detalhes": resultados["detalhes"][:20]
    })

@app.route("/migrate/wait/to/main/selective", methods=["POST"])
def migrate_wait_to_main_selective():
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    wait_list_id=data.get("wait_list_id"); linha_ids=valid_ids(data.get("linha_ids")); main_list_id=data.get("main_list_id")
    if not isinstance(wait_list_id,int) or wait_list_id<=0 or not linha_ids or not isinstance(main_list_id,int) or main_list_id<=0:
        return jsonify({"error": "wait_list_id, linha_ids e main_list_id são obrigatórios"}), 400
    
    wait_conn = get_waiting_db_connection()
    main_conn = get_db_connection()
    wait_cursor = wait_conn.cursor()
    main_cursor = main_conn.cursor()
    
    # Verifica se a lista principal existe
    main_cursor.execute("SELECT id FROM listas WHERE id = ?", (main_list_id,))
    if not main_cursor.fetchone():
        wait_conn.close()
        main_conn.close()
        return jsonify({"error": "Lista principal não encontrada"}), 404
    
    resultados = {
        "migrados": 0,
        "erros": []
    }
    
    for linha_id in linha_ids:
        # Busca a linha na espera
        wait_cursor.execute("""
            SELECT id,nome,alias,tags,conteudo,status,episodio,opiniao,imagem_url,sinonimos,sinopse,last_highlight,created_at,migrated
              FROM linhas WHERE id=? AND lista_id=?
        """, (linha_id, wait_list_id))
        linha = wait_cursor.fetchone()
        if not linha:
            resultados["erros"].append(f"Linha {linha_id} não encontrada na lista de espera")
            continue
        
        # Verifica se já foi migrada
        if (linha["migrated"] or 0) == 1:
            resultados["erros"].append(f"Linha {linha_id} já foi migrada anteriormente")
            continue
        
        # Tenta buscar dados da AniList (opcional, mas mantemos)
        nome_item = linha["nome"]
        conteudo_type = linha["conteudo"]
        media_type = "ANIME" if conteudo_type.lower() in ["anime", "filme"] else "MANGA"
        imagem_url=linha["imagem_url"] or ""; sinonimos=parse_sinonimos(linha["sinonimos"]); sinopse=linha["sinopse"] or ""
        details = fetch_media_details(nome_item, media_type) if (not imagem_url or 'placeholder' in imagem_url or len(sinonimos)<3 or not sinopse) else None
        if details:
            if not imagem_url or 'placeholder' in imagem_url: imagem_url=fetch_anime_image_url(nome_item) if media_type=="ANIME" else fetch_manga_image_url(nome_item)
            if len(sinonimos)<3 and details.get("sinonimos"): sinonimos=details["sinonimos"]
            if not sinopse and details.get("sinopse"): sinopse=details["sinopse"]
        
        # Insere na lista principal
        try:
            main_cursor.execute("""
                INSERT INTO linhas (lista_id,nome,alias,tags,conteudo,status,episodio,opiniao,imagem_url,sinonimos,sinopse,last_highlight,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                main_list_id, nome_item, linha["alias"], linha["tags"],
                conteudo_type,
                linha["status"],
                linha["episodio"],
                linha["opiniao"],
                imagem_url,
                json.dumps(sinonimos, ensure_ascii=False), sinopse, linha["last_highlight"], linha["created_at"]
            ))
            main_conn.commit()
            
            # Marca como migrado na espera
            wait_cursor.execute("UPDATE linhas SET migrated = 1 WHERE id = ?", (linha_id,))
            wait_conn.commit()
            
            resultados["migrados"] += 1
        except Exception as e:
            resultados["erros"].append(f"Erro ao migrar linha {linha_id}: {str(e)}")
    
    wait_conn.close(); main_conn.close()
    if resultados["migrados"]: safe_git_commit("Migração seletiva waiting -> main")
    # (Opcional) commits git - mantive apenas como exemplo, mas pode ser removido
    # subprocess.run(['git', 'add', 'list_it.db'])
    # subprocess.run(['git', 'commit', '-m', f"Migração seletiva para lista {main_list_id}"])
    # subprocess.run(['git', 'push'])
    
    return jsonify(resultados)

@app.route("/move/items", methods=["POST"])
def move_items():
    """
    Move itens de uma lista para outra no banco principal.
    Payload: { origem_lista_id, destino_lista_id, item_ids: [...] }
    """
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    origem=data.get("origem_lista_id"); destino=data.get("destino_lista_id"); item_ids=valid_ids(data.get("item_ids"))
    if not isinstance(origem,int) or origem<=0 or not isinstance(destino,int) or destino<=0 or not item_ids:
        return jsonify({"error": "origem_lista_id, destino_lista_id e item_ids são obrigatórios"}), 400

    if origem == destino:
        return jsonify({"error": "Origem e destino não podem ser a mesma lista"}), 400

    conn = get_db_connection()
    cursor = conn.cursor()

    # Verifica se as listas existem
    cursor.execute("SELECT id FROM listas WHERE id = ?", (origem,))
    if not cursor.fetchone():
        conn.close()
        return jsonify({"error": "Lista de origem não encontrada"}), 404
    cursor.execute("SELECT id FROM listas WHERE id = ?", (destino,))
    if not cursor.fetchone():
        conn.close()
        return jsonify({"error": "Lista de destino não encontrada"}), 404

    resultados = {"movidos": 0, "erros": []}
    for item_id in item_ids:
        # Verifica se o item existe e pertence à origem
        cursor.execute("SELECT id, nome FROM linhas WHERE id = ? AND lista_id = ?", (item_id, origem))
        row = cursor.fetchone()
        if not row:
            resultados["erros"].append(f"Item {item_id} não encontrado na lista de origem")
            continue
        # Atualiza
        try:
            cursor.execute("UPDATE linhas SET lista_id = ? WHERE id = ?", (destino, item_id))
            conn.commit()
            resultados["movidos"] += 1
        except Exception as e:
            resultados["erros"].append(f"Erro ao mover item {item_id}: {str(e)}")
    conn.close()
    if resultados["movidos"]: safe_git_commit(f"Movendo itens da lista {origem} para {destino}")
    # (Opcional) commits git
    # subprocess.run(['git', 'push'])

    return jsonify(resultados)

@app.route("/wait/clear", methods=["DELETE"])
@app.route("/waiting/clear", methods=["DELETE"])
def clear_waiting_db():
    confirm = request.args.get("confirm", "false").lower() == "true"
    if not confirm:
        return jsonify({"error": "Use ?confirm=true para confirmar"}), 400
    
    with closing(connect_db(WAITING_DB)) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM sequencia_itens")
        cursor.execute("DELETE FROM sequencias")
        cursor.execute("DELETE FROM linhas")
        cursor.execute("DELETE FROM listas")
        conn.commit()
    safe_git_commit("Limpando banco de espera")
    return jsonify({"mensagem": "Banco de espera limpo com sucesso."})

# ============================================================
# ROTAS EXISTENTES (mantidas)
# ============================================================

cache = Cache(app, config={
    'CACHE_TYPE': 'SimpleCache',
    'CACHE_DEFAULT_TIMEOUT': 86400
})

@app.route("/")
def index():
    return render_template("index.html")

def _public_https_url(url):
    try:
        parsed=urlparse(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            return False
        infos=socket.getaddrinfo(parsed.hostname,443,type=socket.SOCK_STREAM)
        for info in infos:
            ip=ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
                return False
        return bool(infos)
    except Exception:
        return False

@app.route("/proxy_image")
def proxy_image():
    url=(request.args.get("url") or '').strip()
    if not _public_https_url(url):
        return jsonify({"error":"URL de imagem inválida."}),400
    try:
        for _ in range(4):
            resp=requests.get(url,stream=True,timeout=(3,10),allow_redirects=False,headers={'User-Agent':'List-IT/1.0'})
            if resp.status_code in (301,302,303,307,308):
                url=resp.headers.get('Location','')
                resp.close()
                if not _public_https_url(url):
                    return jsonify({"error":"Redirecionamento inválido."}),400
                continue
            break
        else:
            return jsonify({"error":"Muitos redirecionamentos."}),400
        if resp.status_code != 200:
            resp.close(); return jsonify({"error":"Imagem não encontrada."}),404
        content_type=(resp.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        if not content_type.startswith('image/'):
            resp.close(); return jsonify({"error":"Conteúdo não é imagem."}),415
        chunks=[]; total=0
        for chunk in resp.iter_content(65536):
            total+=len(chunk)
            if total>8*1024*1024:
                resp.close(); return jsonify({"error":"Imagem muito grande."}),413
            chunks.append(chunk)
        resp.close()
        out=Response(b''.join(chunks),200,{'Content-Type':content_type,'Cache-Control':'public, max-age=86400'})
        out.headers['Access-Control-Allow-Origin']='*'
        return out
    except requests.RequestException:
        return jsonify({"error":"Falha ao buscar imagem."}),502

@app.route("/listas", methods=["GET"])
def get_listas():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id,nome FROM listas ORDER BY nome COLLATE NOCASE,id")
    listas=[{"id":row[0],"nome":row[1]} for row in cursor.fetchall()]; conn.close(); return jsonify(listas)

@app.route("/listas", methods=["POST"])
def add_lista():
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    nome=clean_str(data.get('nome'),200)
    if not nome: return jsonify({"error":"Nome da lista é obrigatório"}),400
    conn=get_db_connection(); cursor=conn.cursor()
    try:
        cursor.execute("INSERT INTO listas (nome) VALUES (?)",(nome,)); conn.commit(); lista_id=cursor.lastrowid
    finally: conn.close()
    safe_git_commit(f"Criando Lista: {nome} id: {lista_id}")
    return jsonify({"id":lista_id,"nome":nome}),201

@app.route("/listas/<int:lista_id>", methods=["DELETE"])
def delete_lista(lista_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT nome FROM listas WHERE id = ?", (lista_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"message": "Lista não encontrada."}), 404
    nome = row['nome']
    try:
        cursor.execute("DELETE FROM sequencia_itens WHERE linha_id IN (SELECT id FROM linhas WHERE lista_id=?)",(lista_id,))
        cursor.execute("DELETE FROM linhas WHERE lista_id = ?", (lista_id,))
        cursor.execute("DELETE FROM listas WHERE id = ?", (lista_id,))
        conn.commit()
        conn.close()
        safe_git_commit(f"Removendo Lista: {nome} id: {lista_id}")
        return jsonify({"message": "Lista excluída com sucesso."})
    except Exception as e:
        print(f"[DELETE_LISTA] Erro: {e}")
        return jsonify({"message": "Erro ao deletar lista."}), 500

def fetch_anime_image_url(query, rotate=False):
    url = "https://graphql.anilist.co"
    query_graphql = """
        query($search: String) {
            Page(page: 1, perPage: 5) {
                media(search: $search, type: ANIME) {
                    title { romaji english }
                    coverImage { large }
                }
            }
        }
    """
    clean_query = query.strip().replace('-', ' ').replace('_', ' ')
    clean_query = re.sub(r'[^\w\s]', ' ', clean_query); clean_query=re.sub(r'\s+',' ',clean_query).strip()
    variables = {'search': clean_query}
    try:
        print_info(f"Buscando imagem do anime: '{clean_query}'")
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'List_IT/1.0 (+https://github.com)'
        }
        response = requests.post(url, json={'query': query_graphql, 'variables': variables}, headers=headers, timeout=10)
        if response.status_code == 200:
            data = response.json()
            media = data['data']['Page']['media']
            if media:
                chosen_index = ((index_tracker.get(clean_query,-1)+1)%len(media)) if rotate else 0
                if rotate: index_tracker[clean_query]=chosen_index
                image_url = ((media[chosen_index].get('coverImage') or {}).get('large') or '').strip()
                if not image_url: return 'https://via.placeholder.com/300x450.png?text=Sem+Capa'
                return image_url
            else:
                print_warning(f"Nenhum anime encontrado para '{clean_query}'")
        elif response.status_code == 403:
            print(f"[ANISEARCH] 403 Forbidden.")
        else:
            print_error(f"Erro na busca de imagem: HTTP {response.status_code}")
    except Exception as e:
        print_error(f"Exceção na busca de imagem: {e}")
    return 'https://via.placeholder.com/300x450.png?text=Sem+Capa'

@app.route('/search_images', methods=['GET'])
def search_images():
    """
    Retorna resultados ricos da AniList (até 20) para seleção no modal.
    Mantém compatibilidade com o formato antigo (image_urls) para não
    quebrar chamadas existentes.
    """
    query = request.args.get('q', '').strip()
    content_type = request.args.get('type', 'anime').lower()

    if not query:
        return jsonify({'error': 'Query parameter is required'}), 400

    if content_type not in ('anime','manga'): return jsonify({'error':'type deve ser anime ou manga'}),400
    media_type = 'ANIME' if content_type == 'anime' else 'MANGA'

    graphql_query = """
        query($search: String) {
            Page(page: 1, perPage: 20) {
                media(search: $search, type: %s) {
                    id
                    title { romaji english native }
                    coverImage { large }
                    description(asHtml: false)
                    synonyms
                    format
                }
            }
        }
    """ % media_type

    # NÃO limpa pontuação — a AniList lida bem com apóstrofos, "?" etc.
    variables = {'search': query}

    try:
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'List_IT/1.0 (+https://github.com)'
        }
        response = requests.post(
            url_graphql := "https://graphql.anilist.co",
            json={'query': graphql_query, 'variables': variables},
            headers=headers,
            timeout=15
        )

        if response.status_code != 200:
            return jsonify({
                'results': [], 'image_urls': [], 'total': 0,
                'query': query, 'error': f'API {response.status_code}'
            }), 500

        media_list = response.json()['data']['Page']['media'] or []

        results = []
        seen = set()
        for m in media_list:
            img = (m.get('coverImage') or {}).get('large') or ''
            if not img or img in seen:
                continue
            seen.add(img)
            results.append({
                'id':            m['id'],
                'title_romaji':  (m['title'] or {}).get('romaji')  or '',
                'title_english': (m['title'] or {}).get('english') or '',
                'title_native':  (m['title'] or {}).get('native')  or '',
                'image_url':     img,
                'description':   m.get('description') or '',
                'synonyms':      m.get('synonyms') or [],
                'format':        m.get('format') or '',
            })

        return jsonify({
            'results':    results,
            'image_urls': [r['image_url'] for r in results],  # compat legado
            'total':      len(results),
            'query':      query
        })

    except Exception as e:
        return jsonify({
            'results': [], 'image_urls': [], 'total': 0,
            'query': query, 'error': str(e)
        }), 500

def fetch_manga_image_url(query, rotate=False):
    url = "https://graphql.anilist.co"
    query_graphql = """
        query($search: String) {
            Page(page: 1, perPage: 5) {
                media(search: $search, type: MANGA) {
                    title { romaji english }
                    coverImage { large }
                }
            }
        }
    """
    clean_query = query.strip().replace('-', ' ').replace('_', ' ')
    clean_query = re.sub(r'[^\w\s]', ' ', clean_query); clean_query=re.sub(r'\s+',' ',clean_query).strip()
    variables = {'search': clean_query}
    try:
        print(f"[MANGASEARCH] Buscando imagem para (mangá): '{clean_query}'")
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'List_IT/1.0 (+https://github.com)'
        }
        response = requests.post(url, json={'query': query_graphql, 'variables': variables}, headers=headers, timeout=10)
        if response.status_code == 200:
            data = response.json()
            media = data['data']['Page']['media']
            if media:
                chosen_index = ((index_tracker_manga.get(clean_query,-1)+1)%len(media)) if rotate else 0
                if rotate: index_tracker_manga[clean_query]=chosen_index
                image_url = ((media[chosen_index].get('coverImage') or {}).get('large') or '').strip()
                if not image_url: return 'https://via.placeholder.com/300x450.png?text=Sem+Capa'
                return image_url
            else:
                print(f"[MANGASEARCH] Nenhum mangá encontrado para: '{clean_query}'")
        elif response.status_code == 403:
            print(f"[MANGASEARCH] 403 Forbidden.")
        else:
            print(f"[MANGASEARCH] Erro: {response.status_code}")
    except Exception as e:
        print(f"[MANGASEARCH] Exceção: {e}")
    return 'https://via.placeholder.com/300x450.png?text=Sem+Capa'

@app.route('/search_image', methods=['GET'])
def search_image():
    query = request.args.get('q', '').strip()
    content_type = request.args.get('type', 'anime').lower()
    if not query:
        return jsonify({'error': 'Query parameter is required'}), 400
    rotate=request.args.get('rotate','0') in ('1','true','yes')
    if content_type == 'anime':
        image_url = fetch_anime_image_url(query, rotate=rotate)
    elif content_type == 'manga':
        image_url = fetch_manga_image_url(query, rotate=rotate)
    else:
        return jsonify({'error': 'Invalid content type. Use "anime" or "manga".'}), 400
    return jsonify({'image_url': image_url})

@app.route("/linhas/<int:linha_id>/imagem", methods=["PUT"])
def update_linha_imagem(linha_id):
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    imagem_url=clean_str(data.get('imagem_url'),2000)
    if not imagem_url or not re.match(r'^https?://',imagem_url): return jsonify({"error":"imagem_url inválida"}),400
    conn=get_db_connection(); cursor=conn.cursor()
    try:
        row=cursor.execute("SELECT nome FROM linhas WHERE id=?",(linha_id,)).fetchone()
        if not row: return jsonify({"error":"Linha não encontrada"}),404
        cursor.execute("UPDATE linhas SET imagem_url=? WHERE id=?",(imagem_url,linha_id)); conn.commit(); nome=row[0]
    finally: conn.close()
    safe_git_commit(f"Atualizando Imagem da Linha: {nome} id: {linha_id}")
    return jsonify({"message":"Imagem atualizada com sucesso!","imagem_url":imagem_url})

@app.route('/refresh_images', methods=['POST'])
def refresh_images():
    conn = connect_db(MAIN_DB)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, nome, conteudo FROM linhas
        WHERE imagem_url IS NULL OR TRIM(imagem_url)='' OR imagem_url LIKE '%placeholder%'
    """)
    linhas_com_erro = cursor.fetchall()
    atualizados = 0
    for linha_id, nome, conteudo in linhas_com_erro:
        content_type = 'anime' if str(conteudo or '').lower() in ['anime','filme'] else 'manga'
        image_url = fetch_anime_image_url(nome) if content_type == 'anime' else fetch_manga_image_url(nome)
        if 'via.placeholder.com' not in image_url:
            cursor.execute("UPDATE linhas SET imagem_url = ? WHERE id = ?", (image_url, linha_id)); conn.commit()
            atualizados += 1
    conn.close()
    if atualizados > 0:
        commit_message = f"Refresh de imagens: {atualizados} imagens atualizadas"
        safe_git_commit(commit_message)
    return jsonify({'mensagem': f'{atualizados} imagens atualizadas com sucesso.'})

@app.route('/update_image_url', methods=['POST'])
def update_image_url():
    data=json_dict()
    if data is None: return jsonify({'error':'JSON inválido'}),400
    linha_id=data.get('id'); new_url=clean_str(data.get('new_url'),2000)
    if not isinstance(linha_id,int) or linha_id<=0 or not new_url or not re.match(r'^https?://',new_url):
        return jsonify({'error':'Dados inválidos.'}),400
    conn=connect_db(MAIN_DB); cursor=conn.cursor()
    try:
        row=cursor.execute("SELECT nome FROM linhas WHERE id=?",(linha_id,)).fetchone()
        if not row: return jsonify({'error':'Linha não encontrada'}),404
        cursor.execute("UPDATE linhas SET imagem_url=? WHERE id=?",(new_url,linha_id)); conn.commit(); nome=row[0]
    finally: conn.close()
    safe_git_commit(f"Atualizando URL da Imagem: {nome} id: {linha_id}")
    return jsonify({'mensagem':'Imagem atualizada com sucesso.'})

def fetch_media_details(query, media_type="ANIME", retries=3):
    url = "https://graphql.anilist.co"
    gql = """
    query($search: String) {
      Page(page: 1, perPage: 5) {
        media(search: $search, type: %s) {
          title { romaji english }
          synonyms
          description
        }
      }
    }
    """ % media_type
    vars = {"search": query.strip()}
    for attempt in range(1, retries + 1):
        try:
            resp = requests.post(url, json={"query": gql, "variables": vars}, timeout=(3,12))
            resp.raise_for_status()
            media = resp.json()["data"]["Page"]["media"]
            if not media:
                return None
            m = media[0]
            romaji = m["title"].get("romaji") or ""
            english = m["title"].get("english") or ""
            synonyms_raw = m.get("synonyms") or []
            sinonimos = []
            if english:
                sinonimos.append(english)
            espanhol = next((s for s in synonyms_raw if re.search(r'\b(la|el|mi|de|una|un|los|las)\b', s.lower())), None)
            if espanhol and espanhol not in sinonimos:
                sinonimos.append(espanhol)
            if romaji and romaji not in sinonimos:
                sinonimos.append(romaji)
            for s in synonyms_raw:
                if s not in sinonimos:
                    sinonimos.append(s)
                if len(sinonimos) >= 3:
                    break
            sinopse = m.get("description") or ""
            return {
                "romaji": romaji,
                "english": english,
                "sinonimos": sinonimos,
                "sinopse": sinopse
            }
        except requests.exceptions.HTTPError as e:
            if resp.status_code == 429:
                wait = min(2*attempt,5)
                print(f"🚦 Rate limited (429). Esperando {wait}s...")
                time.sleep(wait)
            else:
                print(f"❌ Erro HTTP: {e}")
                break
        except Exception as e:
            print(f"❌ Erro geral: {e}")
            break
        time.sleep(0.3)
    return None

@app.route("/search_details", methods=["GET"])
def search_details():
    q = request.args.get("q", "").strip()
    t = request.args.get("type", "anime").lower()
    if not q:
        return jsonify({"error": "q param missing"}), 400
    if t not in ('anime','manga'): return jsonify({'error':'type inválido'}),400
    typ='ANIME' if t=='anime' else 'MANGA'
    with closing(connect_db(MAIN_DB)) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """SELECT sinopse,sinonimos FROM linhas WHERE nome=? COLLATE NOCASE
               AND ((?='ANIME' AND LOWER(conteudo) IN ('anime','filme')) OR (?='MANGA' AND LOWER(conteudo) NOT IN ('anime','filme')))
               ORDER BY id LIMIT 1""",(q,typ,typ)
        )
        row = cursor.fetchone()
    if row:
        sinopse_db, sinonimos_str = row
        try:
            sinonimos_db = parse_sinonimos(sinonimos_str)
        except Exception:
            sinonimos_db = []
        if sinopse_db and len(sinonimos_db) >= 3:
            return jsonify({
                "sinopse": sinopse_db,
                "sinonimos": sinonimos_db
            })
    details = fetch_media_details(q, typ)
    if not details:
        return jsonify({"error": "Not found"}), 404
    return jsonify({
        "sinopse": details["sinopse"],
        "sinonimos": details["sinonimos"]
    })

@app.route("/linhas/<int:lista_id>/faltantes", methods=["GET"])
def listar_faltantes(lista_id):
    with closing(connect_db(MAIN_DB)) as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, nome, conteudo,
                   COALESCE(imagem_url, '')  AS imagem_url,
                   COALESCE(sinopse, '')     AS sinopse,
                   COALESCE(sinonimos, '[]') AS sinonimos_str
              FROM linhas
             WHERE lista_id = ?
        """, (lista_id,))
        rows = cur.fetchall()
    faltantes = []
    for id_, nome, conteudo, img, sinopse, sinon_str in rows:
        syn = parse_sinonimos(sinon_str)
        falta_imagem   = (not img) or "placeholder.com" in img
        falta_sinopse  = not sinopse.strip()
        falta_synonyms = len(syn) < 3
        if falta_imagem or falta_sinopse or falta_synonyms:
            faltantes.append({
                "id":        id_,
                "nome":      nome,
                "conteudo":  conteudo,
                "imagem_url": img,
                "sinopse":   sinopse,
                "sinonimos": syn
            })
    return jsonify(faltantes)

@app.route("/linhas/<int:linha_id>/details", methods=["PUT"])
def update_linha_details(linha_id):
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    sinopse=data.get('sinopse'); sinonimos=data.get('sinonimos')
    if not isinstance(sinopse,str) or not isinstance(sinonimos,list):
        return jsonify({"error":"sinopse deve ser texto e sinonimos uma lista"}),400
    with closing(connect_db(MAIN_DB)) as conn:
        cursor=conn.cursor()
        if not cursor.execute("SELECT 1 FROM linhas WHERE id=?",(linha_id,)).fetchone():
            return jsonify({"error":"Linha não encontrada"}),404
        # Não apaga dados bons com valores vazios vindos de uma busca fraca.
        row=cursor.execute("SELECT sinopse,sinonimos FROM linhas WHERE id=?",(linha_id,)).fetchone()
        final_sinopse=sinopse.strip() or (row[0] or '')
        final_sinonimos=parse_sinonimos(sinonimos) or parse_sinonimos(row[1])
        cursor.execute("UPDATE linhas SET sinonimos=?,sinopse=? WHERE id=?",(json.dumps(final_sinonimos,ensure_ascii=False),final_sinopse[:10000],linha_id)); conn.commit()
    safe_git_commit(f"Atualizando detalhes da linha id: {linha_id}")
    return jsonify({"message":"Details updated"}),200

@app.route("/translate", methods=["POST"])
def translate():
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    text=data.get('text'); target=data.get('target_lang','pt')
    if not isinstance(text,str) or not text.strip() or len(text)>5000:
        return jsonify({"error":"Texto inválido"}),400
    if target not in ('pt','en','es','ja'):
        return jsonify({"error":"Idioma não suportado"}),400
    try:
        return jsonify({"traducao":GoogleTranslator(source='auto',target=target).translate(text)})
    except Exception as e:
        return jsonify({"error":str(e)}),502

@app.route("/refresh_details", methods=["POST"])
def refresh_all_details():
    print_info("Iniciando refresh de detalhes...")
    conn = connect_db(MAIN_DB)
    cur = conn.cursor()
    cur.execute("""
      SELECT id, nome, conteudo FROM linhas
      WHERE sinonimos IS NULL OR TRIM(sinonimos) IN ('','[]') OR sinopse IS NULL OR TRIM(sinopse) IN ('','[]')
    """)
    to_update = cur.fetchall()
    conn.close()
    print_info(f"Encontrados {len(to_update)} itens para atualizar.")
    updated = 0
    for idx, (linha_id, nome, conteudo) in enumerate(to_update, 1):
        media_type = 'anime' if str(conteudo or '').lower() in ['anime','filme'] else 'manga'
        print_info(f"Buscando detalhes para '{nome}' ({media_type})...")
        det = fetch_media_details(nome, media_type.upper())
        if det:
            has_data = det["romaji"] or det["english"] or det["sinonimos"] or det["sinopse"]
            if has_data:
                try:
                    conn = connect_db(MAIN_DB)
                    cur = conn.cursor()
                    existing=cur.execute("SELECT sinopse,sinonimos FROM linhas WHERE id=?",(linha_id,)).fetchone()
                    final_sinopse=(existing[0] or '').strip() or det.get('sinopse','')
                    final_sinonimos=parse_sinonimos(existing[1])
                    if len(final_sinonimos)<3 and det.get('sinonimos'): final_sinonimos=det['sinonimos']
                    cur.execute("UPDATE linhas SET sinonimos=?,sinopse=? WHERE id=?",(json.dumps(final_sinonimos,ensure_ascii=False),final_sinopse,linha_id))
                    conn.commit()
                    conn.close()
                    print_success(f"Linha {linha_id} atualizada com detalhes.")
                    updated += 1
                except Exception as e:
                    print_error(f"Erro ao atualizar linha {linha_id}: {e}")
            else:
                print_warning("Nenhum detalhe relevante encontrado, não atualizado.")
        else:
            print_warning("Nenhum dado encontrado na AniList.")
        time.sleep(0.5)
    if updated: safe_git_commit("Refresh de detalhes")
    print_success(f"Refresh finalizado: {updated} de {len(to_update)} itens atualizados.")
    return jsonify({"updated": updated})

@app.route("/linhas/<int:lista_id>", methods=["GET"])
def get_linhas(lista_id):
    conn=get_db_connection(); cursor=conn.cursor()
    try:
        if not cursor.execute("SELECT 1 FROM listas WHERE id=?",(lista_id,)).fetchone():
            return jsonify({"error":"Lista não encontrada"}),404
        rows=cursor.execute("""SELECT id,lista_id,nome,alias,tags,conteudo,status,episodio,opiniao,imagem_url,last_highlight,sinopse,sinonimos,created_at
            FROM linhas WHERE lista_id=? ORDER BY nome COLLATE NOCASE,id""",(lista_id,)).fetchall()
    finally: conn.close()
    linhas=[]
    for row in rows:
        sinopse=row['sinopse'] or ''; sinonimos=parse_sinonimos(row['sinonimos'])
        linhas.append({"id":row['id'],"lista_id":row['lista_id'],"nome":row['nome'],"alias":row['alias'],
            "tags":row['tags'] or '',"conteudo":row['conteudo'],"status":row['status'],"episodio":row['episodio'],
            "opiniao":row['opiniao'],"imagem_url":row['imagem_url'] or '',"last_highlight":row['last_highlight'],
            "sinopse":sinopse,"sinonimos":sinonimos,"created_at":row['created_at'],
            "needs_details":not (sinopse.strip() and len(sinonimos)>=3)})
    return jsonify(linhas)

@app.route("/linhas", methods=["POST"])
def add_linha():
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    lista_id=data.get('lista_id'); nome=clean_str(data.get('nome')); conteudo=clean_str(data.get('conteudo'),50)
    status=clean_str(data.get('status'),50); opiniao=clean_str(data.get('opiniao'),50)
    episodio,ok=parse_episode(data.get('episodio')); tags=normalize_tags(data.get('tags',''))
    if not isinstance(lista_id,int) or lista_id<=0 or not nome or not conteudo or not status or not opiniao or not ok or tags is None:
        return jsonify({"error":"Campos obrigatórios inválidos"}),400
    now=datetime.now(timezone.utc).isoformat(); conn=get_db_connection(); cursor=conn.cursor()
    try:
        if not cursor.execute("SELECT 1 FROM listas WHERE id=?",(lista_id,)).fetchone():
            return jsonify({"error":"Lista não encontrada"}),404
        cursor.execute("""INSERT INTO linhas (lista_id,nome,alias,tags,conteudo,status,episodio,opiniao,last_highlight,imagem_url,sinopse,sinonimos,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",(lista_id,nome,clean_str(data.get('alias'),200),tags,conteudo,status,episodio,opiniao,now,
            clean_str(data.get('imagem_url'),2000) or '',str(data.get('sinopse') or '')[:10000],
            json.dumps(parse_sinonimos(data.get('sinonimos',[])),ensure_ascii=False),now))
        conn.commit(); linha_id=cursor.lastrowid
    finally: conn.close()
    safe_git_commit(f"Adicionando Linha: {nome} id: {linha_id}")
    return jsonify({"id":linha_id,"lista_id":lista_id,"nome":nome,"last_highlight":now}),201

@app.route("/linhas/<int:linha_id>", methods=["PUT"])
def update_linha(linha_id):
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    conn=get_db_connection(); cursor=conn.cursor()
    try:
        existing=cursor.execute("SELECT nome,alias,conteudo,status,episodio,opiniao,tags FROM linhas WHERE id=?",(linha_id,)).fetchone()
        if not existing: return jsonify({"error":"Linha não encontrada"}),404
        values=dict(existing)
        for field in ('nome','conteudo','status','opiniao'):
            if field in data:
                value=clean_str(data.get(field),500 if field=='nome' else 50)
                if not value: return jsonify({"error":f"{field} inválido"}),400
                values[field]=value
        if 'alias' in data: values['alias']=clean_str(data.get('alias'),200)
        if 'episodio' in data:
            value,ok=parse_episode(data.get('episodio'))
            if not ok: return jsonify({"error":"episodio inválido"}),400
            values['episodio']=value
        if 'tags' in data:
            value=normalize_tags(data.get('tags'))
            if value is None: return jsonify({"error":"tags inválidas"}),400
            values['tags']=value
        cursor.execute("""UPDATE linhas SET nome=?,alias=?,conteudo=?,status=?,episodio=?,opiniao=?,tags=? WHERE id=?""",
            (values['nome'],values['alias'],values['conteudo'],values['status'],values['episodio'],values['opiniao'],values['tags'],linha_id))
        conn.commit(); nome=values['nome']
    finally: conn.close()
    safe_git_commit(f"Atualizando Linha: {nome} id: {linha_id}")
    return jsonify({"message":"Linha atualizada com sucesso!"})

@app.route("/linhas/<int:linha_id>", methods=["DELETE"])
def delete_linha(linha_id):
    conn=get_db_connection(); cursor=conn.cursor()
    try:
        row=cursor.execute("SELECT nome FROM linhas WHERE id=?",(linha_id,)).fetchone()
        if not row: return jsonify({"error":"Linha não encontrada"}),404
        nome=row['nome']
        cursor.execute("DELETE FROM sequencia_itens WHERE linha_id=?",(linha_id,))
        cursor.execute("DELETE FROM linhas WHERE id=?",(linha_id,)); conn.commit()
    finally: conn.close()
    safe_git_commit(f"Removendo Linha: {nome} id: {linha_id}")
    return jsonify({"message":"Linha excluída com sucesso!"})

def _parse_datetime(value):
    if not value: return None
    try:
        text=str(value).strip().replace('Z','+00:00')
        dt=datetime.fromisoformat(text)
        if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None

@app.route('/to_highlight/<int:lista_id>')
def to_highlight(lista_id):
    conn=get_db_connection(); cursor=conn.cursor()
    try:
        rows=cursor.execute("""SELECT id,lista_id,nome,alias,imagem_url,tags,conteudo,status,episodio,opiniao,sinopse,sinonimos,last_highlight
            FROM linhas WHERE lista_id=? ORDER BY nome COLLATE NOCASE,id""",(lista_id,)).fetchall()
    finally: conn.close()
    cutoff=datetime.now(timezone.utc)-timedelta(days=20); out=[]
    for row in rows:
        conteudo=str(row['conteudo'] or '').strip().casefold(); status=str(row['status'] or '').strip().casefold()
        eligible=(conteudo in ('anime','filme') and status=='vendo') or (conteudo in ('manga','mangá','webtoon','manhwa','novel') and status=='lendo')
        if not eligible: continue
        last=_parse_datetime(row['last_highlight'])
        if last and last>cutoff: continue
        item=dict(row); item['tags']=item['tags'] or ''; item['sinonimos']=parse_sinonimos(item['sinonimos']); out.append(item)
    out.sort(key=lambda x:(_parse_datetime(x['last_highlight']) or datetime.min.replace(tzinfo=timezone.utc),str(x['nome'] or '').casefold()))
    return jsonify(out)

@app.route('/highlighted/<int:linha_id>', methods=['POST'])
def mark_highlighted(linha_id):
    now=datetime.now(timezone.utc).isoformat(); conn=get_db_connection(); cursor=conn.cursor()
    try:
        row=cursor.execute("SELECT nome FROM linhas WHERE id=?",(linha_id,)).fetchone()
        if not row: return jsonify({'error':'Linha não encontrada'}),404
        nome=row[0]; cursor.execute("UPDATE linhas SET last_highlight=? WHERE id=?",(now,linha_id)); conn.commit()
    finally: conn.close()
    safe_git_commit(f"Marcando highlight na Linha: {nome} id: {linha_id}")
    return jsonify({'mensagem':'Highlight atualizado.','last_highlight':now})

# ============================================================
# ROTAS DE SEQUÊNCIAS (existentes)
# ============================================================

@app.route('/sequencias', methods=['POST'])
def criar_sequencia():
    data=json_dict()
    if data is None: return jsonify({"erro":"JSON inválido"}),400
    nome=clean_str(data.get('nome'),200); descricao=str(data.get('descricao') or '')[:1000]
    if not nome:
        return jsonify({"erro": "Nome da sequência é obrigatório"}), 400
    with closing(connect_db(MAIN_DB)) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO sequencias (nome, descricao) VALUES (?, ?)",
            (nome, descricao)
        )
        sequencia_id = cursor.lastrowid
        conn.commit()
        safe_git_commit(f"Criando Sequência: {nome} id: {sequencia_id}")
    return jsonify({
        "id": sequencia_id,
        "nome": nome,
        "descricao": descricao,
        "mensagem": f"Sequência '{nome}' criada com sucesso"
    }), 201

@app.route('/sequencias/<int:sequencia_id>/itens', methods=['POST'])
def adicionar_item_sequencia(sequencia_id):
    data=json_dict()
    if data is None: return jsonify({"erro":"JSON inválido"}),400
    linha_id=data.get('linha_id')
    if not isinstance(linha_id,int) or linha_id<=0:
        return jsonify({"erro": "linha_id é obrigatório"}), 400
    with closing(connect_db(MAIN_DB)) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT nome FROM sequencias WHERE id = ?", (sequencia_id,))
        seq = cursor.fetchone()
        if not seq:
            return jsonify({"erro": "Sequência não encontrada"}), 404
        seq_nome = seq[0]
        cursor.execute("SELECT nome FROM linhas WHERE id = ?", (linha_id,))
        linha = cursor.fetchone()
        if not linha:
            return jsonify({"erro": "Item não encontrado"}), 404
        item_nome = linha[0]
        cursor.execute("""
            SELECT 1 FROM sequencia_itens 
            WHERE sequencia_id = ? AND linha_id = ?
        """, (sequencia_id, linha_id))
        if cursor.fetchone():
            return jsonify({"erro": "Item já está nesta sequência"}), 400
        cursor.execute("""
            SELECT COALESCE(MAX(ordem), 0) FROM sequencia_itens 
            WHERE sequencia_id = ?
        """, (sequencia_id,))
        max_ordem = cursor.fetchone()[0]
        nova_ordem = max_ordem + 1
        cursor.execute("""
            INSERT INTO sequencia_itens (sequencia_id, linha_id, ordem) 
            VALUES (?, ?, ?)
        """, (sequencia_id, linha_id, nova_ordem))
        conn.commit()
        safe_git_commit(f"Adicionando {item_nome} à sequência {seq_nome} na ordem {nova_ordem}")
    return jsonify({
        "mensagem": "Item adicionado à sequência com sucesso",
        "sequencia_id": sequencia_id,
        "linha_id": linha_id,
        "ordem": nova_ordem
    }), 201

@app.route('/sequencias', methods=['GET'])
def listar_sequencias():
    try:
        with closing(connect_db(MAIN_DB)) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("""
                SELECT s.id, s.nome, s.descricao, COUNT(si.linha_id) as total_itens
                FROM sequencias s
                LEFT JOIN sequencia_itens si ON s.id = si.sequencia_id
                GROUP BY s.id, s.nome, s.descricao
                ORDER BY s.nome
            """)
            sequencias = [dict(row) for row in cursor.fetchall()]
        return jsonify(sequencias)
    except sqlite3.Error as e:
        return jsonify({"erro": f"Erro ao listar sequências: {str(e)}"}), 500

@app.route('/sequencias/<int:sequencia_id>', methods=['GET'])
def obter_sequencia(sequencia_id):
    try:
        with closing(connect_db(MAIN_DB)) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, nome, descricao FROM sequencias 
                WHERE id = ?
            """, (sequencia_id,))
            sequencia = cursor.fetchone()
            if not sequencia:
                return jsonify({"erro": "Sequência não encontrada"}), 404
            cursor.execute("""
                SELECT l.id,l.lista_id,l.nome,l.alias,l.imagem_url,l.conteudo,l.status,l.episodio,l.tags,l.opiniao,l.sinopse,l.sinonimos,l.last_highlight,si.ordem
                FROM linhas l
                JOIN sequencia_itens si ON l.id = si.linha_id
                WHERE si.sequencia_id = ?
                ORDER BY si.ordem,l.id
            """, (sequencia_id,))
            itens=[]
            for row in cursor.fetchall():
                item=dict(row); item['tags']=item['tags'] or ''; item['sinonimos']=parse_sinonimos(item['sinonimos']); itens.append(item)
        return jsonify({
            "sequencia": dict(sequencia),
            "itens": itens,
            "total_itens": len(itens)
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"erro": str(e)}), 500

@app.route('/sequencias/<int:sequencia_id>/itens/<int:linha_id>', methods=['DELETE'])
def remover_item_sequencia(sequencia_id, linha_id):
    try:
        with closing(connect_db(MAIN_DB)) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT 1 FROM sequencia_itens 
                WHERE sequencia_id = ? AND linha_id = ?
            """, (sequencia_id, linha_id))
            if not cursor.fetchone():
                return jsonify({"erro": "Item não encontrado na sequência"}), 404
            row=cursor.execute("SELECT nome FROM linhas WHERE id=?",(linha_id,)).fetchone(); item_nome=row[0] if row else str(linha_id)
            row=cursor.execute("SELECT nome FROM sequencias WHERE id=?",(sequencia_id,)).fetchone(); seq_nome=row[0] if row else str(sequencia_id)
            cursor.execute("""
                DELETE FROM sequencia_itens 
                WHERE sequencia_id = ? AND linha_id = ?
            """, (sequencia_id, linha_id))
            conn.commit()
            safe_git_commit(f"Removendo {item_nome} da sequência {seq_nome}")
        return jsonify({
            "mensagem": "Item removido da sequência com sucesso",
            "sequencia_id": sequencia_id,
            "linha_id": linha_id
        })
    except sqlite3.Error as e:
        return jsonify({"erro": f"Erro ao remover item: {str(e)}"}), 500

@app.route('/sequencias/<int:sequencia_id>/ordem', methods=['PUT'])
def atualizar_ordem_sequencia(sequencia_id):
    data = request.get_json(silent=True)
    if not isinstance(data, list):
        return jsonify({"erro": "Dados devem ser uma lista de itens"}), 400
    try:
        with closing(connect_db(MAIN_DB)) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM sequencias WHERE id = ?", (sequencia_id,))
            if not cursor.fetchone():
                return jsonify({"erro": "Sequência não encontrada"}), 404
            current={row[0] for row in cursor.execute("SELECT linha_id FROM sequencia_itens WHERE sequencia_id=?",(sequencia_id,)).fetchall()}
            seen_ids=set(); seen_orders=set(); parsed=[]
            for item in data:
                if not isinstance(item,dict): return jsonify({"erro":"Cada item deve ser um objeto"}),400
                linha_id=item.get('linha_id'); ordem=item.get('nova_ordem')
                if not isinstance(linha_id,int) or linha_id<=0 or not isinstance(ordem,int) or ordem<=0:
                    return jsonify({"erro":"linha_id e nova_ordem devem ser inteiros positivos"}),400
                if linha_id in seen_ids or ordem in seen_orders:
                    return jsonify({"erro":"IDs e ordens devem ser únicos"}),400
                seen_ids.add(linha_id); seen_orders.add(ordem); parsed.append((ordem,linha_id))
            if seen_ids != current:
                return jsonify({"erro":"A ordem deve incluir todos os itens da sequência, sem extras"}),400
            # Duas fases evitam colisões temporárias se houver constraint futura.
            for ordem,linha_id in parsed:
                cursor.execute("UPDATE sequencia_itens SET ordem=? WHERE sequencia_id=? AND linha_id=?",(-ordem,sequencia_id,linha_id))
            for ordem,linha_id in parsed:
                cursor.execute("UPDATE sequencia_itens SET ordem=? WHERE sequencia_id=? AND linha_id=?",(ordem,sequencia_id,linha_id))
            conn.commit()
            cursor.execute("SELECT nome FROM sequencias WHERE id = ?", (sequencia_id,))
            seq_nome = cursor.fetchone()[0]
            safe_git_commit(f"Atualizando ordem na sequência {seq_nome}")
        return jsonify({
            "mensagem": "Ordem da sequência atualizada com sucesso",
            "total_itens_atualizados": len(data)
        })
    except sqlite3.Error as e:
        return jsonify({"erro": f"Erro ao atualizar ordem: {str(e)}"}), 500

@app.route('/sequencias/<int:sequencia_id>', methods=['DELETE'])
def deletar_sequencia(sequencia_id):
    try:
        with closing(connect_db(MAIN_DB)) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT nome FROM sequencias WHERE id = ?", (sequencia_id,))
            seq_nome = cursor.fetchone()
            if not seq_nome:
                return jsonify({"erro": "Sequência não encontrada"}), 404
            seq_nome = seq_nome[0]
            cursor.execute("DELETE FROM sequencia_itens WHERE sequencia_id=?",(sequencia_id,))
            cursor.execute("DELETE FROM sequencias WHERE id = ?", (sequencia_id,))
            conn.commit()
            safe_git_commit(f"Removendo sequência {seq_nome}")
        return jsonify({
            "mensagem": "Sequência deletada com sucesso",
            "sequencia_id": sequencia_id,
            "sequencia_nome": seq_nome
        })
    except sqlite3.Error as e:
        return jsonify({"erro": f"Erro ao deletar sequência: {str(e)}"}), 500

@app.route('/linhas/<int:linha_id>/sequencias', methods=['GET'])
def obter_sequencias_do_item(linha_id):
    try:
        with closing(connect_db(MAIN_DB)) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT nome FROM linhas WHERE id = ?", (linha_id,))
            item = cursor.fetchone()
            if not item:
                return jsonify({"erro": "Item não encontrado"}), 404
            cursor.execute("""
                SELECT s.id, s.nome, s.descricao, si.ordem
                FROM sequencias s
                JOIN sequencia_itens si ON s.id = si.sequencia_id
                WHERE si.linha_id = ?
                ORDER BY s.nome
            """, (linha_id,))
            sequencias = [dict(row) for row in cursor.fetchall()]
            item_nome = item['nome']
        return jsonify({
            "linha_id": linha_id,
            "item_nome": item_nome,
            "sequencias": sequencias,
            "total_sequencias": len(sequencias)
        })
    except sqlite3.Error as e:
        return jsonify({"erro": f"Erro ao buscar sequências: {str(e)}"}), 500

# ============================================================
# ADMIN — Gerenciamento de Itens em Massa
# ============================================================

@app.route("/admin")
def admin_page():
    return render_template("admin.html")


@app.route("/admin/data", methods=["GET"])
def admin_data():
    """Retorna todos os itens com TODAS as informações + listas + sequências."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Detecta quais colunas existem de fato
    cursor.execute("PRAGMA table_info(linhas)")
    existing_cols = {row[1] for row in cursor.fetchall()}

    def col(name, fallback="NULL"):
        return name if name in existing_cols else f"{fallback} AS {name}"

    query = f"""
        SELECT l.id, l.lista_id, l.nome, {col('alias')},
               {col('tags')},
               {col('conteudo')},
               {col('status')},
               {col('episodio')},
               {col('opiniao')},
               {col('imagem_url')},
               {col('last_highlight')},
               {col('sinopse')},
               {col('sinonimos')},
               {col('created_at', "''")},
               li.nome AS lista_nome
          FROM linhas l
          LEFT JOIN listas li ON li.id = l.lista_id
         ORDER BY li.nome, l.nome
    """
    cursor.execute(query)

    items = []
    for row in cursor.fetchall():
        sin = parse_sinonimos(row["sinonimos"])
        items.append({
            "id": row["id"],
            "lista_id": row["lista_id"],
            "lista_nome": row["lista_nome"] or "—",
            "nome": row["nome"] or "", "alias": row["alias"],
            "tags": row["tags"] or "",
            "conteudo": row["conteudo"],
            "status": row["status"],
            "episodio": row["episodio"],
            "opiniao": row["opiniao"],
            "imagem_url": row["imagem_url"] or "",
            "last_highlight": row["last_highlight"],
            "sinopse": row["sinopse"] or "",
            "sinonimos": sin,
            "created_at": row["created_at"] or "",
            "sequencias": [],
        })

    # sequências por item
    cursor.execute("""
        SELECT si.linha_id, s.id AS seq_id, s.nome AS seq_nome, si.ordem
          FROM sequencia_itens si
          JOIN sequencias s ON s.id = si.sequencia_id
    """)
    seq_map = {}
    for row in cursor.fetchall():
        seq_map.setdefault(row["linha_id"], []).append({
            "id": row["seq_id"], "nome": row["seq_nome"], "ordem": row["ordem"],
        })
    for it in items:
        it["sequencias"] = seq_map.get(it["id"], [])

    cursor.execute("SELECT id, nome FROM listas ORDER BY nome")
    listas = [{"id": r[0], "nome": r[1]} for r in cursor.fetchall()]

    cursor.execute("SELECT id, nome FROM sequencias ORDER BY nome")
    sequencias = [{"id": r[0], "nome": r[1]} for r in cursor.fetchall()]

    conn.close()
    return jsonify({"items": items, "listas": listas, "sequencias": sequencias})

@app.route("/admin/bulk-update", methods=["POST"])
def admin_bulk_update():
    data=json_dict()
    if data is None: return jsonify({"error":"JSON inválido"}),400
    item_ids=valid_ids(data.get('item_ids')); operations=data.get('operations')
    if not item_ids or not isinstance(operations,list) or not operations:
        return jsonify({"error":"item_ids e operations são obrigatórios"}),400
    if len(item_ids)>1000 or len(operations)>20:
        return jsonify({"error":"Lote muito grande"}),400
    allowed={'add_tags','remove_tags','set_tags','set_status','set_opiniao','set_conteudo','set_episodio','increment_episodio','move_to_lista','add_to_sequence','remove_from_sequence','refresh_media','delete'}
    # Valida tudo antes de tocar no banco.
    for op in operations:
        if not isinstance(op,dict) or op.get('type') not in allowed:
            return jsonify({"error":f"Operação inválida: {op.get('type') if isinstance(op,dict) else op}"}),400
        t,v=op['type'],op.get('value')
        if t in ('add_tags','remove_tags','set_tags') and normalize_tags(v) is None:
            return jsonify({"error":"Tags devem ser uma lista"}),400
        if t in ('set_status','set_opiniao','set_conteudo') and not clean_str(v,50):
            return jsonify({"error":f"Valor inválido para {t}"}),400
        if t=='set_episodio':
            _,ok=parse_episode(v)
            if not ok or v in (None,''): return jsonify({"error":"Episódio inválido"}),400
        if t=='increment_episodio' and (not isinstance(v,(int,float)) or isinstance(v,bool) or v==0 or abs(v)>10000):
            return jsonify({"error":"Incremento inválido"}),400
        if t in ('move_to_lista','add_to_sequence','remove_from_sequence') and (not isinstance(v,int) or v<=0):
            return jsonify({"error":f"Destino inválido para {t}"}),400
    if any(op['type']=='delete' for op in operations) and len(operations)>1:
        return jsonify({"error":"Excluir deve ser a única operação do lote"}),400
    if any(op['type']=='refresh_media' for op in operations) and len(item_ids)>100:
        return jsonify({"error":"Refresh limitado a 100 itens por lote"}),400

    conn=get_db_connection(); cursor=conn.cursor(); result={"updated":0,"errors":[],"operations_applied":0}
    try:
        # Destinos precisam existir.
        for op in operations:
            if op['type']=='move_to_lista' and not cursor.execute("SELECT 1 FROM listas WHERE id=?",(op['value'],)).fetchone():
                return jsonify({"error":"Lista de destino não encontrada"}),404
            if op['type'] in ('add_to_sequence','remove_from_sequence') and not cursor.execute("SELECT 1 FROM sequencias WHERE id=?",(op['value'],)).fetchone():
                return jsonify({"error":"Sequência não encontrada"}),404
        for item_id in item_ids:
            row=cursor.execute("""SELECT id,nome,tags,status,opiniao,conteudo,episodio,lista_id,imagem_url,sinopse,sinonimos
                FROM linhas WHERE id=?""",(item_id,)).fetchone()
            if not row:
                result['errors'].append(f"Item {item_id} não encontrado"); continue
            nome=row['nome']; tags=[t.strip() for t in (row['tags'] or '').split(',') if t.strip()]
            changes={}; changed=False
            try:
                for op in operations:
                    t,v=op['type'],op.get('value')
                    if t=='add_tags':
                        before=list(tags)
                        for tag in [x.strip() for x in normalize_tags(v).split(',') if x.strip()]:
                            if tag.casefold() not in {x.casefold() for x in tags}: tags.append(tag)
                        if tags!=before: changes['tags']=', '.join(tags); changed=True
                    elif t=='remove_tags':
                        remove={x.strip().casefold() for x in normalize_tags(v).split(',') if x.strip()}
                        before=list(tags); tags=[x for x in tags if x.casefold() not in remove]
                        if tags!=before: changes['tags']=', '.join(tags); changed=True
                    elif t=='set_tags':
                        new_tags=normalize_tags(v)
                        if new_tags != ', '.join(tags): changes['tags']=new_tags; tags=[x.strip() for x in new_tags.split(',') if x.strip()]; changed=True
                    elif t in ('set_status','set_opiniao','set_conteudo'):
                        field=t.removeprefix('set_'); value=clean_str(v,50)
                        if row[field]!=value: changes[field]=value; changed=True
                    elif t=='set_episodio':
                        value,_=parse_episode(v)
                        if row['episodio']!=value: changes['episodio']=value; changed=True
                    elif t=='increment_episodio':
                        current,_=parse_episode(row['episodio']); value=(current or 0)+v
                        if value<0: raise ValueError('Episódio ficaria negativo')
                        changes['episodio']=int(value) if float(value).is_integer() else value; changed=True
                    elif t=='move_to_lista':
                        if row['lista_id']!=v: changes['lista_id']=v; changed=True
                    elif t=='add_to_sequence':
                        exists=cursor.execute("SELECT 1 FROM sequencia_itens WHERE sequencia_id=? AND linha_id=?",(v,item_id)).fetchone()
                        if not exists:
                            nxt=cursor.execute("SELECT COALESCE(MAX(ordem),0)+1 FROM sequencia_itens WHERE sequencia_id=?",(v,)).fetchone()[0]
                            cursor.execute("INSERT INTO sequencia_itens (sequencia_id,linha_id,ordem) VALUES (?,?,?)",(v,item_id,nxt)); changed=True
                    elif t=='remove_from_sequence':
                        cursor.execute("DELETE FROM sequencia_itens WHERE sequencia_id=? AND linha_id=?",(v,item_id))
                        if cursor.rowcount: changed=True
                    elif t=='refresh_media':
                        media_type='ANIME' if str(changes.get('conteudo',row['conteudo']) or '').lower() in ('anime','filme') else 'MANGA'
                        det=fetch_media_details(nome,media_type)
                        # Só busca/troca capa se a atual estiver ausente/placeholder.
                        if not row['imagem_url'] or 'placeholder' in row['imagem_url']:
                            img=fetch_anime_image_url(nome) if media_type=='ANIME' else fetch_manga_image_url(nome)
                            if img and 'placeholder' not in img: changes['imagem_url']=img; changed=True
                        if det:
                            if not (row['sinopse'] or '').strip() and det.get('sinopse'):
                                changes['sinopse']=det['sinopse']; changed=True
                            if len(parse_sinonimos(row['sinonimos']))<3 and det.get('sinonimos'):
                                changes['sinonimos']=json.dumps(det['sinonimos'],ensure_ascii=False); changed=True
                    elif t=='delete':
                        cursor.execute("DELETE FROM sequencia_itens WHERE linha_id=?",(item_id,))
                        cursor.execute("DELETE FROM linhas WHERE id=?",(item_id,)); changed=True
                if changes and not any(op['type']=='delete' for op in operations):
                    assignments=', '.join(f"{field}=?" for field in changes)
                    cursor.execute(f"UPDATE linhas SET {assignments} WHERE id=?",(*changes.values(),item_id))
                conn.commit()
                if changed:
                    result['updated']+=1; result['operations_applied']+=len(operations)
            except Exception as e:
                conn.rollback(); result['errors'].append(f"Item {item_id} ({nome}): {e}")
    finally:
        conn.close()
    if result['updated']:
        safe_git_commit(f"Admin bulk: {len(operations)} op(s) em {result['updated']} item(ns)")
    return jsonify(result)

if __name__ == "__main__":
    import logging
    log = logging.getLogger('werkzeug')
    log.setLevel(logging.WARNING)
    app.run(host=os.environ.get('HOST','127.0.0.1'), port=int(os.environ.get('PORT','5000')), debug=os.environ.get('FLASK_DEBUG')=='1')