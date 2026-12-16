from flask import Flask, request, jsonify
import sqlite3
import os
from datetime import datetime, timedelta

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "typing_test.db")
VALID_DURATIONS = (15, 30, 60, 120)
VALID_MODES = ("test", "practice")



def run_query(sql, params=(), fetch=False):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.fetchall() if fetch else None
    finally:
        conn.close()


def init_db():
    run_query("""
        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            wpm REAL NOT NULL,
            raw_wpm REAL NOT NULL,
            accuracy REAL NOT NULL,
            duration INTEGER NOT NULL,
            errors INTEGER NOT NULL,
            mode TEXT NOT NULL DEFAULT 'test',
            created_at TEXT,
            ts TEXT
        )
    """)
    # Purane database ko naye columns ke saath update karna
    cols = {r["name"] for r in run_query("PRAGMA table_info(results)", fetch=True)}
    if "mode" not in cols:
        run_query("ALTER TABLE results ADD COLUMN mode TEXT NOT NULL DEFAULT 'test'")
    if "ts" not in cols:
        run_query("ALTER TABLE results ADD COLUMN ts TEXT")
    rows = run_query("SELECT id, created_at FROM results WHERE ts IS NULL", fetch=True)
    for r in rows:
        try:
            ts = datetime.strptime(r["created_at"], "%d %b %Y, %I:%M %p")
        except (TypeError, ValueError):
            ts = datetime.now()
        run_query("UPDATE results SET ts = ? WHERE id = ?",
                  (ts.strftime("%Y-%m-%d %H:%M:%S"), r["id"]))


# ---------- API routes ----------
@app.post("/api/results")
def save_result():
    data = request.get_json(silent=True) or {}
    try:
        wpm = float(data["wpm"])
        raw = float(data["raw"])
        accuracy = float(data["accuracy"])
        duration = int(data["duration"])
        errors = int(data["errors"])
    except (KeyError, TypeError, ValueError):
        return jsonify(error="Invalid data"), 400

    mode = data.get("mode", "test")
    if mode not in VALID_MODES:
        mode = "test"
    if duration not in VALID_DURATIONS:
        return jsonify(error="Invalid duration"), 400
    if not (0 <= wpm <= 400) or not (0 <= accuracy <= 100) or errors < 0:
        return jsonify(error="Values out of range"), 400

    now = datetime.now()
    run_query(
        "INSERT INTO results (wpm, raw_wpm, accuracy, duration, errors, mode, created_at, ts) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (round(wpm, 1), round(raw, 1), round(accuracy, 1), duration, errors, mode,
         now.strftime("%d %b %Y, %I:%M %p"), now.strftime("%Y-%m-%d %H:%M:%S")),
    )
    return jsonify(ok=True)


@app.get("/api/history")
def history():
    since = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d 00:00:00")
    rows = run_query(
        "SELECT wpm, raw_wpm, accuracy, duration, errors, mode, ts "
        "FROM results WHERE ts >= ? ORDER BY ts DESC",
        (since,), fetch=True,
    )
    tests = [dict(r) for r in rows]

    # Har din ka data (pichle 30 din, aaj tak)
    by_day = {}
    for t in tests:
        by_day.setdefault(t["ts"][:10], []).append(t)

    days = []
    today = datetime.now()
    for i in range(29, -1, -1):
        d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        items = by_day.get(d, [])
        days.append({
            "date": d,
            "tests": len(items),
            "avg_wpm": round(sum(x["wpm"] for x in items) / len(items), 1) if items else None,
            "best_wpm": max((x["wpm"] for x in items), default=None),
            "avg_acc": round(sum(x["accuracy"] for x in items) / len(items), 1) if items else None,
        })

    n = len(tests)
    summary = {
        "total": n,
        "best": max((t["wpm"] for t in tests), default=0),
        "avg_wpm": round(sum(t["wpm"] for t in tests) / n, 1) if n else 0,
        "avg_acc": round(sum(t["accuracy"] for t in tests) / n, 1) if n else 0,
    }
    return jsonify(days=days, summary=summary, recent=tests[:100])


