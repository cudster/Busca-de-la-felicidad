#!/usr/bin/env python3
"""
Epic.Plane — Módulo 2: Publicador automático (Instagram Graph API).

Publica en Instagram usando el flujo oficial de la Graph API:
  1. Crea un "contenedor" de media a partir de una URL pública (imagen/video).
  2. Lo publica (media_publish) en el feed.

⚠️  La Graph API NO sube archivos locales: la imagen/video debe estar en una
    URL pública (http/https). El pipeline que sube los assets a una URL pública
    se construye en la Sesión 3 (Módulo 3).

Modos:
    # Validación segura (crea el contenedor, NO publica — no aparece nada en el feed):
    python3 publish.py --check

    # Post de prueba REAL (sí publica en la cuenta; visible para tus seguidores):
    python3 publish.py --post-test

    # Publicar del calendario los posts aprobados, no publicados y cuya hora ya pasó:
    python3 publish.py --run --month 2026-08
    python3 publish.py --run --month 2026-08 --dry-run   # muestra qué haría, sin publicar

Requisitos en .env (los deja setup_meta.py):
    IG_USER_ID=...
    META_PAGE_TOKEN=...

No usa librerías externas (solo la stdlib de Python).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"
CALENDAR_DIR = ROOT / "calendar"
CONTENT_DIR = ROOT / "content"
GRAPH_VERSION = "v21.0"
BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"

# Imagen pública de prueba (JPEG directo, formato vertical apto para feed).
TEST_IMAGE_URL = "https://picsum.photos/id/1015/1080/1350.jpg"
TEST_CAPTION = "Epic.Plane test ✈️ (post de prueba del sistema — se puede borrar)"


# ---------------------------------------------------------------------------
# .env y llamadas a la Graph API
# ---------------------------------------------------------------------------

def load_env(extra_keys=None) -> dict[str, str]:
    """Carga config desde .env y desde variables de entorno.

    Las variables de entorno tienen prioridad — así funciona tanto en local
    (con .env) como en GitHub Actions (con Secrets inyectados como env vars).
    """
    import os
    env: dict[str, str] = {}
    if ENV_PATH.exists():
        for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip().strip('"').strip("'")
    keys = {"IG_USER_ID", "META_PAGE_TOKEN", "SHEET_ID"} | set(extra_keys or ())
    for key in keys:
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def _request(method: str, path: str, params: dict[str, str]) -> dict:
    url = f"{BASE}/{path}"
    data = urllib.parse.urlencode(params).encode()
    if method == "GET":
        url = url + "?" + data.decode()
        req = urllib.request.Request(url, method="GET")
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(body).get("error", {})
            msg = err.get("message", body)
        except Exception:
            msg = body
        raise RuntimeError(f"Graph API /{path}: {msg}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Sin conexión con la Graph API: {e}") from None


# ---------------------------------------------------------------------------
# Flujos de publicación
# ---------------------------------------------------------------------------

def create_image_container(ig_id, token, image_url, caption, is_child=False) -> str:
    params = {"image_url": image_url, "access_token": token}
    if is_child:
        params["is_carousel_item"] = "true"
    else:
        params["caption"] = caption
    return _request("POST", f"{ig_id}/media", params)["id"]


def create_reel_container(ig_id, token, video_url, caption) -> str:
    return _request("POST", f"{ig_id}/media", {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "access_token": token,
    })["id"]


def create_carousel_container(ig_id, token, child_ids, caption) -> str:
    return _request("POST", f"{ig_id}/media", {
        "media_type": "CAROUSEL",
        "children": ",".join(child_ids),
        "caption": caption,
        "access_token": token,
    })["id"]


def wait_until_ready(container_id, token, timeout_s=180) -> None:
    """Los videos/reels se procesan de forma asíncrona; espera a FINISHED."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        status = _request("GET", container_id, {
            "fields": "status_code", "access_token": token,
        }).get("status_code")
        if status == "FINISHED":
            return
        if status == "ERROR":
            raise RuntimeError("El procesamiento del video falló (status ERROR).")
        print(f"   … procesando media ({status})")
        time.sleep(5)
    raise RuntimeError("Timeout esperando el procesamiento del media.")


