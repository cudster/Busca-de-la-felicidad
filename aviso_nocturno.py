#!/usr/bin/env python3
"""
aviso_nocturno.py — Correo de la noche: qué sale mañana y cómo frenarlo.

Con el modo "veto" (clients/epic-plane/config.json → "approval": "veto") los posts
salen solos salvo que los frenes. Este correo es el freno: cada noche te dice qué
va a salir en las próximas ~30 horas, con un enlace que abre la hoja justo en la
casilla `hold` de ese post. Si no haces nada, sale.

Además hace de alarma: si la cuenta lleva 2 días o más sin publicar, el asunto
del correo lo dice primero, para que no vuelva a quedar muda sin que te enteres.

Uso:
    python3 aviso_nocturno.py              # envía el correo (Epic.Plane)
    python3 aviso_nocturno.py --dry-run    # lo imprime, no lo envía

Requiere (env o .env): IG_USER_ID, META_PAGE_TOKEN, SHEET_ID, GOOGLE_CREDENTIALS
(o credentials.json), GMAIL_USER, GMAIL_APP_PASSWORD, EMAIL_TO (opcional).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
from zoneinfo import ZoneInfo

import aprobacion
import daily_email

TZ_CL = ZoneInfo("America/Santiago")
HORAS_VENTANA = 30
DIAS_ALERTA = 2


def ultimo_post(ig: str, tok: str) -> tuple[dt.datetime | None, str | None]:
    """(fecha del último post, error). Un error de Meta o de red no es lo mismo
    que 'no publicó': se informa aparte para no dar una alarma falsa."""
    try:
        r = daily_email.g(ig + "/media", {"fields": "timestamp", "limit": "1"}, tok)
    except Exception as e:                       # red caída, timeout, etc.
        return None, f"{type(e).__name__}"
    if r.get("_error"):
        return None, str(r["_error"])[:160]
    data = r.get("data", [])
    if not data:
        return None, None
    return dt.datetime.strptime(data[0]["timestamp"][:19], "%Y-%m-%dT%H:%M:%S").replace(
        tzinfo=dt.timezone.utc), None


def _hora_cl(r: dict) -> str:
    when = aprobacion.hora_programada(r)
    return when.astimezone(TZ_CL).strftime("%a %d/%m %H:%M") if when else "?"


def armar(rows: list[dict], gid: int, sheet_id: str, mode: str,
          ultimo: dt.datetime | None, now: dt.datetime,
          error_meta: str | None = None,
          error_hoja: str | None = None) -> tuple[str, str]:
    """Devuelve (asunto, cuerpo_html). Sin red: se puede probar."""
    import sheets
    salen = aprobacion.proximos(rows, mode, now, HORAS_VENTANA)
    fin = now + dt.timedelta(hours=HORAS_VENTANA)
    esperan = [r for r in rows
               if aprobacion.es_repost(r)
               and not aprobacion._is_true(r.get("approved"))
               and not aprobacion._is_true(r.get("published"))
               and (w := aprobacion.hora_programada(r)) and now < w <= fin]

    dias = None if ultimo is None else (now - ultimo).total_seconds() / 86400
    alerta = error_meta is None and (dias is None or dias >= DIAS_ALERTA)

    if error_hoja:
        asunto = "⚠️ Epic.Plane: no pude leer la hoja de posts"
    elif error_meta:
        asunto = "⚠️ Epic.Plane: no pude revisar Instagram (token o conexión)"
    elif alerta:
        asunto = ("⚠️ Epic.Plane aún no ha publicado nada" if dias is None else
                  f"⚠️ Epic.Plane lleva {int(dias)} días sin publicar")
    elif salen:
        asunto = f"Epic.Plane · próximo post: {salen[0].get('topic') or salen[0].get('id')}"
    else:
        asunto = "Epic.Plane · no hay post programado en las próximas 30 horas (saldrá un respaldo)"

    e = html.escape
    partes = ['<div style="font-family:Arial,sans-serif;max-width:620px">']
    if error_hoja:
        partes.append(
            '<p style="background:#fde2e1;padding:12px;border-radius:8px">'
            '<b>No pude leer la Google Sheet, así que no sé qué sale ahora.</b> '
            f'Revisa las credenciales de Google ({e(error_hoja)}).</p>')
    if error_meta:
        partes.append(
            '<p style="background:#fff4d6;padding:12px;border-radius:8px">'
            '<b>No pude consultar a Instagram cuándo fue el último post.</b> '
            f'Puede ser el token de Meta vencido o un corte de red ({e(error_meta)}).</p>')
    if alerta:
        partes.append(
            '<p style="background:#fde2e1;padding:12px;border-radius:8px">'
            + ('<b>La cuenta aún no tiene ningún post publicado.</b> ' if dias is None
               else f'<b>La cuenta lleva {int(dias)} días sin publicar.</b> ')
            + ('Revisa que haya posts programados con media (columna asset_path con un enlace) '
               'y que el token de Meta siga vigente.</p>'))

    if salen:
        partes.append("<h2>Esto sale solo en las próximas horas</h2>"
                      "<p>Si no haces nada, se publica. Para frenarlo, abre "
                      "<b>Frenar</b> y marca la casilla <code>hold</code>.</p>")
        for r in salen:
            media = str(r.get("asset_path", "")).strip()
            sin_media = not media.startswith("http")
            partes.append(
                '<div style="border:1px solid #ddd;border-radius:8px;padding:12px;margin:10px 0">'
                f'<b>{e(_hora_cl(r))}</b> · {e(str(r.get("type", "")))} · {e(str(r.get("id", "")))}<br>'
                f'<b>{e(str(r.get("topic") or r.get("id", "")))}</b><br>'
                f'<i>{e(str(r.get("hook_en", "")))}</i><br>'
                + ('<span style="color:#c0392b">Sin media enlazada: no saldrá hasta que la '
                   'agregues.</span><br>' if sin_media else
                   f'<a href="{e(media.split(",")[0])}">Ver media</a> · ')
                + f'<a href="{e(sheets.row_link(sheet_id, gid, r["_row"]))}">Frenar</a></div>')
    elif not error_hoja:
        partes.append("<p>No hay posts programados para las próximas horas. "
                      "Si sigue así, sale un post de respaldo atemporal.</p>")

    if esperan:
        partes.append("<h3>Reposts que esperan tu aprobación</h3>"
                      "<p>Usan material de otra persona, así que no salen solos: "
                      "marca <code>approved</code> si están bien.</p><ul>")
        for r in esperan:
            partes.append(f'<li>{e(_hora_cl(r))} · {e(str(r.get("topic", "")))} · '
                          f'<a href="{e(sheets.row_link(sheet_id, gid, r["_row"]))}">Abrir</a></li>')
        partes.append("</ul>")

    partes.append('<p style="color:#999;font-size:12px">Aviso automático de Epic.Plane '
                  f'(modo de aprobación: {e(mode)}).</p></div>')
    return asunto, "".join(partes)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    import sheets
    c = daily_email.cfg()
    sheet_id = sheets._env("SHEET_ID")
    if not (c.get("IG_USER_ID") and c.get("META_PAGE_TOKEN") and sheet_id):
        raise SystemExit("Faltan IG_USER_ID / META_PAGE_TOKEN / SHEET_ID.")
    # Solo Epic.Plane: lee SHEET_ID e IG_USER_ID, que son de esta cuenta.
    mode = aprobacion.modo("epic-plane")
    now = dt.datetime.now(dt.timezone.utc)
    ultimo, error_meta = ultimo_post(c["IG_USER_ID"], c["META_PAGE_TOKEN"])
    try:
        rows, gid = sheets.read_all_posts(sheet_id)
        error_hoja = None
    except Exception as e:                       # credenciales, red, API de Sheets
        rows, gid, error_hoja = [], 0, f"{type(e).__name__}: {e}"[:160]
    asunto, cuerpo = armar(rows, gid, sheet_id, mode, ultimo, now, error_meta, error_hoja)
    if args.dry_run:
        print("ASUNTO:", asunto)
        print(cuerpo)
        return
    daily_email.send(c, asunto, cuerpo)


if __name__ == "__main__":
    main()
