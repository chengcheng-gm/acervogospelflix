import base64
import datetime
import json
import os
import re
import shutil
import threading
import time
from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
)
app.secret_key = (os.environ.get("SECRET_KEY") or "chave_secreta_gospelflix").strip()

IS_VERCEL = bool(os.environ.get("VERCEL"))

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()
GITHUB_BRANCH = (os.environ.get("GITHUB_BRANCH") or "main").strip()

DEFAULT_CONFIG = {
    "hide_downloads": False,
    "verses": [],
    "admins": [{"username": "acervcrst2027", "password": "@#9SxcTm0z37Df*"}],
    "bg_color": "#0b0f19",
    "theme_color": "#e50914",
    "fireflies": False,
    "audio_url": "",
}

_MEM_CACHE = {
    "database": None,
    "config": None,
    "db_ts": 0.0,
    "cfg_ts": 0.0,
}
CACHE_TTL_SECONDS = 5.0


def _github_enabled():
    return bool(GITHUB_TOKEN and GITHUB_REPO and "/" in GITHUB_REPO)


def _github_headers():
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _github_get_file(repo_path):
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{repo_path}"
    params = {"ref": GITHUB_BRANCH}
    resp = requests.get(url, headers=_github_headers(), params=params, timeout=15)
    if resp.status_code == 200:
        payload = resp.json()
        raw_b64 = payload.get("content", "").replace("\n", "")
        decoded_text = base64.b64decode(raw_b64).decode("utf-8")
        return json.loads(decoded_text), payload.get("sha")
    if resp.status_code == 404:
        return None, None
    resp.raise_for_status()
    return None, None


def _github_put_file(repo_path, data_obj, commit_message, sha=None):
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{repo_path}"
    json_bytes = json.dumps(data_obj, indent=4, ensure_ascii=False).encode("utf-8")
    body = {
        "message": commit_message,
        "content": base64.b64encode(json_bytes).decode("utf-8"),
        "branch": GITHUB_BRANCH,
    }
    if sha:
        body["sha"] = sha

    resp = requests.put(url, headers=_github_headers(), json=body, timeout=15)
    if resp.status_code == 409:
        _, latest_sha = _github_get_file(repo_path)
        if latest_sha:
            body["sha"] = latest_sha
            resp = requests.put(url, headers=_github_headers(), json=body, timeout=15)
    resp.raise_for_status()


def _normalize_config(data):
    if not isinstance(data, dict):
        data = {}
    if "hide_downloads" not in data:
        data["hide_downloads"] = DEFAULT_CONFIG["hide_downloads"]
    if "verses" not in data or not isinstance(data["verses"], list):
        data["verses"] = []
    if "admins" not in data or not data["admins"]:
        data["admins"] = list(DEFAULT_CONFIG["admins"])
    if "bg_color" not in data:
        data["bg_color"] = DEFAULT_CONFIG["bg_color"]
    if "theme_color" not in data:
        data["theme_color"] = DEFAULT_CONFIG["theme_color"]
    if "fireflies" not in data:
        data["fireflies"] = DEFAULT_CONFIG["fireflies"]
    if "audio_url" not in data:
        data["audio_url"] = DEFAULT_CONFIG["audio_url"]
    return data


def _read_local_json(filename, fallback):
    full_path = os.path.join(BASE_DIR, filename)
    if not os.path.exists(full_path):
        return fallback
    with open(full_path, "r", encoding="utf-8") as file:
        return json.load(file)


def _write_local_json(filename, data):
    full_path = os.path.join(BASE_DIR, filename)
    with open(full_path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)


# ==========================================
# FUNÇÕES DE BANCO DE DADOS E CONFIGURAÇÃO
# ==========================================

def load_database():
    now = time.monotonic()
    if _MEM_CACHE["database"] is not None and (now - _MEM_CACHE["db_ts"]) < CACHE_TTL_SECONDS:
        return _MEM_CACHE["database"]

    if _github_enabled():
        try:
            data, _ = _github_get_file("database.json")
            if isinstance(data, list):
                _MEM_CACHE["database"] = data
                _MEM_CACHE["db_ts"] = now
                return data
        except Exception as exc:
            print(f"[GitHub API] Erro ao ler database.json: {exc}")
            if _MEM_CACHE["database"] is not None:
                return _MEM_CACHE["database"]

    data = _read_local_json("database.json", [])
    _MEM_CACHE["database"] = data if isinstance(data, list) else []
    _MEM_CACHE["db_ts"] = now
    return _MEM_CACHE["database"]