# ---------- Frontend ----------
PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TypeMaster - Typing Practice</title>
<style>
  :root {
    --bg: #0f172a; --card: #1e293b; --muted: #94a3b8; --text: #e2e8f0;
    --accent: #38bdf8; --ok: #22c55e; --bad: #ef4444; --line: #334155;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: var(--bg); color: var(--text);
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    display: flex; flex-direction: column; align-items: center; padding: 20px 16px;
  }
  button {
    font: inherit; cursor: pointer; border: 1px solid var(--line); background: var(--card);
    color: var(--text); padding: 9px 16px; border-radius: 10px; transition: .15s;
  }
  button:hover { border-color: var(--accent); }
  button.active, button.primary {
    background: var(--accent); color: var(--bg); border-color: var(--accent); font-weight: 600;
  }

  /* Top bar */
  .topbar {
    width: 100%; max-width: 960px; display: flex; justify-content: space-between;
    align-items: center; margin-bottom: 18px;
  }
  .logo { font-size: 26px; font-weight: 700; letter-spacing: .5px; }
  .logo span { color: var(--accent); }
  .menuWrap { position: relative; }
  .dots { font-size: 22px; line-height: 1; padding: 6px 14px; }
  .dropdown {
    display: none; position: absolute; right: 0; top: 48px; min-width: 170px; z-index: 20;
    background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 6px;
    box-shadow: 0 12px 30px rgba(0, 0, 0, .4);
  }
  .dropdown.show { display: block; }
  .dropdown button {
    display: block; width: 100%; text-align: left; border: none; background: none;
    padding: 10px 14px; border-radius: 8px;
  }
  .dropdown button:hover { background: #0f172a; }
  .dropdown button.current { color: var(--accent); font-weight: 600; }

  /* Pages */
  .page { display: none; width: 100%; max-width: 960px; flex-direction: column; align-items: center; }
  .page.active { display: flex; }
  .ptitle { margin: 0 0 6px; font-size: 26px; }
  .sub { color: var(--muted); margin: 4px 0 18px; text-align: center; }
  .modeLabel {
    font-size: 13px; color: var(--accent); background: var(--card); padding: 6px 14px;
    border-radius: 20px; margin-bottom: 14px;
  }

  /* Typing test */
  .durations { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; }
  .stats { display: flex; gap: 14px; margin: 20px 0; flex-wrap: wrap; justify-content: center; }
  .stat { background: var(--card); border-radius: 14px; padding: 14px 24px; min-width: 130px; text-align: center; }
  .stat b { display: block; font-size: 30px; color: var(--accent); font-variant-numeric: tabular-nums; }
  .stat span { font-size: 13px; color: var(--muted); }
  .test-box {
    width: min(920px, 100%); background: var(--card); border-radius: 16px; padding: 6px; user-select: none;
  }
  .viewport { height: 190px; overflow: hidden; padding: 18px 20px; }
  .passage {
    position: relative;
    font-family: "Courier New", Consolas, monospace; font-size: 22px; line-height: 1.75;
    white-space: pre-wrap; word-break: break-word; color: #94a3b8;
  }
  .ok { color: var(--ok); }
  .bad { color: var(--bad); background: rgba(239, 68, 68, .15); border-radius: 3px; }
  .cur { border-bottom: 2px solid var(--accent); background: rgba(56, 189, 248, .12); border-radius: 2px; }
  #input {
    width: min(920px, 100%); margin-top: 16px; padding: 14px 18px; font-size: 18px;
    background: var(--card); color: var(--text); border: 1px solid var(--line); border-radius: 12px;
    font-family: "Courier New", Consolas, monospace; outline: none;
  }
  #input:focus { border-color: var(--accent); }
  #input:disabled { opacity: .5; }
  .controls { margin-top: 16px; display: flex; gap: 10px; align-items: center; color: var(--muted); font-size: 14px; }
  kbd { background: var(--line); padding: 2px 7px; border-radius: 5px; font-family: inherit; color: var(--text); }

  /* Practice */
  .cats { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; width: 100%; }
  .cat { background: var(--card); border-radius: 16px; padding: 20px; display: flex; flex-direction: column; gap: 10px; }
  .cat h3 { margin: 0; font-size: 18px; color: var(--accent); }
  .cat p { margin: 0; color: var(--muted); font-size: 14px; line-height: 1.5; flex: 1; }
  .cat button { align-self: flex-start; }

  /* History */
  .summary { display: flex; gap: 12px; margin-bottom: 4px; flex-wrap: wrap; width: 100%; }
  .summary div { flex: 1; min-width: 130px; background: var(--card); border-radius: 12px; padding: 14px; text-align: center; }
  .summary b { display: block; font-size: 24px; color: var(--accent); }
  .summary span { font-size: 12px; color: var(--muted); }
  .panel { width: 100%; background: var(--card); border-radius: 16px; padding: 18px; margin-top: 14px; }
  .panel h3 { margin: 0 0 12px; font-size: 16px; }
  .tablewrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th, td { text-align: left; padding: 9px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
  th { color: var(--muted); font-weight: 500; }

  /* Game */
  .hud { display: flex; gap: 12px; justify-content: center; flex-wrap: wrap; margin-bottom: 14px; }
  .hud div { background: var(--card); padding: 10px 18px; border-radius: 12px; color: var(--muted); font-size: 13px; text-align: center; }
  .hud b { display: block; color: var(--accent); font-size: 22px; }
  .gameArea {
    position: relative; width: 100%; height: 440px; background: var(--card);
    border-radius: 16px; overflow: hidden;
  }
  .gword {
    position: absolute; background: var(--line); color: var(--text); padding: 6px 12px;
    border-radius: 8px; font-family: "Courier New", Consolas, monospace; font-size: 18px;
    white-space: nowrap; border-bottom: 3px solid var(--accent);
  }
  .gmsg {
    position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
    text-align: center; color: var(--muted); font-size: 18px; background: rgba(15, 23, 42, .55); padding: 20px;
  }
  .gameBar { display: flex; gap: 10px; margin-top: 14px; width: 100%; }
  .gameBar input {
    flex: 1; padding: 12px 16px; border-radius: 12px; border: 1px solid var(--line);
    background: var(--card); color: var(--text); font-size: 17px; font-family: "Courier New", monospace; outline: none;
  }
  .gameBar input:focus { border-color: var(--accent); }

  /* Result modal */
  .overlay {
    position: fixed; inset: 0; background: rgba(2, 6, 23, .75); display: none;
    align-items: center; justify-content: center; padding: 16px; z-index: 30;
  }
  .overlay.show { display: flex; }
  .modal { background: var(--card); border-radius: 18px; padding: 28px; width: min(420px, 100%); text-align: center; }
  .modal h2 { margin: 0 0 6px; }
  .modal .msg { color: var(--muted); margin-bottom: 18px; }
  .modal .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 20px; }
  .modal .grid div { background: var(--bg); border-radius: 12px; padding: 14px; }
  .modal .grid b { display: block; font-size: 26px; color: var(--accent); }
  .modal .grid span { font-size: 12px; color: var(--muted); }
  
