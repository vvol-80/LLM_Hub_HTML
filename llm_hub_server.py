import sys
import os
import uuid
import sqlite3
import threading
import webbrowser
import subprocess

from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS


if getattr(sys, 'frozen', False):
    # Запущено как собранный exe
    BASE_DIR = sys._MEIPASS
    APP_DIR = os.path.dirname(sys.executable)
else:
    # Запущено как обычный Python-скрипт (для разработки)
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    APP_DIR = BASE_DIR

DB_PATH = os.path.join(APP_DIR, "llm_hub.db")

active_chat_id = None

DEFAULT_MODELS = [
    ("Qwen",     "https://chat.qwen.ai",         "Q",  "#7C4DFF"),
    ("ChatGPT",  "https://chatgpt.com",          "G",  "#10A37F"),
    ("Claude",   "https://claude.ai",            "C",  "#CC785C"),
    ("Gemini",   "https://gemini.google.com",    "✦",  "#4285F4"),
    ("DeepSeek", "https://chat.deepseek.com",    "D",  "#4D6BFE"),
    ("Grok",     "https://grok.com",             "X",  "#3F3F46"),
]


class Database:
    def __init__(self):
        self.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self.create_tables()

    def _exec(self, q, p=()):
        with self._lock:
            cur = self.conn.execute(q, p)
            self.conn.commit()
            return cur

    def _all(self, q, p=()):
        with self._lock:
            return self.conn.execute(q, p).fetchall()

    def _one(self, q, p=()):
        with self._lock:
            return self.conn.execute(q, p).fetchone()

    def create_tables(self):
        self._exec("""CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY, name TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        self._exec("""CREATE TABLE IF NOT EXISTS chats (
            id TEXT PRIMARY KEY, project_id TEXT, name TEXT NOT NULL,
            model TEXT NOT NULL, url TEXT, sort_order INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (project_id) REFERENCES projects(id))""")
        self._exec("""CREATE TABLE IF NOT EXISTS models (
            id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, url TEXT NOT NULL,
            mark TEXT NOT NULL, color TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        
        # Добавляем sort_order для проектов, если колонки ещё нет
        cols = [row[1] for row in self._all("PRAGMA table_info(projects)")]
        if "sort_order" not in cols:
            self._exec("ALTER TABLE projects ADD COLUMN sort_order INTEGER DEFAULT 0")
            # Проставляем порядок по дате создания
            rows = self._all("SELECT id FROM projects ORDER BY created_at ASC")
            for i, row in enumerate(rows):
                self._exec("UPDATE projects SET sort_order=? WHERE id=?", (i, row[0]))
        
        if not self._one("SELECT COUNT(*) FROM models")[0]:
            for name, url, mark, color in DEFAULT_MODELS:
                self._exec(
                    "INSERT INTO models (id,name,url,mark,color) VALUES (?,?,?,?,?)",
                    (str(uuid.uuid4()), name, url, mark, color))

    def get_projects(self):
        return [dict(r) for r in self._all(
            "SELECT id,name FROM projects ORDER BY sort_order ASC, created_at DESC")]

    def reorder_projects(self, ordered_ids):
        """Принимает список ID проектов в новом порядке и обновляет sort_order"""
        for i, pid in enumerate(ordered_ids):
            self._exec("UPDATE projects SET sort_order=? WHERE id=?", (i, pid))    

    # projects
    def add_project(self, name):
        pid = str(uuid.uuid4())
        self._exec("INSERT INTO projects (id,name) VALUES (?,?)", (pid, name))
        return pid


    def rename_project(self, pid, name):
        self._exec("UPDATE projects SET name=? WHERE id=?", (name, pid))

    def delete_project(self, pid):
        self._exec("DELETE FROM chats WHERE project_id=?", (pid,))
        self._exec("DELETE FROM projects WHERE id=?", (pid,))

    # chats
    def add_chat(self, project_id, name, model, url):
        cid = str(uuid.uuid4())
        self._exec(
            "INSERT INTO chats (id,project_id,name,model,url,sort_order) "
            "VALUES (?,?,?,?,?,0)",
            (cid, project_id, name, model, url))
        return cid

    def get_chats(self, project_id=None, search_text=""):
        base = ("SELECT c.id,c.name,c.model,c.url,c.project_id,"
                "p.name AS project_name FROM chats c "
                "LEFT JOIN projects p ON c.project_id=p.id ")
        if search_text:
            rows = self._all(
                base + "WHERE c.name LIKE ? "
                "ORDER BY c.sort_order ASC, c.created_at DESC",
                (f"%{search_text}%",))
        elif project_id:
            rows = self._all(
                base + "WHERE c.project_id=? "
                "ORDER BY c.sort_order ASC, c.created_at DESC",
                (project_id,))
        else:
            rows = self._all(
                base + "ORDER BY c.sort_order ASC, c.created_at DESC")
        return [dict(r) for r in rows]

    def get_orphan_chats(self):
        rows = self._all(
            "SELECT id,name,model,url,NULL AS project_id,NULL AS project_name "
            "FROM chats WHERE project_id IS NULL "
            "ORDER BY sort_order ASC, created_at DESC")
        return [dict(r) for r in rows]

    def update_chat(self, cid, name=None, url=None):
        if name is not None:
            self._exec("UPDATE chats SET name=? WHERE id=?", (name, cid))
        if url is not None:
            self._exec("UPDATE chats SET url=? WHERE id=?", (url, cid))

    def delete_chat(self, cid):
        self._exec("DELETE FROM chats WHERE id=?", (cid,))

    def move_chat(self, cid, new_project_id, insert_before_id):
        if new_project_id is None:
            rows = self._all(
                "SELECT id FROM chats WHERE project_id IS NULL AND id!=? "
                "ORDER BY sort_order ASC, created_at DESC", (cid,))
        else:
            rows = self._all(
                "SELECT id FROM chats WHERE project_id=? AND id!=? "
                "ORDER BY sort_order ASC, created_at DESC",
                (new_project_id, cid))
        ids = [r[0] for r in rows]
        if insert_before_id and insert_before_id in ids:
            idx = ids.index(insert_before_id)
        else:
            idx = len(ids)
        self._exec("UPDATE chats SET project_id=? WHERE id=?", (new_project_id, cid))
        ids.insert(idx, cid)
        for i, x in enumerate(ids):
            self._exec("UPDATE chats SET sort_order=? WHERE id=?", (i, x))

    # models
    def get_models(self):
        return [dict(r) for r in self._all(
            "SELECT name,url,mark,color FROM models ORDER BY name COLLATE NOCASE")]

    def add_model(self, name, url, mark, color):
        self._exec(
            "INSERT INTO models (id,name,url,mark,color) VALUES (?,?,?,?,?)",
            (str(uuid.uuid4()), name, url, mark, color))

    def update_model(self, old, new, url, mark, color):
        self._exec(
            "UPDATE models SET name=?,url=?,mark=?,color=? WHERE name=?",
            (new, url, mark, color, old))
        if old != new:
            self._exec("UPDATE chats SET model=? WHERE model=?", (new, old))

    def delete_model(self, name, delete_chats=False):
        if delete_chats:
            self._exec("DELETE FROM chats WHERE model=?", (name,))
        self._exec("DELETE FROM models WHERE name=?", (name,))

    def count_chats_with_model(self, name):
        row = self._one("SELECT COUNT(*) FROM chats WHERE model=?", (name,))
        return row[0] if row else 0


db = Database()
active_chat_id = None
app = Flask(__name__, static_folder=None)
CORS(app, resources={
    r"/api/*": {
        "origins": ["moz-extension://*", "http://127.0.0.1:5000", "http://localhost:5000"],
        "methods": ["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type"],
    }
})

@app.after_request
def add_no_cache_headers(response):
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.route("/api/projects/reorder", methods=["POST"])
def api_projects_reorder():
    data = request.get_json() or {}
    ordered_ids = data.get("ordered_ids") or []
    if not isinstance(ordered_ids, list):
        return jsonify({"error": "ordered_ids must be a list"}), 400
    
    print(f"\n[REORDER] Получен запрос на сортировку {len(ordered_ids)} проектов:")
    for i, pid in enumerate(ordered_ids):
        print(f"  {i}: {pid}")
    
    db.reorder_projects(ordered_ids)
    
    # Проверяем, что реально записано в БД
    rows = db._all("SELECT id, name, sort_order FROM projects ORDER BY sort_order ASC")
    print("[REORDER] Текущий порядок в БД:")
    for r in rows:
        print(f"  sort_order={r['sort_order']}: {r['name']} ({r['id']})")
    print()
    
    return jsonify({"ok": True})

@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/icon.ico")
def favicon():
    path = os.path.join(BASE_DIR, "icon.ico")
    if os.path.exists(path):
        return send_from_directory(BASE_DIR, "icon.ico")
    return ("", 404)


# projects
@app.route("/api/projects", methods=["GET"])
def api_projects():
    return jsonify(db.get_projects())


@app.route("/api/projects", methods=["POST"])
def api_project_create():
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    pid = db.add_project(name)
    return jsonify({"id": pid, "name": name})


@app.route("/api/projects/<pid>", methods=["PATCH"])
def api_project_update(pid):
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    db.rename_project(pid, name)
    return jsonify({"ok": True})


@app.route("/api/projects/<pid>", methods=["DELETE"])
def api_project_delete(pid):
    db.delete_project(pid)
    return jsonify({"ok": True})


# chats
@app.route("/api/chats", methods=["GET"])
def api_chats():
    project_id = request.args.get("project_id")
    search = request.args.get("search", "")
    if search:
        return jsonify(db.get_chats(search_text=search))
    if project_id == "none":
        return jsonify(db.get_orphan_chats())
    if project_id:
        return jsonify(db.get_chats(project_id=project_id))
    return jsonify(db.get_chats())


@app.route("/api/chats", methods=["POST"])
def api_chat_create():
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    model = (data.get("model") or "").strip()
    url = (data.get("url") or "").strip()
    project_id = data.get("project_id")
    if not name or not model:
        return jsonify({"error": "name and model required"}), 400
    if not url:
        m = next((m for m in db.get_models() if m["name"] == model), None)
        url = m["url"] if m else ""
    cid = db.add_chat(project_id, name, model, url)
    return jsonify({"id": cid})


@app.route("/api/chats/<cid>", methods=["PATCH"])
def api_chat_update(cid):
    data = request.get_json() or {}
    db.update_chat(cid, name=data.get("name"), url=data.get("url"))
    return jsonify({"ok": True})


@app.route("/api/chats/<cid>", methods=["DELETE"])
def api_chat_delete(cid):
    db.delete_chat(cid)
    return jsonify({"ok": True})


@app.route("/api/chats/<cid>/move", methods=["POST"])
def api_chat_move(cid):
    data = request.get_json() or {}
    db.move_chat(cid, data.get("project_id"), data.get("insert_before") or "")
    return jsonify({"ok": True})


# models
@app.route("/api/models", methods=["GET"])
def api_models():
    return jsonify(db.get_models())


@app.route("/api/models", methods=["POST"])
def api_model_create():
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    url = (data.get("url") or "").strip()
    mark = (data.get("mark") or "•").strip()[:2] or "•"
    color = (data.get("color") or "#6658E8").strip()
    if not name or not url:
        return jsonify({"error": "name and url required"}), 400
    if any(m["name"] == name for m in db.get_models()):
        return jsonify({"error": "model already exists"}), 400
    db.add_model(name, url, mark, color)
    return jsonify({"ok": True})


@app.route("/api/models/<name>", methods=["PATCH"])
def api_model_update(name):
    data = request.get_json() or {}
    new = (data.get("name") or "").strip()
    url = (data.get("url") or "").strip()
    mark = (data.get("mark") or "•").strip()[:2] or "•"
    color = (data.get("color") or "#6658E8").strip()
    if not new or not url:
        return jsonify({"error": "name and url required"}), 400
    if new != name and any(m["name"] == new for m in db.get_models()):
        return jsonify({"error": "name already taken"}), 400
    db.update_model(name, new, url, mark, color)
    return jsonify({"ok": True})


@app.route("/api/models/<name>/chat_count", methods=["GET"])
def api_model_count(name):
    return jsonify({"count": db.count_chats_with_model(name)})


@app.route("/api/models/<name>", methods=["DELETE"])
def api_model_delete(name):
    delete_chats = request.args.get("delete_chats") == "1"
    db.delete_model(name, delete_chats)
    return jsonify({"ok": True})

# Глобальная переменная для хранения ID активного чата (добавьте это в самое начало файла, после импортов)
# active_chat_id = None 

@app.route("/api/active_chat", methods=["POST"])
def api_set_active_chat():
    global active_chat_id
    data = request.get_json() or {}
    chat_id = data.get("chat_id")
    if chat_id is None:
        return jsonify({"error": "chat_id required"}), 400
    active_chat_id = chat_id
    return jsonify({"ok": True, "active_chat_id": active_chat_id})


@app.route('/api/active_chat', methods=['GET'])
def get_active_chat():
    global active_chat_id
    # Возвращаем ту же переменную, которую мы задали в POST запросе
    return jsonify({'chat_id': active_chat_id})


@app.route('/api/chats/<chat_id>/update_title', methods=['POST'])
def update_chat_title(chat_id):
    data = request.get_json() or {}
    title = (data.get('title') or '').strip()
    
    if not title:
        return jsonify({'error': 'Title is empty'}), 400
    
    try:
        # Обновляем название в базе данных (chat_id здесь теперь строка UUID)
        db._exec('UPDATE chats SET name = ? WHERE id = ?', (title, chat_id))
        return jsonify({'success': True, 'title': title})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route("/api/update_url_from_extension", methods=["POST"])
def api_update_url_from_extension():
    global active_chat_id
    data = request.get_json() or {}
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url required"}), 400

    if not active_chat_id:
        return jsonify({"ok": False, "reason": "no active chat"}), 200

    row = db._one("SELECT model, url FROM chats WHERE id = ?", (active_chat_id,))
    if not row:
        return jsonify({"ok": False, "reason": "chat not found"}), 200

    model_name, old_url = row
    model_row = db._one("SELECT url FROM models WHERE name = ?", (model_name,))
    if not model_row:
        return jsonify({"ok": False, "reason": "model not found"}), 200

    model_domain = model_row[0].split("//")[-1].split("/")[0]
    if model_domain not in url:
        return jsonify({"ok": False, "reason": "domain mismatch"}), 200

    db._exec("UPDATE chats SET url = ? WHERE id = ?", (url, active_chat_id))
    return jsonify({"ok": True, "updated_url": url})

# Куда открывать: "firefox", "chrome", "edge", "brave", "opera", "vivaldi"
# или полный путь: r"C:\Program Files\Mozilla Firefox\firefox.exe"
# Можно переопределить через переменную окружения LLM_HUB_BROWSER
BROWSER = os.environ.get("LLM_HUB_BROWSER", "firefox")

BROWSER_PATHS = {
    "firefox": [
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        r"C:\Program Files\Firefox Developer Edition\firefox.exe",
        r"C:\Program Files\Mozilla Firefox ESR\firefox.exe",
    ],
    "chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ],
    "edge": [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ],
    "brave": [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    ],
    "opera": [
        r"C:\Program Files\Opera\opera.exe",
        r"C:\Users\{user}\AppData\Local\Programs\Opera\opera.exe",
    ],
    "vivaldi": [
        r"C:\Program Files\Vivaldi\Application\vivaldi.exe",
        r"C:\Users\{user}\AppData\Local\Vivaldi\Application\vivaldi.exe",
    ],
}


def _find_browser_exe(browser: str):
    """Возвращает полный путь к exe или None."""
    if not browser:
        return None
    if os.path.isabs(browser) and os.path.exists(browser):
        return browser
    paths = BROWSER_PATHS.get(browser.lower(), [])
    for p in paths:
        p = p.format(user=os.environ.get("USERNAME", ""))
        if os.path.exists(p):
            return p
    return None


def open_browser(url):
    exe = _find_browser_exe(BROWSER)

    if exe:
        try:
            subprocess.Popen([exe, url])
            print(f"[browser] Открываю в: {exe}")
            return
        except Exception as e:
            print(f"[browser] Не удалось запустить {exe}: {e}")

    try:
        webbrowser.get(BROWSER).open(url)
        print(f"[browser] Открываю через webbrowser: {BROWSER}")
        return
    except Exception:
        pass

    print(f"[browser] «{BROWSER}» не найден — открываю браузер по умолчанию")
    webbrowser.open(url)


def main():
    port = int(os.environ.get("LLM_HUB_PORT", "5000"))
    url = f"http://127.0.0.1:{port}"
    threading.Timer(1.2, open_browser, args=(url,)).start()
    print(f"\n  LLM Hub: {url}")
    print(f"  БД:      {DB_PATH}")
    print(f"  Стоп:    Ctrl+C\n")
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()