def save_database(data):
    _MEM_CACHE["database"] = data
    _MEM_CACHE["db_ts"] = time.monotonic()
    if not IS_VERCEL:
        _write_local_json("database.json", data)

    if _github_enabled():
        try:
            _, sha = _github_get_file("database.json")
            _github_put_file("database.json", data, "Atualiza database.json via painel GospelFlix", sha=sha)
        except Exception as exc:
            print(f"[GitHub API] Erro ao salvar database.json: {exc}")
            flash("Aviso: alteração salva em memória, mas falhou ao sincronizar com o GitHub.", "warning")


def load_config():
    now = time.monotonic()
    if _MEM_CACHE["config"] is not None and (now - _MEM_CACHE["cfg_ts"]) < CACHE_TTL_SECONDS:
        return _MEM_CACHE["config"]

    if _github_enabled():
        try:
            data, _ = _github_get_file("config.json")
            if isinstance(data, dict):
                normalized = _normalize_config(data)
                _MEM_CACHE["config"] = normalized
                _MEM_CACHE["cfg_ts"] = now
                return normalized
        except Exception as exc:
            print(f"[GitHub API] Erro ao ler config.json: {exc}")
            if _MEM_CACHE["config"] is not None:
                return _MEM_CACHE["config"]

    raw_local = _read_local_json("config.json", dict(DEFAULT_CONFIG))
    normalized = _normalize_config(raw_local)
    _MEM_CACHE["config"] = normalized
    _MEM_CACHE["cfg_ts"] = now
    return normalized


def save_config(data):
    normalized = _normalize_config(data)
    _MEM_CACHE["config"] = normalized
    _MEM_CACHE["cfg_ts"] = time.monotonic()
    if not IS_VERCEL:
        _write_local_json("config.json", normalized)

    if _github_enabled():
        try:
            _, sha = _github_get_file("config.json")
            _github_put_file("config.json", normalized, "Atualiza config.json via painel GospelFlix", sha=sha)
        except Exception as exc:
            print(f"[GitHub API] Erro ao salvar config.json: {exc}")
            flash("Aviso: configuração salva em memória, mas falhou ao sincronizar com o GitHub.", "warning")


def formatar_link_iframe(url):
    url = (url or "").strip()
    if not url:
        return url
    if url.startswith("/") or url.endswith(".mp4") or "drive.google.com/uc" in url:
        return url
    youtube_regex = r"(?:youtube\.com\/(?:[^\/]+\/.+\/|(?:v|e(?:mbed)?)\/|.*[?&]v=)|youtu\.be\/)([^\"&?\/\s]{11})"
    youtube_match = re.search(youtube_regex, url)
    if youtube_match:
        return f"https://www.youtube.com/embed/{youtube_match.group(1)}"
    if "drive.google.com" in url and "/view" in url:
        return url.replace("/view", "/preview").split("?")[0]
    return url


# ==========================================
# SISTEMA DE BACKUP LOCAL (APENAS AMBIENTE NÃO-SERVERLESS)
# ==========================================

def realizar_backup_diario():
    if IS_VERCEL:
        return
    backup_dir = os.path.join(BASE_DIR, "backups")
    if not os.path.exists(backup_dir):
        os.makedirs(backup_dir)
    data_hoje = datetime.datetime.now().strftime("%Y-%m-%d")
    db_path = os.path.join(BASE_DIR, "database.json")
    config_path = os.path.join(BASE_DIR, "config.json")
    db_backup = os.path.join(backup_dir, f"database_{data_hoje}.json")
    config_backup = os.path.join(backup_dir, f"config_{data_hoje}.json")
    if os.path.exists(db_path) and not os.path.exists(db_backup):
        shutil.copy2(db_path, db_backup)
    if os.path.exists(config_path) and not os.path.exists(config_backup):
        shutil.copy2(config_path, config_backup)


def loop_de_backup():
    while True:
        realizar_backup_diario()
        time.sleep(3600)