/* =====================================
   TYPEMASTER - FULL SCREEN BLACK & WHITE
===================================== */

:root {
    --bg: #000000;
    --card: #111111;
    --muted: #aaaaaa;
    --text: #ffffff;
    --accent: #ffffff;
    --ok: #ffffff;
    --bad: #ffffff;
    --line: #444444;
}

* {
    box-sizing: border-box;
}

html, body {
    width: 100%;
    min-height: 100%;
    margin: 0;
    background: #000000;
    color: #ffffff;
}

body {
    min-height: 100vh;
    padding: 20px 3%;
    align-items: stretch;
}

/* Full screen header */
.topbar {
    width: 100%;
    max-width: none;
}

/* All pages full width */
.page {
    width: 100%;
    max-width: none;
}

/* Logo */
.logo span {
    color: #ffffff;
}

/* Buttons */
button {
    background: #111111;
    color: #ffffff;
    border: 1px solid #555555;
}

button:hover {
    background: #ffffff;
    color: #000000;
    border-color: #ffffff;
}

button.active,
button.primary {
    background: #ffffff;
    color: #000000;
    border-color: #ffffff;
}

/* Dropdown */
.dropdown {
    background: #111111;
    border-color: #555555;
}

.dropdown button:hover {
    background: #333333;
    color: #ffffff;
}

/* Labels */
.modeLabel {
    background: #222222;
    color: #ffffff;
}

/* Stats cards */
.stats {
    width: 100%;
    justify-content: center;
}

.stat {
    background: #111111;
    border: 1px solid #333333;
    flex: 1;
    max-width: 220px;
}

.stat b,
.summary b,
.hud b {
    color: #ffffff;
}

/* Typing passage - BIGGER TEXT */
.test-box {
    width: 100%;
    max-width: none;
    background: #111111;
    border: 1px solid #333333;
    border-radius: 16px;
}

.viewport {
    height: 42vh;
    min-height: 300px;
    max-height: 550px;
    overflow-y: auto;
    padding: 25px 30px;
}

.passage {
    font-size: 30px;
    line-height: 2;
    letter-spacing: 1px;
    color: #cccccc;
    font-weight: 500;
    word-break: normal;
    overflow-wrap: anywhere;
}

/* Correct and incorrect characters */
.passage .ok {
    color: #ffffff;
    background: #292929;
}

.passage .bad {
    color: #ffffff;
    background: #555555;
    text-decoration: underline;
    text-decoration-color: #ffffff;
}

.passage .cur {
    color: #ffffff;
    background: #444444;
    border-bottom: 3px solid #ffffff;
}

/* Input */
#input {
    width: 100%;
    max-width: none;
    background: #111111;
    color: #ffffff;
    border: 1px solid #666666;
    font-size: 21px;
    padding: 18px 22px;
}

#input:focus {
    border-color: #ffffff;
}

/* Practice cards */
.cats {
    width: 100%;
}

.cat {
    background: #111111;
    border: 1px solid #333333;
}

.cat h3 {
    color: #ffffff;
}

/* History */
.summary {
    width: 100%;
}

.summary div,
.panel {
    background: #111111;
    border: 1px solid #333333;
}

th, td {
    border-bottom-color: #333333;
}