def publish_container(ig_id, token, creation_id) -> str:
    return _request("POST", f"{ig_id}/media_publish", {
        "creation_id": creation_id, "access_token": token,
    })["id"]


def publish_post(ig_id, token, post_type, caption, media_url=None, media_urls=None) -> str:
    """Publica un post según su tipo. Devuelve el ID del media publicado."""
    if post_type == "carousel":
        urls = media_urls or ([media_url] if media_url else [])
        if len(urls) < 2:
            raise RuntimeError("Un carrusel necesita al menos 2 URLs (media_urls).")
        children = [create_image_container(ig_id, token, u, "", is_child=True) for u in urls]
        for child in children:
            wait_until_ready(child, token)
        container = create_carousel_container(ig_id, token, children, caption)
    elif post_type == "reel":
        if not media_url:
            raise RuntimeError("Un reel necesita media_url (URL del video).")
        container = create_reel_container(ig_id, token, media_url, caption)
    else:  # image
        if not media_url:
            raise RuntimeError("Una imagen necesita media_url (URL de la imagen).")
        container = create_image_container(ig_id, token, media_url, caption)
    # Espera a que el contenedor esté FINISHED antes de publicar (evita el error
    # "Media ID is not available" cuando el media aún se está procesando).
    wait_until_ready(container, token)
    return publish_container(ig_id, token, container)


def build_caption(post: dict) -> str:
    """Caption en inglés (audiencia US/UK) + hashtags."""
    parts = [post.get("caption_en", "").strip()]
    tags = post.get("hashtags", [])
    if tags:
        parts.append(" ".join(tags))
    return "\n\n".join(p for p in parts if p)


# ---------------------------------------------------------------------------
# Modos de la CLI
# ---------------------------------------------------------------------------

def cmd_check(ig_id: str, token: str) -> None:
    """Crea un contenedor de imagen de prueba SIN publicar (validación segura)."""
    print("→ Validando credenciales creando un contenedor de prueba (no publica)…")
    container = create_image_container(ig_id, token, TEST_IMAGE_URL, TEST_CAPTION)
    print(f"   ✓ Contenedor creado: {container}")
    print("   ✓ Token, IG_USER_ID y descarga de imagen OK. Nada se publicó en el feed.")


def cmd_post_test(ig_id: str, token: str, brand: str) -> None:
    """Publica un post de prueba REAL en la cuenta."""
    print(f"→ Publicando post de prueba REAL en {brand}…")
    media_id = publish_post(ig_id, token, "image", TEST_CAPTION, media_url=TEST_IMAGE_URL)
    print(f"   ✓ Publicado. Media ID: {media_id}")
    print("   Puedes borrarlo desde la app de Instagram cuando quieras.")


def cmd_run(env, month: str, dry_run: bool) -> None:
    """Publica del calendario los posts aprobados, no publicados y ya vencidos."""
    ig_id, token = env["IG_USER_ID"], env["META_PAGE_TOKEN"]
    path = CALENDAR_DIR / f"{month}.json"
    if not path.exists():
        sys.exit(f"No existe {path}.")
    data = json.loads(path.read_text(encoding="utf-8"))
    now = dt.datetime.now(dt.timezone.utc)

    due = []
    for p in data["posts"]:
        if not p.get("approved") or p.get("published"):
            continue
        when = dt.datetime.fromisoformat(f"{p['date']}T{p['time_utc']}:00+00:00")
        if when <= now:
            due.append(p)

    if not due:
        print("No hay posts aprobados, no publicados y ya vencidos. Nada que hacer.")
        return

    print(f"→ {len(due)} post(s) por publicar" + (" (DRY RUN)" if dry_run else "") + ":")
    for p in due:
        url = p.get("media_url") or (p["asset_path"] if str(p.get("asset_path", "")).startswith("http") else None)
        urls = p.get("media_urls")
        print(f"   - {p['id']} [{p['type']}] {p['date']} {p['time_utc']}UTC")
        if dry_run:
            continue
        if not url and not urls:
            print(f"     ⚠️  Sin URL pública (media_url/media_urls). Saltado. "
                  f"El pipeline de assets es la Sesión 3.")
            continue
        try:
            media_id = publish_post(ig_id, token, p["type"], build_caption(p),
                                    media_url=url, media_urls=urls)
            p["published"] = True
            p["published_media_id"] = media_id
            p["published_at"] = now.isoformat()
            print(f"     ✓ Publicado. Media ID: {media_id}")
        except RuntimeError as e:
            print(f"     ⚠️  Error: {e}")

    if not dry_run:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("→ Calendario actualizado (published:true en los que salieron).")


