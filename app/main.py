import os
import sqlite3
import time
from contextlib import closing
from collections import Counter

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

DB_PATH = os.getenv("DATABASE_PATH", "mendi_bot.sqlite3")
INGEST_KEY = os.getenv("INGEST_KEY", "")
app = FastAPI(title="Mendi Bot API", version="0.1.0")


def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def initialize():
    with closing(connect()) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game TEXT NOT NULL,
                round_id TEXT,
                result TEXT NOT NULL,
                source TEXT NOT NULL,
                received_at INTEGER NOT NULL,
                UNIQUE(game, round_id)
            )
        """)
        con.commit()


initialize()


class ResultInput(BaseModel):
    game: str = Field(pattern="^(aviator|bacbo)$")
    result: str = Field(min_length=1, max_length=40)
    round_id: str | None = Field(default=None, max_length=120)
    source: str = Field(default="manual_test", max_length=80)


@app.get("/health")
def health():
    return {"status": "ok", "service": "mendi-bot", "version": "0.1.0"}


@app.post("/api/results")
def add_result(item: ResultInput, x_ingest_key: str | None = Header(default=None)):
    if INGEST_KEY and x_ingest_key != INGEST_KEY:
        raise HTTPException(status_code=401, detail="Chave de ingestão inválida")

    if item.game == "aviator":
        try:
            number = float(item.result.lower().replace("x", "").replace(",", "."))
            if number < 1:
                raise ValueError
            result = f"{number:.2f}x"
        except ValueError:
            raise HTTPException(status_code=422, detail="Multiplicador Aviator inválido")
    else:
        result = item.result.strip().lower()
        if result not in {"player", "banker", "tie", "empate"}:
            raise HTTPException(
                status_code=422,
                detail="Bac Bo aceita player, banker, tie ou empate"
            )

    try:
        with closing(connect()) as con:
            con.execute(
                """INSERT INTO results(game, round_id, result, source, received_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (item.game, item.round_id, result, item.source, int(time.time()))
            )
            con.commit()
    except sqlite3.IntegrityError:
        return {"ok": True, "duplicate": True, "message": "Ronda já registada"}

    return {"ok": True, "duplicate": False, "game": item.game, "result": result}


@app.get("/api/summary/{game}")
def summary(game: str, limit: int = 100):
    if game not in {"aviator", "bacbo"}:
        raise HTTPException(status_code=404, detail="Jogo desconhecido")
    limit = max(1, min(limit, 500))
    with closing(connect()) as con:
        rows = con.execute(
            """SELECT result, source, received_at FROM results
               WHERE game = ? ORDER BY id DESC LIMIT ?""",
            (game, limit)
        ).fetchall()
        total = con.execute(
            "SELECT COUNT(*) FROM results WHERE game = ?", (game,)
        ).fetchone()[0]

    values = [row["result"] for row in rows]
    return {
        "game": game,
        "total_saved": total,
        "sample_size": len(values),
        "latest_first": values,
        "frequencies": dict(Counter(values)),
        "last_received_at": rows[0]["received_at"] if rows else None,
        "notice": "Estatística descritiva; não prevê nem garante o próximo resultado."
    }


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return """<!doctype html>
<html lang="pt"><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mendi Bot</title><style>
body{margin:0;background:#080b10;color:#eef2f7;font:16px Arial;padding:18px}
main{max-width:720px;margin:auto}h1{color:#72e0b0}
.card{background:#121923;border:1px solid #263244;border-radius:14px;padding:16px;margin:12px 0}
button{background:#72e0b0;border:0;padding:12px 16px;border-radius:9px;font-weight:bold}
input,select{padding:11px;border-radius:8px;border:1px solid #40506a;background:#080b10;color:white;width:100%;box-sizing:border-box;margin:6px 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;color:#c5d4e8}
</style></head><body><main><h1>Mendi Bot</h1>
<p>Servidor independente — versão inicial de testes.</p>
<div class="card"><b>Estado do servidor</b><pre id="health">A verificar...</pre></div>
<div class="card"><b>Registar resultado de teste</b>
<p>Este formulário testa a API. Ainda não recebe rondas da Kwanza Bet.</p>
<select id="game"><option value="aviator">Aviator</option><option value="bacbo">Bac Bo</option></select>
<input id="result" placeholder="Ex.: 2.45x ou player">
<input id="round" placeholder="ID da ronda (opcional)">
<button onclick="sendResult()">Registar teste</button><pre id="out"></pre></div>
<div class="card"><b>Resumo Aviator</b><pre id="aviator">...</pre></div>
<div class="card"><b>Resumo Bac Bo</b><pre id="bacbo">...</pre></div>
</main><script>
async function load(){
 const h=await fetch('/health');document.getElementById('health').textContent=JSON.stringify(await h.json(),null,2);
 for(const game of ['aviator','bacbo']){
  const r=await fetch('/api/summary/'+game);
  document.getElementById(game).textContent=JSON.stringify(await r.json(),null,2);
 }
}
async function sendResult(){
 const payload={game:document.getElementById('game').value,
 result:document.getElementById('result').value,
 round_id:document.getElementById('round').value||null,source:'manual_test'};
 const response=await fetch('/api/results',{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
 document.getElementById('out').textContent=JSON.stringify(await response.json(),null,2);
 await load();
}
load();
</script></body></html>"""