/* Chart monochrome */
#chart svg [stroke="#38bdf8"] {
    stroke: #ffffff;
}

#chart svg [fill="#38bdf8"] {
    fill: #ffffff;
}

/* Game */
.gameArea {
    background: #111111;
    border: 1px solid #444444;
}

.gword {
    background: #ffffff;
    color: #000000;
    border-bottom: 3px solid #888888;
}

.gmsg {
    background: rgba(0, 0, 0, .8);
    color: #ffffff;
}

#gameMsg b {
    color: #ffffff !important;
}

.gameBar input {
    background: #111111;
    color: #ffffff;
}

/* Result popup */
.overlay {
    background: rgba(0, 0, 0, .9);
}

.modal {
    background: #111111;
    border: 1px solid #555555;
}

.modal .grid div {
    background: #000000;
}

.modal .grid b {
    color: #ffffff;
}

/* Keyboard shortcuts */
kbd {
    background: #444444;
    color: #ffffff;
}

/* Responsive mobile */
@media (max-width: 768px) {
    body {
        padding: 12px;
    }

    .passage {
        font-size: 23px;
        line-height: 1.9;
    }

    .viewport {
        height: 40vh;
        min-height: 250px;
        padding: 16px;
    }

    .stat {
        min-width: 130px;
        padding: 12px;
    }

    .stat b {
        font-size: 24px;
    }
}

/* DIRECT TYPING - HIDE INPUT BOX */
#input {
    position: fixed !important;
    left: -10000px !important;
    top: 0 !important;
    width: 1px !important;
    height: 1px !important;
    opacity: 0 !important;
    pointer-events: none !important;
}

/* Typing area clickable */
.test-box {
    cursor: text;
    width: 100%;
    max-width: none;
}

/* Wrong characters RED */
.passage .bad {
    color: #ff3333 !important;
    background: rgba(255, 0, 0, 0.15) !important;
    border-radius: 3px;
}

/* Correct characters WHITE */
.passage .ok {
    color: #ffffff !important;
    background: transparent !important;
}

/* Current character */
.passage .cur {
    color: #ffffff;
    background: #444444;
    border-bottom: 3px solid #ffffff;
}

/* Typing area spacing */
.viewport {
    height: 55vh;
    min-height: 350px;
    max-height: 650px;
    padding: 25px 30px;
}

/* Cursor */
.passage {
    font-size: 30px;
    line-height: 2;
    letter-spacing: 1px;
}

/* Remove unnecessary input spacing */
#input {
    margin: 0 !important;
}

/* Keep controls below typing area */
.controls {
    margin-top: 12px;
}

</style>
</head>
<body>

<header class="topbar">
  <div class="logo">Type<span>Master</span></div>
  <div class="menuWrap">
    <button id="menuBtn" class="dots" aria-label="Menu">&#8942;</button>
    <div class="dropdown" id="dropdown">
      <button data-page="home">Home</button>
      <button data-page="practice">Practice</button>
      <button data-page="history">History</button>
      <button data-page="game">Game</button>
    </div>
  </div>
</header>

<!-- HOME: typing test -->
<section class="page active" id="page-home">
  <p class="sub">Apni typing speed badhaiye, roz practice kijiye</p>
  <div class="modeLabel" id="modeLabel">Free typing test</div>

  <div class="durations">
    <button data-d="15">15s</button>
    <button data-d="30" class="active">30s</button>
    <button data-d="60">60s</button>
    <button data-d="120">2 min</button>
  </div>

  <div class="stats">
    <div class="stat"><b id="time">30</b><span>Time (sec)</span></div>
    <div class="stat"><b id="wpm">0</b><span>WPM</span></div>
    <div class="stat"><b id="acc">100%</b><span>Accuracy</span></div>
    <div class="stat"><b id="errs">0</b><span>Errors</span></div>
  </div>

  <div class="test-box">
    <div class="viewport" id="viewport"><div class="passage" id="passage"></div></div>
  </div>

  <input id="input" type="text" autocomplete="off" autocapitalize="off" spellcheck="false"
         placeholder="Yahan type karna shuru karein..." />

  <div class="controls">
    <button id="restart">Restart</button>
    <span>Shortcut: <kbd>Tab</kbd> ya <kbd>Esc</kbd></span>
  </div>
</section>