def asset_vivo(url: str, timeout: int = 25) -> bool:
    """¿El media existe de verdad? No basta con que la URL empiece con http.

    Los mp4 del CDN de Higgsfield expiraron y empezaron a dar 403: el publicador
    los daba por buenos, Instagram no podía bajarlos y el post se perdía. Peor:
    como la fila contaba como "publicable", tampoco entraba el plan B.
    """
    import urllib.error
    import urllib.request
    try:
        ua = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": ua})
        return 200 <= urllib.request.urlopen(req, timeout=timeout).status < 400
    except urllib.error.HTTPError as e:
        # Solo 401/403/404/410 confirman que el archivo no está. Un 405 (el CDN no
        # acepta HEAD) o un 5xx pasajero no dicen nada del archivo: se intenta.
        if e.code in (401, 403, 404, 410):
            return False
        print(f"   (no pude verificar el media: HTTP {e.code}; lo intento igual)")
        return True
    except Exception as e:
        # Ante la duda (red caída, HEAD no soportado) se intenta igual, pero
        # se DICE. Un except mudo aquí volvería a esconder el problema.
        print(f"   (no pude verificar el media: {type(e).__name__}; lo intento igual)")
        return True


def build_caption_row(r: dict, language: str = "en") -> str:
    """Caption a partir de una fila de la Google Sheet (hashtags ya es string).
    language='es' publica caption_es (marcas hispanas); 'en' publica caption_en.
    Cae al otro idioma si el principal viene vacío."""
    primary = "caption_es" if language == "es" else "caption_en"
    secondary = "caption_en" if language == "es" else "caption_es"
    text = str(r.get(primary, "")).strip() or str(r.get(secondary, "")).strip()
    parts = [text]
    tags = str(r.get("hashtags", "")).strip()
    if tags:
        parts.append(tags)
    return "\n\n".join(p for p in parts if p)


HORAS_SIN_RESPALDO = 20


def publico_hace_poco(ig_id: str | None, token: str | None, now: dt.datetime,
                      horas: int = HORAS_SIN_RESPALDO) -> bool:
    """¿La cuenta ya publicó en las últimas `horas`? Si no se puede saber
    (Meta o red fallan), responde False y el respaldo sigue como antes."""
    if not ig_id or not token:
        return False
    try:
        import aviso_nocturno
        ultimo, error = aviso_nocturno.ultimo_post(ig_id, token)
    except Exception:
        return False
    if error or ultimo is None:
        return False
    return now - ultimo < dt.timedelta(hours=horas)


