#!/usr/bin/env python3
"""
Epic.Plane — Capa de Google Sheets (aprobación desde el celular).

Módulo compartido entre el generador (escribe el calendario a la hoja) y el
publicador (lee solo las filas aprobadas y marca las publicadas).

Credenciales:
  - En local (dev): archivo  credentials.json  en la raíz.
  - En la nube (GitHub Actions): variable de entorno  GOOGLE_CREDENTIALS  con el
    contenido JSON completo de la cuenta de servicio.
SHEET_ID se lee de la variable de entorno o del .env.

La pestaña se busca por nombre "calendar" sin distinguir mayúsculas.

Requiere: gspread, google-auth  (ver requirements.txt).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Orden EXACTO de columnas en la hoja (sección 2 del setup + preview de media).
HEADERS = [
    "id", "date", "time_utc", "type", "topic", "hook_en", "caption_en",
    "caption_es", "hashtags", "cta", "visual_prompt", "asset_path",
    "approved", "feedback", "published", "published_at", "preview", "hold",
]
# Columnas humanas/de media que NUNCA pisa el generador en un update.
HUMAN_COLS = ("asset_path", "approved", "feedback", "published", "published_at", "preview", "hold")

APPROVED_COL_IDX = HEADERS.index("approved")   # 12 (0-based) -> columna M
PUBLISHED_COL_IDX = HEADERS.index("published")  # 14 (0-based) -> columna O
FEEDBACK_COL_IDX = HEADERS.index("feedback")    # 13
# Casilla "frenar": en modo veto (Epic.Plane) marcarla evita que el post salga.
HOLD_COL_IDX = HEADERS.index("hold")            # 17 (0-based) -> columna R


# ---------------------------------------------------------------------------
# Config / conexión
# ---------------------------------------------------------------------------

def _env(key: str) -> str | None:
    if os.environ.get(key):
        return os.environ[key]
    p = ROOT / ".env"
    if p.exists():
        for raw in p.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                if k.strip() == key:
                    return v.strip().strip('"').strip("'")
    return None


def _credentials():
    from google.oauth2.service_account import Credentials
    raw = os.environ.get("GOOGLE_CREDENTIALS")
    if raw:
        return Credentials.from_service_account_info(json.loads(raw), scopes=SCOPES)
    path = ROOT / "credentials.json"
    if not path.exists():
        raise RuntimeError(
            "No encontré credenciales de Google: ni GOOGLE_CREDENTIALS (env) "
            "ni credentials.json en la raíz."
        )
    return Credentials.from_service_account_file(str(path), scopes=SCOPES)


def _ensure_cols(ws, n: int) -> None:
    """Amplía la pestaña hasta n columnas si tiene menos (no borra nada)."""
    if ws.col_count < n:
        ws.add_cols(n - ws.col_count)


def get_worksheet(sheet_id: str | None = None):
    """Abre la hoja y devuelve la pestaña 'calendar' (case-insensitive).
    sheet_id opcional para multi-cliente; por defecto usa SHEET_ID del entorno."""
    import gspread
    sheet_id = sheet_id or _env("SHEET_ID")
    if not sheet_id:
        raise RuntimeError("Falta SHEET_ID (en env o .env).")
    gc = gspread.authorize(_credentials())
    sh = gc.open_by_key(sheet_id)
    for ws in sh.worksheets():
        if ws.title.lower() == "calendar":
            return sh, ws
    # Si no existe, crea una pestaña 'calendar'.
    ws = sh.add_worksheet(title="calendar", rows=100, cols=len(HEADERS))
    return sh, ws


# ---------------------------------------------------------------------------
# Escritura (generador)
# ---------------------------------------------------------------------------

def _bool_str(v) -> str:
    return "TRUE" if v in (True, "TRUE", "true", 1, "1") else "FALSE"


def _post_to_row(post: dict, existing: dict | None) -> list[str]:
    """Fila para un post. Columnas del generador siempre frescas; las humanas
    se preservan si la fila ya existía; si es nueva, se siembran del post."""
    hashtags = post.get("hashtags", [])
    if isinstance(hashtags, list):
        hashtags = " ".join(hashtags)
    gen = {
        "id": post["id"], "date": post.get("date", ""), "time_utc": post.get("time_utc", ""),
        "type": post.get("type", ""), "topic": post.get("topic", ""),
        "hook_en": post.get("hook_en", ""), "caption_en": post.get("caption_en", ""),
        "caption_es": post.get("caption_es", ""), "hashtags": hashtags,
        "cta": post.get("cta", ""), "visual_prompt": post.get("visual_prompt", ""),
    }
    if existing:  # preservar lo que ya editó Felipe / escribió el publicador/media
        human = {c: existing.get(c, "") for c in HUMAN_COLS}
    else:  # fila nueva: sembrar del post (migra approvals previos del JSON)
        human = {
            "asset_path": post.get("media_url") or post.get("asset_path", ""),
            "approved": _bool_str(post.get("approved")),
            "feedback": "",
            "published": _bool_str(post.get("published")),
            "published_at": post.get("published_at", ""),
            "preview": "",
            "hold": "FALSE",
        }
    row = {**gen, **human}
    return [str(row.get(h, "")) for h in HEADERS]


def write_calendar_to_sheet(posts: list[dict]) -> int:
    """Upsert del calendario a la hoja por id, sin pisar approved/feedback/asset_path/preview.
    Devuelve el número de filas escritas."""
    sh, ws = get_worksheet()
    # Leer con FORMULA para preservar el =IMAGE() de la columna preview.
    existing = ws.get_values(value_render_option="FORMULA")
    by_id: dict[str, dict] = {}
    if existing and existing[0]:
        hdr = existing[0]
        for r in existing[1:]:
            rowd = {hdr[i]: (r[i] if i < len(r) else "") for i in range(len(hdr))}
            by_id[str(rowd.get("id", ""))] = rowd

    # MERGE, no truncar. Antes esto escribía SOLO los posts recibidos y el
    # ws.clear() de abajo borraba los meses anteriores: al subir octubre
    # desaparecieron las filas de septiembre (y sus asset_path públicos), y el
    # publicador dejó de encontrar la fecha de hoy -> la cuenta quedó muda.
    # Ahora las filas cuyo id NO viene en `posts` se conservan tal cual.
    nuevos = {p["id"] for p in posts}
    filas = {p["id"]: _post_to_row(p, by_id.get(p["id"])) for p in posts}
    for pid, rowd in by_id.items():
        if pid and pid not in nuevos:
            filas[pid] = [str(rowd.get(h, "")) for h in HEADERS]

    _i = HEADERS.index("date")
    values = [HEADERS] + [filas[k] for k in sorted(filas, key=lambda k: (filas[k][_i], k))]

    # Ampliar la grilla ANTES de borrar: si la pestaña tiene menos columnas que
    # HEADERS (las hojas viejas se crearon con 17), el update fallaría después
    # del clear() y dejaría la hoja vacía.
    _ensure_cols(ws, len(HEADERS))
    ws.clear()
    # USER_ENTERED para que =IMAGE() y las casillas TRUE/FALSE se interpreten.
    ws.update(values=values, range_name="A1", value_input_option="USER_ENTERED")

    try:
        _apply_formatting(sh, ws, len(values) - 1)
    except Exception as e:  # el formato es cosmético; no debe romper el upsert
        print(f"   (aviso: no pude aplicar formato/casillas: {e})")
    return len(posts)


def batch_set_media(items: list[dict]) -> tuple[int, list[str]]:
    """Escribe asset_path + thumbnail (=IMAGE) para varios posts en una sola llamada.
    items: [{'id', 'asset_path', 'preview_url'}]. Devuelve (n_ok, ids_no_encontrados)."""
    from gspread.utils import rowcol_to_a1
    _, ws = get_worksheet()
    ids = ws.col_values(1)  # columna A (incluye encabezado en fila 1)
    id2row = {v: i + 1 for i, v in enumerate(ids)}
    acol = HEADERS.index("asset_path") + 1
    pcol = HEADERS.index("preview") + 1
    data, missing = [], []
    for it in items:
        row = id2row.get(it["id"])
        if not row:
            missing.append(it["id"])
            continue
        data.append({"range": rowcol_to_a1(row, acol), "values": [[it["asset_path"]]]})
        if it.get("preview_url"):
            # =IMAGE() con URLs externas fue bloqueado por Google; usamos un
            # enlace "ver foto" que se abre con un toque desde el celular.
            formula = f'=HYPERLINK("{it["preview_url"]}","ver foto")'
            data.append({"range": rowcol_to_a1(row, pcol), "values": [[formula]]})
    if data:
        ws.batch_update(data, value_input_option="USER_ENTERED")
    return len(items) - len(missing), missing


def _apply_formatting(sh, ws, n_rows: int) -> None:
    """Casillas de verificación en approved/published, encabezado congelado y
    formato condicional (verde=aprobado, amarillo=feedback sin aprobar)."""
    gid = ws.id
    last = n_rows + 1  # +1 por el encabezado
    green = {"red": 0.72, "green": 0.88, "blue": 0.72}
    yellow = {"red": 1.0, "green": 0.95, "blue": 0.70}
    requests = [
        # Casillas approved (M) y published (O)
        {"setDataValidation": {
            "range": {"sheetId": gid, "startRowIndex": 1, "endRowIndex": last,
                      "startColumnIndex": APPROVED_COL_IDX, "endColumnIndex": APPROVED_COL_IDX + 1},
            "rule": {"condition": {"type": "BOOLEAN"}, "showCustomUi": True}}},
        {"setDataValidation": {
            "range": {"sheetId": gid, "startRowIndex": 1, "endRowIndex": last,
                      "startColumnIndex": PUBLISHED_COL_IDX, "endColumnIndex": PUBLISHED_COL_IDX + 1},
            "rule": {"condition": {"type": "BOOLEAN"}, "showCustomUi": True}}},
        # Casilla hold (R): frenar un post en modo veto
        {"setDataValidation": {
            "range": {"sheetId": gid, "startRowIndex": 1, "endRowIndex": last,
                      "startColumnIndex": HOLD_COL_IDX, "endColumnIndex": HOLD_COL_IDX + 1},
            "rule": {"condition": {"type": "BOOLEAN"}, "showCustomUi": True}}},
        # Encabezado congelado
        {"updateSheetProperties": {
            "properties": {"sheetId": gid, "gridProperties": {"frozenRowCount": 1}},
            "fields": "gridProperties.frozenRowCount"}},
        # Verde si approved = TRUE
        {"addConditionalFormatRule": {"index": 0, "rule": {
            "ranges": [{"sheetId": gid, "startRowIndex": 1, "endRowIndex": last,
                        "startColumnIndex": 0, "endColumnIndex": len(HEADERS)}],
            "booleanRule": {
                "condition": {"type": "CUSTOM_FORMULA",
                              "values": [{"userEnteredValue": "=$M2=TRUE"}]},
                "format": {"backgroundColor": green}}}}},
        # Amarillo si hay feedback y NO está aprobado
        {"addConditionalFormatRule": {"index": 1, "rule": {
            "ranges": [{"sheetId": gid, "startRowIndex": 1, "endRowIndex": last,
                        "startColumnIndex": 0, "endColumnIndex": len(HEADERS)}],
            "booleanRule": {
                "condition": {"type": "CUSTOM_FORMULA",
                              "values": [{"userEnteredValue": '=AND($N2<>"",$M2<>TRUE)'}]},
                "format": {"backgroundColor": yellow}}}}},
        # Ancho de la columna preview (Q) para que se vea la miniatura
        {"updateDimensionProperties": {
            "range": {"sheetId": gid, "dimension": "COLUMNS",
                      "startIndex": HEADERS.index("preview"), "endIndex": HEADERS.index("preview") + 1},
            "properties": {"pixelSize": 170}, "fields": "pixelSize"}},
        # Alto de las filas de datos para que la miniatura sea visible
        {"updateDimensionProperties": {
            "range": {"sheetId": gid, "dimension": "ROWS", "startIndex": 1, "endIndex": last},
            "properties": {"pixelSize": 120}, "fields": "pixelSize"}},
    ]
    sh.batch_update({"requests": requests})


# ---------------------------------------------------------------------------
# Lectura (publicador)
# ---------------------------------------------------------------------------

def _is_true(v) -> bool:
    return v in (True, "TRUE", "true", 1, "1")


def _normalize_date(value) -> str:
    """Devuelve la fecha como 'YYYY-MM-DD'.

    Google Sheets convierte las fechas a NÚMERO DE SERIE (días desde 1899-12-30)
    cuando se escriben con USER_ENTERED. Al leerlas volvían como '46296' y
    `fromisoformat` reventaba en publish.py dentro de un `except: continue`,
    así que octubre entero desaparecía del publicador SIN avisar. Esto lo traduce.
    """
    import datetime as _dt
    v = str(value).strip()
    if not v:
        return ""
    if v.isdigit() and len(v) == 5:                     # serial de Sheets
        return (_dt.date(1899, 12, 30) + _dt.timedelta(days=int(v))).isoformat()
    return v


def _normalize_time(value) -> str:
    """Devuelve la hora como 'HH:MM'. Sheets guarda las horas como FRACCIÓN DE DÍA
    (0.5416666667 = 13:00), y así tampoco las parseaba fromisoformat."""
    v = str(value).strip()
    if not v:
        return ""
    try:
        f = float(v)
    except ValueError:
        return v
    if 0 <= f < 1:
        total = round(f * 24 * 60)
        return f"{total // 60:02d}:{total % 60:02d}"
    return v


def read_approved_posts(sheet_id: str | None = None) -> list[dict]:
    """Filas con approved=TRUE y published=FALSE. Devuelve dicts con la fila +
    su número de fila en la hoja (_row) para poder marcar published después."""
    _, ws = get_worksheet(sheet_id)
    records = ws.get_all_records()
    out = []
    for i, r in enumerate(records, start=2):  # fila 1 = encabezado
        if _is_true(r.get("approved")) and not _is_true(r.get("published")):
            r["date"] = _normalize_date(r.get("date"))
            r["time_utc"] = _normalize_time(r.get("time_utc"))
            r["_row"] = i
            out.append(r)
    return out


def read_all_posts(sheet_id: str | None = None) -> tuple[list[dict], int]:
    """Todas las filas, normalizadas, con su número de fila (_row).
    Devuelve (filas, gid de la pestaña) para armar enlaces directos a una fila."""
    _, ws = get_worksheet(sheet_id)
    out = []
    for i, r in enumerate(ws.get_all_records(), start=2):  # fila 1 = encabezado
        r["date"] = _normalize_date(r.get("date"))
        r["time_utc"] = _normalize_time(r.get("time_utc"))
        r["_row"] = i
        out.append(r)
    return out, ws.id


def ensure_hold_column(sheet_id: str | None = None) -> bool:
    """Agrega la columna 'hold' (casilla para frenar) si la hoja aún no la tiene.
    Devuelve True si la agregó. No toca ninguna otra columna."""
    sh, ws = get_worksheet(sheet_id)
    header = ws.row_values(1)
    if "hold" in header:
        return False
    col = HOLD_COL_IDX + 1
    if len(header) >= col and str(header[col - 1]).strip():
        raise RuntimeError(
            f"La columna {col} de la hoja ya tiene otro encabezado ({header[col - 1]!r}); "
            "no agrego 'hold' para no pisarla.")
    _ensure_cols(ws, col)
    ws.update_cell(1, col, "hold")
    n_rows = max(len(ws.col_values(1)), 2)
    sh.batch_update({"requests": [{"setDataValidation": {
        "range": {"sheetId": ws.id, "startRowIndex": 1, "endRowIndex": n_rows + 200,
                  "startColumnIndex": HOLD_COL_IDX, "endColumnIndex": HOLD_COL_IDX + 1},
        "rule": {"condition": {"type": "BOOLEAN"}, "showCustomUi": True}}}]})
    return True


def row_link(sheet_id: str, gid: int, row_number: int) -> str:
    """Enlace que abre la hoja justo en la casilla hold de esa fila."""
    from gspread.utils import rowcol_to_a1
    a1 = rowcol_to_a1(row_number, HOLD_COL_IDX + 1)
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit#gid={gid}&range={a1}"


def mark_published(row_number: int, published_at: str, sheet_id: str | None = None) -> None:
    """Marca published=TRUE y published_at en una fila (por número de fila)."""
    _, ws = get_worksheet(sheet_id)
    ws.update_cell(row_number, PUBLISHED_COL_IDX + 1, "TRUE")
    ws.update_cell(row_number, HEADERS.index("published_at") + 1, published_at)