<!-- PRACTICE -->
<section class="page" id="page-practice">
  <h2 class="ptitle">Practice</h2>
  <p class="sub">Wo keys aur words jinme sabse zyada galtiyan hoti hain. Koi category chuniye:</p>
  <div class="cats">
    <div class="cat">
      <h3>b / v aur m / n</h3>
      <p>Ye keys ek dusre ke paas hain, isliye sabse zyada galat type hoti hain.</p>
      <button data-cat="bv" class="primary">Start</button>
    </div>
    <div class="cat">
      <h3>Spelling jo galat hoti hai</h3>
      <p>Words jo log aksar galat likhte hain, jaise definitely, separate, necessary.</p>
      <button data-cat="spell" class="primary">Start</button>
    </div>
    <div class="cat">
      <h3>Sirf left hand</h3>
      <p>Sirf left hand se type hone wale words. Finger movement improve hogi.</p>
      <button data-cat="left" class="primary">Start</button>
    </div>
    <div class="cat">
      <h3>Sirf right hand</h3>
      <p>Sirf right hand se type hone wale words. Dono haathon me balance banega.</p>
      <button data-cat="right" class="primary">Start</button>
    </div>
    <div class="cat">
      <h3>Numbers aur symbols</h3>
      <p>Number row, @, #, $, %, brackets aur special characters ki practice.</p>
      <button data-cat="symbols" class="primary">Start</button>
    </div>
    <div class="cat">
      <h3>Capital letters</h3>
      <p>Shift key ke saath capital letters aur punctuation ki practice.</p>
      <button data-cat="caps" class="primary">Start</button>
    </div>
  </div>
  <button onclick="startFree()" style="margin-top:20px">Free test par jayein</button>
</section>

<!-- HISTORY -->
<section class="page" id="page-history">
  <h2 class="ptitle">History</h2>
  <p class="sub">Pichle 30 din ki typing speed aur timing</p>
  <div class="summary">
    <div><b id="hTests">0</b><span>Total Tests</span></div>
    <div><b id="hBest">0</b><span>Best WPM</span></div>
    <div><b id="hAvg">0</b><span>Average WPM</span></div>
    <div><b id="hAcc">0%</b><span>Average Accuracy</span></div>
  </div>
  <div class="panel">
    <h3>WPM ka daily trend</h3>
    <div id="chart"></div>
  </div>
  <div class="panel">
    <h3>Recent tests</h3>
    <div class="tablewrap">
      <table>
        <thead><tr><th>Date</th><th>Time</th><th>Mode</th><th>Duration</th><th>WPM</th><th>Accuracy</th><th>Errors</th></tr></thead>
        <tbody id="hBody"></tbody>
      </table>
    </div>
  </div>
</section>

<!-- GAME -->
<section class="page" id="page-game">
  <p class="sub">Girte hue words ko type karke bachayein. Har word sahi likhne par score badhega.</p>
  <div class="hud">
    <div>Score <b id="gScore">0</b></div>
    <div>Level <b id="gLevel">1</b></div>
    <div>Lives <b id="gLives">3</b></div>
    <div>Best <b id="gBest">0</b></div>
  </div>
  <div class="gameArea" id="gameArea">
    <div class="gmsg" id="gameMsg">Start dabayein aur girte hue words type karein</div>
  </div>
  <div class="gameBar">
    <input id="gInput" type="text" autocomplete="off" autocapitalize="off" spellcheck="false"
           placeholder="Word type karein..." />
    <button id="gStart" class="primary">Start</button>
  </div>
</section>

<div class="overlay" id="overlay">
  <div class="modal">
    <h2 id="modalTitle">Test Complete!</h2>
    <p class="msg" id="msg"></p>
    <div class="grid">
      <div><b id="rWpm">0</b><span>WPM</span></div>
      <div><b id="rRaw">0</b><span>Raw WPM</span></div>
      <div><b id="rAcc">0%</b><span>Accuracy</span></div>
      <div><b id="rErr">0</b><span>Errors</span></div>
    </div>
    <button class="primary" id="again">Phir se try karein</button>
  </div>
</div>

<script>
const WORDS = [
  "the","be","to","of","and","a","in","that","have","it","for","not","on","with","he","as","you","do","at",
  "this","but","his","by","from","they","we","say","her","she","or","an","will","my","one","all","would",
  "there","their","what","so","up","out","if","about","who","get","which","go","me","when","make","can",
  "like","time","no","just","him","know","take","people","into","year","your","good","some","could","them",
  "see","other","than","then","now","look","only","come","its","over","think","also","back","after","use",
  "two","how","our","work","first","well","way","even","new","want","because","any","these","give","day",
  "most","us","practice","keyboard","speed","accuracy","focus","steady","rhythm","patience","improve",
  "computer","screen","letter","window","simple","careful","fingers","posture","learning","progress",
  "consistent","daily","session","quality","target","record","growth","morning","light","water","river"
];