def cmd_run_sheet(env, dry_run: bool, only_post: str | None = None,
                  ig_id: str | None = None, token: str | None = None,
                  sheet_id: str | None = None, language: str = "en",
                  slug: str = "epic-plane", approval_mode: str = "explicit") -> None:
    """Publica desde la Google Sheet las filas autorizadas, no publicadas y ya vencidas.
    Autorizada = approved=TRUE (modo explicit) o, en modo veto, no frenada
    (ver aprobacion.py). Con only_post (ej 'P02' o el id completo) publica solo ese post."""
    import aprobacion
    import sheets
    ig_id = ig_id or env.get("IG_USER_ID")
    token = token or env.get("META_PAGE_TOKEN")
    if not sheet_id:
        # Sin esto, sheets.py cae al SHEET_ID de Epic.Plane y publicaría los
        # posts de otro cliente en esta cuenta.
        raise RuntimeError("Falta el ID de la hoja de este cliente; no publico nada.")
    if approval_mode == "veto" and not dry_run:
        try:
            if sheets.ensure_hold_column(sheet_id):
                print("   ✓ Agregué la columna 'hold' (casilla para frenar un post).")
        except Exception as e:
            # Sin la casilla para frenar, no se publica nada que no esté aprobado.
            print(f"   ⚠️  no pude agregar la columna 'hold': {e}. "
                  "Esta corrida solo publica lo aprobado.")
            approval_mode = "explicit"
    rows, _gid = sheets.read_all_posts(sheet_id)
    now = dt.datetime.now(dt.timezone.utc)
    print(f"Modo de aprobación: {approval_mode}")
    if only_post:
        rows = [r for r in rows if str(r.get("id", "")).endswith(only_post.upper())]

    due = []
    for r in rows:
        if aprobacion._is_true(r.get("published")):
            continue
        when = aprobacion.hora_programada(r)
        if when is None:
            # Antes este `continue` era mudo: una fecha ilegible borraba el post
            # del publicador sin dejar rastro (así se perdió octubre completo).
            if aprobacion._is_true(r.get("approved")):
                print(f"   ⚠️  {r.get('id','?')}: fecha/hora ilegible "
                      f"({r.get('date')!r} {r.get('time_utc')!r}). Fila saltada.")
            continue
        if when > now or not aprobacion.autorizado(r, approval_mode, now):
            continue
        asset = str(r.get("asset_path", "")).strip()
        if not asset.startswith("http"):
            # Antes estas filas entraban a `due` y se saltaban recién al publicar:
            # como `due` no quedaba vacío, el respaldo nunca salía y la cuenta
            # quedó muda desde el 29/11 con 3 reels de noviembre sin video.
            print(f"   ⚠️  {r.get('id','?')}: sin URL pública en asset_path. "
                  f"Fila saltada; entra el respaldo si no queda nada más.")
            continue
        if not all(asset_vivo(u) for u in re.split(r"[\s,]+", asset) if u):
            print(f"   ⚠️  {r.get('id','?')}: el media ya no existe (404/403). "
                  f"Fila saltada; entra el respaldo si no queda nada más.")
            continue
        due.append(r)

    if not due and only_post:
        # Con --post se pidió UN post: si no está listo, no se publica un respaldo.
        print(f"El post {only_post} no está autorizado, vencido y con media. No publico nada.")
        return
    if not due:
        # PLAN B: antes esto simplemente volvía y la cuenta quedaba muda ese día.
        # Si no hay nada publicable y vencido, sale un post atemporal de respaldo,
        # pero SOLO del pool del propio cliente: nunca un respaldo de Epic.Plane
        # en la cuenta de otra marca.
        print("No hay filas publicables y ya vencidas en la hoja.")
        try:
            import evergreen
            if not dry_run and publico_hace_poco(ig_id, token, now):
                # La publicación corre varias veces al día (GitHub atrasa el
                # horario): el respaldo es para días sin post, no un segundo post.
                print(f"   (la cuenta publicó hace menos de {HORAS_SIN_RESPALDO} h; hoy no va respaldo)")
            elif (evergreen.DIR / f"{slug}.json").exists():
                evergreen.publicar(slug, ig_id, token, dry_run=dry_run)
            else:
                print(f"   (sin respaldo configurado para '{slug}'; hoy no sale nada)")
        except Exception as e:                      # el respaldo nunca debe romper la corrida
            print(f"   ⚠️  no pude preparar el respaldo: {e}")
        return

    print(f"→ {len(due)} post(s) por publicar desde la hoja" + (" (DRY RUN)" if dry_run else "") + ":")
    for r in due:
        asset = str(r.get("asset_path", "")).strip()
        via = "approved" if aprobacion._is_true(r.get("approved")) else "sin freno (veto)"
        print(f"   - {r['id']} [{r['type']}] {r['date']} {r['time_utc']}UTC · {via}")
        if dry_run:
            continue
        try:
            if r["type"] == "carousel":
                urls = [u for u in re.split(r"[\s,]+", asset) if u]
                media_id = publish_post(ig_id, token, "carousel", build_caption_row(r, language), media_urls=urls)
            else:
                media_id = publish_post(ig_id, token, r["type"], build_caption_row(r, language), media_url=asset)
            sheets.mark_published(r["_row"], now.isoformat(), sheet_id)
            print(f"     ✓ Publicado. Media ID: {media_id}")
        except RuntimeError as e:
            print(f"     ⚠️  Error: {e}")


