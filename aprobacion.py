#!/usr/bin/env python3
"""
aprobacion.py — Reglas de qué fila de la hoja se puede publicar.

Dos modos, por cliente (clients/<slug>/config.json → "approval"):

  - "explicit" (por defecto): sale solo lo que tenga la casilla approved marcada.
    Es lo que usan los clientes que pagan: nada sale sin su sí.

  - "veto": sale todo lo programado SALVO que lo frenes. Pensado para Epic.Plane,
    que es cuenta propia: si nadie mira la hoja, la cuenta igual publica.
    Para frenar un post basta con marcar la casilla `hold` (frena incluso un
    post ya aprobado) o escribir algo en `feedback` (frena los no aprobados). Dos excepciones que SIEMPRE esperan tu approved:
      * los reposts de fotos/videos de terceros (ids que terminan en -R01, -R02…),
        porque publican material de otra persona;
      * los posts atrasados más de VENTANA_VETO_HORAS, para que al activar el modo
        no salgan de golpe borradores viejos que nadie revisó.

Este módulo no toca la hoja ni Instagram: solo decide. Así se puede probar.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent

MODOS = ("explicit", "veto")
# Un post en modo veto sale solo si su hora pasó hace menos que esto.
VENTANA_VETO_HORAS = 48

_REPOST_ID = re.compile(r"-R\d+$", re.IGNORECASE)


def _is_true(v) -> bool:
    return v in (True, "TRUE", "true", "True", 1, "1")


def modo(slug: str) -> str:
    """Modo de aprobación del cliente. Si no está definido, 'explicit'."""
    path = ROOT / "clients" / slug / "config.json"
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return "explicit"
    m = str(cfg.get("approval", "explicit")).strip().lower()
    return m if m in MODOS else "explicit"


def es_repost(row: dict) -> bool:
    """Repost de material de terceros (lo crea repost.py con id ...-R01)."""
    pid = str(row.get("id", "")).strip()
    vp = str(row.get("visual_prompt", "")).strip().lower()
    return bool(_REPOST_ID.search(pid)) or vp.startswith("(repost")


def frenado(row: dict) -> bool:
    """True si lo frenaste: casilla hold marcada o algo escrito en feedback."""
    return _is_true(row.get("hold")) or bool(str(row.get("feedback", "")).strip())


def hora_programada(row: dict) -> dt.datetime | None:
    """Fecha + hora UTC de la fila. Acepta 'HH:MM', 'H:MM' y 'HH:MM:SS'."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*", str(row.get("time_utc", "")))
    if not m:
        return None
    try:
        d = dt.date.fromisoformat(str(row.get("date", "")).strip())
        return dt.datetime(d.year, d.month, d.day, int(m.group(1)), int(m.group(2)),
                           int(m.group(3) or 0), tzinfo=dt.timezone.utc)
    except Exception:
        return None


def autorizado(row: dict, mode: str, now: dt.datetime) -> bool:
    """¿Esta fila tiene permiso para salir? (no mira si tiene media ni si ya venció)."""
    if _is_true(row.get("published")):
        return False
    # En modo veto la casilla hold manda: frena aunque el post esté aprobado.
    if mode == "veto" and _is_true(row.get("hold")):
        return False
    if _is_true(row.get("approved")):
        return True
    if mode != "veto":
        return False
    if es_repost(row) or frenado(row):
        return False
    when = hora_programada(row)
    if when is None:
        return False
    # Solo publica solo lo reciente: un borrador viejo sin revisar no sale.
    return now - when <= dt.timedelta(hours=VENTANA_VETO_HORAS)


def tiene_media_publica(row: dict) -> bool:
    return str(row.get("asset_path", "")).strip().startswith("http")


def proximos(rows: list[dict], mode: str, now: dt.datetime, horas: int = 30) -> list[dict]:
    """Filas que saldrán solas en las próximas `horas` (para el aviso nocturno).
    En modo veto incluye las no frenadas; en explicit, solo las aprobadas."""
    fin = now + dt.timedelta(hours=horas)
    out = []
    for r in rows:
        when = hora_programada(r)
        if when is None or not (now < when <= fin):
            continue
        if _is_true(r.get("published")):
            continue
        # Se evalúa como si ya fuera su hora, para saber si saldrá.
        if autorizado(r, mode, when):
            out.append(r)
    return sorted(out, key=lambda r: hora_programada(r))