const CATEGORIES = {
  bv:      { title: "b / v aur m / n", items: ["very","bomb","above","believe","navy","vibe","member","combine","nominal","number","never","bravo","verb","mobile","embrace","vanish","beverage","number","minimum","mixed"] },
  spell:   { title: "Spelling practice", items: ["receive","believe","definitely","separate","necessary","occurred","accommodate","government","recommend","column","beginning","business","calendar","immediately","privilege","until","successful","weird","friend","address"] },
  left:    { title: "Sirf left hand", items: ["were","tree","dare","bread","great","fast","sad","tread","cafe","wear","server","asset","state","grass","sweet","saw","race","stare","fear","award"] },
  right:   { title: "Sirf right hand", items: ["you","pop","lion","might","hop","union","john","mine","joy","look","hill","minimum","opinion","noon","yon","pool","kin","light","nil","pulp"] },
  symbols: { title: "Numbers aur symbols", items: ["2026","3.14","#hashtag","user@mail.com","$500","50%","(x+y)","[item]","a+b=c","1/2","e-mail","{code}","*star*","10:45","q&a","#1","(2*3)","$99.99","5/10","@home"] },
  caps:    { title: "Capital letters", items: ["Delhi","India","Shubham","JavaScript","Python","Hello,","Good Morning!","Yes;","Maybe?","React","Flask","SQL","Monday,","Keyboard!","Typing:","OpenAI","Google","Windows"] }
};

const GAME_WORDS = WORDS.filter(w => w.length <= 7);

const $ = id => document.getElementById(id);
const input = $("input"), passageEl = $("passage"), viewport = $("viewport");

let POOL = WORDS, punctuate = true, currentMode = "test", currentPage = "home";
let duration = 30, passage = "", typed = "", errors = 0;
let started = false, finished = false, startTs = 0, timer = null;

// ---------- Typing engine ----------
function randomWords(n) {
  const out = [];
  for (let i = 0; i < n; i++) {
    let w = POOL[Math.floor(Math.random() * POOL.length)];
    if (punctuate && Math.random() < 0.07) w += [",", ".", "?", "!"][Math.floor(Math.random() * 4)];
    out.push(w);
  }
  return out.join(" ") + " ";
}

function esc(ch) {
  return ch === "<" ? "&lt;" : ch === ">" ? "&gt;" : ch === "&" ? "&amp;" : ch;
}

function correctCount() {
  let c = 0;
  for (let i = 0; i < typed.length; i++) if (typed[i] === passage[i]) c++;
  return c;
}

function render() {
  const limit = Math.min(passage.length, typed.length + 300);
  let html = "";
  for (let i = 0; i < limit; i++) {
    const ch = esc(passage[i]);
    let cls = "";
    if (i < typed.length) cls = typed[i] === passage[i] ? "ok" : "bad";
    else if (i === typed.length) cls = "cur";
    html += cls ? `<span class="${cls}">${ch}</span>` : ch;
  }
  passageEl.innerHTML = html;
  const cur = passageEl.querySelector(".cur");
  viewport.scrollTop = cur ? Math.max(0, cur.offsetTop - 60) : 0;
}

function updateLive(elapsedSec) {
  const minutes = Math.max(elapsedSec, 3) / 60;
  $("wpm").textContent = Math.round(correctCount() / 5 / minutes);
  const acc = typed.length ? Math.round((correctCount() / typed.length) * 100) : 100;
  $("acc").textContent = acc + "%";
  $("errs").textContent = errors;
}

function tick() {
  const elapsed = (performance.now() - startTs) / 1000;
  const left = Math.max(0, duration - elapsed);
  $("time").textContent = Math.ceil(left);
  updateLive(elapsed);
  if (left <= 0) finish();
}

function startTimer() {
  started = true;
  startTs = performance.now();
  timer = setInterval(tick, 100);
}

function reset() {
  clearInterval(timer);
  passage = randomWords(60);
  typed = ""; errors = 0; started = false; finished = false;
  input.value = ""; input.disabled = false;
  $("time").textContent = duration;
  $("wpm").textContent = "0";
  $("acc").textContent = "100%";
  $("errs").textContent = "0";
  $("overlay").classList.remove("show");
  render();
  if (currentPage === "home") input.focus();
}

function finish() {
  if (finished) return;
  finished = true;
  clearInterval(timer);
  input.disabled = true;

  const correct = correctCount();
  const minutes = duration / 60;
  const wpm = Math.round(correct / 5 / minutes);
  const raw = Math.round(typed.length / 5 / minutes);
  const accuracy = typed.length ? Math.round((correct / typed.length) * 100) : 0;

  $("time").textContent = "0";
  $("modalTitle").textContent = currentMode === "practice" ? "Practice Complete!" : "Test Complete!";
  $("rWpm").textContent = wpm;
  $("rRaw").textContent = raw;
  $("rAcc").textContent = accuracy + "%";
  $("rErr").textContent = errors;
  $("msg").textContent = wpm < 20 ? "Koi baat nahi, roz practice se speed badhegi."
    : wpm < 40 ? "Achha progress hai, aur practice karein."
    : wpm < 60 ? "Badhiya! Aap achhe typist ban rahe hain."
    : "Kamaal ki speed! Aap expert level par hain.";
  $("overlay").classList.add("show");

  fetch("/api/results", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wpm, raw, accuracy, duration, errors, mode: currentMode })
  }).catch(() => {});
}