# ==========================================
# ROTAS DO SITE PÚBLICO
# ==========================================

@app.route("/")
def index():
    movies_db = load_database()
    config = load_config()
    categories = {}
    for movie in movies_db:
        if movie.get("visible", True):
            cat = movie.get("category", "Sem Categoria")
            if cat not in categories:
                categories[cat] = []
            categories[cat].append(movie)
    return render_template("index.html", categories=categories, config=config)


@app.route("/movie/<int:movie_id>")
def movie(movie_id):
    movies_db = load_database()
    config = load_config()
    movie = next((m for m in movies_db if m.get("id") == movie_id), None)

    verse_of_the_day = None
    if config.get("verses"):
        dias_desde_ano_zero = datetime.date.today().toordinal()
        indice = dias_desde_ano_zero % len(config["verses"])
        verse_of_the_day = config["verses"][indice]

    if movie and movie.get("visible", True):
        return render_template(
            "movie.html",
            movie=movie,
            hide_downloads=config.get("hide_downloads", False),
            verse=verse_of_the_day,
            config=config,
        )
    return "Filme não encontrado ou está oculto no momento.", 404


# ==========================================
# SISTEMA DE LOGIN E PAINEL ADMINISTRATIVO
# ==========================================

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        config = load_config()
        if any(u["username"] == username and u["password"] == password for u in config["admins"]):
            session["logged_in"] = True
            session["current_user"] = username
            return redirect(url_for("admin"))
        else:
            if not IS_VERCEL:
                time.sleep(3)
            flash("Acesso negado.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/admin")
def admin():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    movies_db = load_database()
    categories = {}
    for movie in movies_db:
        cat = movie.get("category", "Sem Categoria")
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(movie)
    return render_template("admin.html", categories=categories)


@app.route("/admin/reorder", methods=["POST"])
def admin_reorder():
    if not session.get("logged_in"):
        return jsonify({"success": False}), 403
    new_order = (request.json or {}).get("order", [])
    if not new_order:
        return jsonify({"success": False})
    movies_db = load_database()
    order_map = {int(movie_id): index for index, movie_id in enumerate(new_order)}
    movies_db.sort(key=lambda m: order_map.get(m["id"], 999999))
    save_database(movies_db)
    return jsonify({"success": True})


@app.route("/admin/bulk_action", methods=["POST"])
def admin_bulk_action():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    action = request.form.get("action")
    selected_ids = [int(i) for i in request.form.getlist("movie_ids")]
    movies_db = load_database()
    for movie in movies_db:
        if action == "hide_all":
            movie["visible"] = False
        elif action == "show_all":
            movie["visible"] = True
        elif movie["id"] in selected_ids:
            if action == "hide_selected":
                movie["visible"] = False
            elif action == "show_selected":
                movie["visible"] = True
    save_database(movies_db)
    flash("Visibilidade atualizada!", "success")
    return redirect(url_for("admin"))


@app.route("/admin/add", methods=["GET", "POST"])
def admin_add():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    movies_db = load_database()
    categories = list(set(m.get("category", "Sem Categoria") for m in movies_db))
    if request.method == "POST":
        new_id = max((m.get("id", 0) for m in movies_db), default=0) + 1
        visible = True if request.form.get("visible") else False
        streaming_url = formatar_link_iframe(request.form.get("streaming_url", ""))
        novos_downloads = {
            p: request.form.get(p).strip()
            for p in ["Google Drive", "Mega.nz", "Torrent (Magnet)", "MediaFire", "Telegram"]
            if request.form.get(p, "").strip()
        }

        movies_db.append({
            "id": new_id,
            "title": request.form.get("title", "Sem Título"),
            "category": request.form.get("category", "Sem Categoria").strip(),
            "synopsis": request.form.get("synopsis", "").strip(),
            "cover": request.form.get("cover", ""),
            "streaming_url": streaming_url,
            "downloads": novos_downloads,
            "visible": visible,
        })
        save_database(movies_db)
        flash("Filme adicionado!", "success")
        return redirect(url_for("admin"))
    return render_template("admin_add.html", categories=categories)