def load_client(slug: str) -> dict:
    """Lee clients/<slug>/config.json y resuelve los nombres de env de IG/token/hoja
    + el idioma de publicación. Cae a Epic.Plane si el cliente no define algo."""
    path = ROOT / "clients" / slug / "config.json"
    if not path.exists():
        raise RuntimeError(f"No existe clients/{slug}/config.json")
    cfg = json.loads(path.read_text(encoding="utf-8"))
    ig = (cfg.get("channels", {}).get("instagram", {}) or {})
    return {
        "brand": cfg.get("name", slug),
        "ig_env": ig.get("ig_user_id_env", "IG_USER_ID"),
        "token_env": ig.get("token_env", "META_PAGE_TOKEN"),
        "sheet_env": ig.get("sheet_id_env", "SHEET_ID"),
        "language": cfg.get("language", "en"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Publicador de Instagram multi-cliente (Módulo 2).")
    ap.add_argument("--client", default="epic-plane", help="Cliente/slug (clients/<slug>/config.json). Por defecto epic-plane.")
    ap.add_argument("--check", action="store_true", help="Valida credenciales creando un contenedor de prueba (no publica).")
    ap.add_argument("--post-test", action="store_true", help="Publica un post de prueba REAL en la cuenta.")
    ap.add_argument("--sheet", action="store_true", help="Publica leyendo la Google Sheet (autorizado según el modo del cliente, no publicado, vencido).")
    ap.add_argument("--post", help="Con --sheet: publica solo este post (ej P02).")
    ap.add_argument("--run", action="store_true", help="Publica del calendario JSON los posts aprobados y vencidos.")
    ap.add_argument("--month", help="Mes del calendario (YYYY-MM) para --run.")
    ap.add_argument("--dry-run", action="store_true", help="Con --run: muestra qué haría, sin publicar.")
    args = ap.parse_args()

    client = load_client(args.client)
    # trae del entorno (Secrets de Actions o .env) los env específicos del cliente
    env = load_env(extra_keys=(client["ig_env"], client["token_env"], client["sheet_env"]))
    ig_id = env.get(client["ig_env"])
    token = env.get(client["token_env"])
    sheet_id = env.get(client["sheet_env"])
    if args.sheet and not sheet_id:
        sys.exit(f"Falta {client['sheet_env']} para el cliente '{args.client}'. Configúralo en .env/Secrets.")
    if args.run and args.client != "epic-plane":
        sys.exit("--run lee calendar/*.json, que es solo de Epic.Plane. Para otros clientes usa --sheet.")
    for name, val in ((client["ig_env"], ig_id), (client["token_env"], token)):
        if not val:
            sys.exit(f"Falta {name} para el cliente '{args.client}'. Configúralo en .env/Secrets.")
    print(f"Cliente: {client['brand']} · idioma={client['language']} · hoja={client['sheet_env']}")

    try:
        if args.check:
            cmd_check(ig_id, token)
        elif args.post_test:
            cmd_post_test(ig_id, token, client["brand"])
        elif args.sheet:
            import aprobacion
            cmd_run_sheet(env, args.dry_run, args.post, ig_id, token, sheet_id, client["language"],
                          slug=args.client, approval_mode=aprobacion.modo(args.client))
        elif args.run:
            month = args.month or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
            cmd_run(env, month, args.dry_run)
        else:
            ap.print_help()
    except RuntimeError as e:
        sys.exit(f"\n⚠️  {e}\n")


if __name__ == "__main__":
    main()