input.addEventListener("input", () => {
  if (finished) return;
  if (!started) startTimer();
  const val = input.value;
  if (val.length > typed.length) {
    for (let i = typed.length; i < val.length; i++) {
      if (val[i] !== passage[i]) errors++;
    }
  }
  typed = val;
  if (passage.length - typed.length < 80) passage += randomWords(40);
  render();
  updateLive((performance.now() - startTs) / 1000);
});
input.addEventListener("paste", e => e.preventDefault());
input.addEventListener("drop", e => e.preventDefault());

document.addEventListener("keydown", e => {
  if (currentPage !== "home") return;
  if (e.key === "Tab" || e.key === "Escape") { e.preventDefault(); reset(); }
});

document.querySelectorAll(".durations button").forEach(btn => {
  btn.addEventListener("click", () => {
    duration = parseInt(btn.dataset.d, 10);
    document.querySelectorAll(".durations button").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    reset();
  });
});

$("restart").addEventListener("click", reset);
$("again").addEventListener("click", reset);

// Direct typing anywhere in typing area
passageEl.parentElement.addEventListener("click", () => {
    if (currentPage === "home" && !finished) {
        input.focus();
    }
});

// Automatically focus when website opens
window.addEventListener("load", () => {
    input.focus();
});

// Keep keyboard ready for typing
document.addEventListener("click", (e) => {
    if (
        currentPage === "home" &&
        !finished &&
        !e.target.closest("button")
    ) {
        input.focus();
    }
});

// ---------- Modes ----------
function startFree() {
  POOL = WORDS; punctuate = true; currentMode = "test";
  $("modeLabel").textContent = "Free typing test";
  showPage("home");
  reset();
}

function startPractice(key) {
  const c = CATEGORIES[key];
  POOL = c.items; punctuate = false; currentMode = "practice";
  $("modeLabel").textContent = "Practice: " + c.title;
  showPage("home");
  reset();
}

function goHome() {
  if (currentMode === "practice") startFree();
  else showPage("home");
}

document.querySelectorAll("[data-cat]").forEach(btn =>
  btn.addEventListener("click", () => startPractice(btn.dataset.cat)));

// ---------- Navigation ----------
function showPage(name) {
  if (currentPage === "game" && name !== "game") gRunning = false;
  currentPage = name;
  document.querySelectorAll(".page").forEach(p => p.classList.toggle("active", p.id === "page-" + name));
  document.querySelectorAll("[data-page]").forEach(b => b.classList.toggle("current", b.dataset.page === name));
  if (name === "history") loadHistory();
  if (name === "game") $("gBest").textContent = gBest;
  window.scrollTo(0, 0);
}

$("menuBtn").addEventListener("click", e => {
  e.stopPropagation();
  $("dropdown").classList.toggle("show");
});
document.addEventListener("click", () => $("dropdown").classList.remove("show"));
document.querySelectorAll("[data-page]").forEach(btn => btn.addEventListener("click", () => {
  $("dropdown").classList.remove("show");
  const p = btn.dataset.page;
  if (p === "home") goHome();
  else showPage(p);
}));

// ---------- History ----------
function loadHistory() {
  fetch("/api/history")
    .then(r => r.json())
    .then(renderHistory)
    .catch(() => {});
}

function renderHistory(d) {
  const s = d.summary;
  $("hTests").textContent = s.total;
  $("hBest").textContent = s.best;
  $("hAvg").textContent = s.avg_wpm;
  $("hAcc").textContent = s.avg_acc + "%";

  const days = d.days;
  const W = 900, H = 260, P = 34;
  const vals = days.filter(x => x.avg_wpm != null).map(x => x.avg_wpm);
  const max = Math.max(60, ...vals);

  if (!vals.length) {
    $("chart").innerHTML = '<p class="sub">Abhi chart ke liye data nahi hai. Pehla test dijiye!</p>';
  } else {
    const pts = [];
    days.forEach((x, i) => {
      if (x.avg_wpm != null) {
        pts.push({
          px: P + i * (W - 2 * P) / 29,
          py: H - P - (x.avg_wpm / max) * (H - 2 * P),
          x
        });
      }
    });
    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%">`;
    for (let g = 0; g <= 4; g++) {
      const y = P + g * (H - 2 * P) / 4;
      svg += `<line x1="${P}" x2="${W - P}" y1="${y}" y2="${y}" stroke="#334155"/>`;
      svg += `<text x="4" y="${y + 4}" fill="#94a3b8" font-size="11">${Math.round(max - g * max / 4)}</text>`;
    }
    if (pts.length > 1) {
      svg += `<polyline fill="none" stroke="#38bdf8" stroke-width="2.5" points="${pts.map(p => p.px + "," + p.py).join(" ")}"/>`;
    }
    pts.forEach(p => {
      svg += `<circle cx="${p.px}" cy="${p.py}" r="4" fill="#38bdf8"><title>${p.x.date}: ${p.x.avg_wpm} WPM (${p.x.tests} test)</title></circle>`;
    });
    days.forEach((x, i) => {
      if (i % 5 === 0 || i === 29) {
        svg += `<text x="${P + i * (W - 2 * P) / 29}" y="${H - 8}" fill="#94a3b8" font-size="11" text-anchor="middle">${x.date.slice(5)}</text>`;
      }
    });
    svg += "</svg>";
    $("chart").innerHTML = svg;
  }

  $("hBody").innerHTML = d.recent.length
    ? d.recent.map(r => `
        <tr>
          <td>${r.ts.slice(0, 10)}</td>
          <td>${r.ts.slice(11, 16)}</td>
          <td>${r.mode === "practice" ? "Practice" : "Test"}</td>
          <td>${r.duration}s</td>
          <td>${r.wpm}</td>
          <td>${r.accuracy}%</td>
          <td>${r.errors}</td>
        </tr>`).join("")
    : '<tr><td colspan="7" style="color:#94a3b8">Pichle 30 din me koi test nahi hua</td></tr>';
}