@app.route("/admin/edit/<int:movie_id>", methods=["GET", "POST"])
def admin_edit(movie_id):
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    movies_db = load_database()
    movie_index = next((i for i, d in enumerate(movies_db) if d.get("id") == movie_id), None)
    if movie_index is None:
        return "Filme não encontrado.", 404
    movie = movies_db[movie_index]

    if request.method == "POST":
        movie["title"] = request.form.get("title", movie.get("title", ""))
        movie["category"] = request.form.get("category", movie.get("category", ""))
        movie["synopsis"] = request.form.get("synopsis", "").strip()
        movie["cover"] = request.form.get("cover", movie.get("cover", ""))
        movie["visible"] = True if request.form.get("visible") else False
        movie["streaming_url"] = formatar_link_iframe(request.form.get("streaming_url", ""))
        novos_downloads = {
            p: request.form.get(p).strip()
            for p in ["Google Drive", "Mega.nz", "Torrent (Magnet)", "MediaFire", "Telegram"]
            if request.form.get(p, "").strip()
        }
        movie["downloads"] = novos_downloads

        movies_db[movie_index] = movie
        save_database(movies_db)
        flash("Alterações salvas!", "success")
        return redirect(url_for("admin"))
    return render_template("admin_edit.html", movie=movie)


@app.route("/admin/settings", methods=["GET", "POST"])
def admin_settings():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    config = load_config()
    if request.method == "POST":
        config["hide_downloads"] = True if request.form.get("hide_downloads") else False
        config["bg_color"] = request.form.get("bg_color", "#0b0f19")
        config["theme_color"] = request.form.get("theme_color", "#e50914")
        config["fireflies"] = True if request.form.get("fireflies") else False
        config["audio_url"] = request.form.get("audio_url", "").strip()

        texts = request.form.getlist("verse_text[]")
        refs = request.form.getlist("verse_ref[]")
        new_verses = [
            {"text": t.strip(), "ref": r.strip()}
            for t, r in zip(texts, refs)
            if t.strip() and r.strip()
        ]
        config["verses"] = new_verses
        save_config(config)
        flash("Configurações Globais atualizadas!", "success")
        return redirect(url_for("admin_settings"))
    return render_template("admin_settings.html", config=config)


@app.route("/admin/backup", methods=["POST"])
def admin_backup_manual():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    if IS_VERCEL:
        flash("Na Vercel, os dados são persistidos diretamente no repositório do GitHub.", "info")
        return redirect(url_for("admin_settings"))

    backup_dir = os.path.join(BASE_DIR, "backups")
    if not os.path.exists(backup_dir):
        os.makedirs(backup_dir)
    agora = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    db_path = os.path.join(BASE_DIR, "database.json")
    config_path = os.path.join(BASE_DIR, "config.json")
    if os.path.exists(db_path):
        shutil.copy2(db_path, os.path.join(backup_dir, f"database_manual_{agora}.json"))
    if os.path.exists(config_path):
        shutil.copy2(config_path, os.path.join(backup_dir, f"config_manual_{agora}.json"))
    flash("Backup manual realizado com sucesso!", "success")
    return redirect(url_for("admin_settings"))


@app.route("/admin/users", methods=["GET", "POST"])
def admin_users():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    config = load_config()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            new_user = request.form.get("new_username", "").strip()
            new_pass = request.form.get("new_password", "").strip()
            if new_user and new_pass:
                if any(u["username"] == new_user for u in config["admins"]):
                    flash("Este nome de usuário já existe!", "warning")
                else:
                    config["admins"].append({"username": new_user, "password": new_pass})
                    save_config(config)
                    flash(f"Administrador {new_user} adicionado com sucesso!", "success")
        elif action == "delete":
            del_user = request.form.get("delete_username")
            if del_user == session.get("current_user"):
                flash("Você não pode excluir sua própria conta!", "danger")
            elif len(config["admins"]) <= 1:
                flash("Você não pode excluir o último administrador!", "danger")
            else:
                config["admins"] = [u for u in config["admins"] if u["username"] != del_user]
                save_config(config)
                flash(f"Usuário {del_user} removido!", "success")
        return redirect(url_for("admin_users"))
    return render_template(
        "admin_users.html", admins=config["admins"], current_user=session.get("current_user")
    )


if __name__ == "__main__":
    t = threading.Thread(target=loop_de_backup, daemon=True)
    t.start()
    app.run(debug=True, host="0.0.0.0", port=9010)