// ---------- Game ----------
const gArea = $("gameArea"), gInput = $("gInput");
let gWords = [], gRunning = false, gToken = 0, gLast = 0, gLastSpawn = 0;
let gScore = 0, gLives = 3, gDestroyed = 0, gLevel = 1;
let gBest = Number(localStorage.getItem("tm_best") || 0);

function gClear() {
  gWords.forEach(w => w.el.remove());
  gWords = [];
  gScore = 0; gLives = 3; gDestroyed = 0; gLevel = 1;
  updateHud();
}

function updateHud() {
  $("gScore").textContent = gScore;
  $("gLevel").textContent = gLevel;
  $("gLives").textContent = gLives;
}

function gStart() {
  gClear();
  gRunning = true;
  const token = ++gToken;
  gInput.disabled = false;
  gInput.value = "";
  gInput.focus();
  $("gameMsg").style.display = "none";
  gLast = performance.now();
  gLastSpawn = gLast;
  requestAnimationFrame(t => gLoop(t, token));
}

function spawnG(W) {
  const word = GAME_WORDS[Math.floor(Math.random() * GAME_WORDS.length)];
  const el = document.createElement("div");
  el.className = "gword";
  el.textContent = word;
  el.style.left = Math.round(10 + Math.random() * Math.max(10, W - 150)) + "px";
  el.style.top = "-40px";
  gArea.appendChild(el);
  gWords.push({ el, word, y: -40, mult: 0.85 + Math.random() * 0.4 });
}

function gLoop(now, token) {
  if (!gRunning || token !== gToken) return;
  const dt = Math.min(0.1, (now - gLast) / 1000);
  gLast = now;
  const H = gArea.clientHeight, W = gArea.clientWidth;
  const spawnEvery = Math.max(600, 1700 - (gLevel - 1) * 150);
  const speed = 40 + (gLevel - 1) * 12;

  if (now - gLastSpawn > spawnEvery) { spawnG(W); gLastSpawn = now; }

  gWords = gWords.filter(w => {
    w.y += speed * w.mult * dt;
    w.el.style.top = w.y + "px";
    if (w.y > H - 36) {
      w.el.remove();
      gLives--;
      return false;
    }
    return true;
  });

  updateHud();
  if (gLives <= 0) { gameOver(); return; }
  requestAnimationFrame(t => gLoop(t, token));
}

function gameOver() {
  gRunning = false;
  gInput.disabled = true;
  if (gScore > gBest) {
    gBest = gScore;
    localStorage.setItem("tm_best", gBest);
  }
  $("gBest").textContent = gBest;
  const m = $("gameMsg");
  m.style.display = "flex";
  m.innerHTML = `Game over! Score: <b style="color:#38bdf8">&nbsp;${gScore}&nbsp;</b><br>Dobara khelne ke liye Start dabayein`;
}

gInput.addEventListener("input", () => {
  if (!gRunning) return;
  const v = gInput.value.trim().toLowerCase();
  const idx = gWords.findIndex(w => w.word === v);
  if (idx > -1) {
    const w = gWords[idx];
    w.el.remove();
    gWords.splice(idx, 1);
    gInput.value = "";
    gScore += w.word.length * 10;
    gDestroyed++;
    gLevel = 1 + Math.floor(gDestroyed / 10);
    updateHud();
  }
});

$("gStart").addEventListener("click", gStart);

// ---------- Init ----------
startFree();
</script>
</body>
</html>
"""


@app.get("/")
def index():
    return PAGE


if __name__ == "__main__":
    init_db()
    app.run(debug=True)