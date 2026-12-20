import datetime as dt

import aprobacion

NOW = dt.datetime(2026, 12, 20, 15, 0, tzinfo=dt.timezone.utc)


def fila(**kw):
    base = {"id": "2026-12-P01", "date": "2026-12-20", "time_utc": "13:00",
            "approved": "FALSE", "published": "FALSE", "feedback": "", "hold": "",
            "asset_path": "https://cdn.example/x.mp4", "visual_prompt": "jet"}
    base.update(kw)
    return base


def test_explicit_solo_publica_aprobados():
    assert not aprobacion.autorizado(fila(), "explicit", NOW)
    assert aprobacion.autorizado(fila(approved="TRUE"), "explicit", NOW)


def test_veto_publica_sin_aprobar_salvo_freno():
    assert aprobacion.autorizado(fila(), "veto", NOW)
    assert not aprobacion.autorizado(fila(hold="TRUE"), "veto", NOW)
    assert not aprobacion.autorizado(fila(feedback="cambia el gancho"), "veto", NOW)


def test_veto_reposts_siempre_esperan_approved():
    rep = fila(id="2026-12-R01")
    assert aprobacion.es_repost(rep)
    assert not aprobacion.autorizado(rep, "veto", NOW)
    assert aprobacion.autorizado(fila(id="2026-12-R01", approved="TRUE"), "veto", NOW)
    assert aprobacion.es_repost(fila(visual_prompt="(repost autorizado de @x)"))


def test_veto_no_publica_borradores_viejos():
    viejo = fila(date="2026-11-16")
    assert not aprobacion.autorizado(viejo, "veto", NOW)
    # Pero si lo aprobaste a mano, sale igual.
    assert aprobacion.autorizado(fila(date="2026-11-16", approved="TRUE"), "veto", NOW)


def test_publicado_nunca_vuelve_a_salir():
    assert not aprobacion.autorizado(fila(approved="TRUE", published="TRUE"), "veto", NOW)


def test_proximos_lista_lo_que_sale_y_no_lo_frenado():
    manana = fila(id="2026-12-P02", date="2026-12-21", time_utc="13:00")
    frenado = fila(id="2026-12-P03", date="2026-12-21", time_utc="14:00", hold="TRUE")
    lejos = fila(id="2026-12-P04", date="2026-12-25")
    ids = [r["id"] for r in aprobacion.proximos([manana, frenado, lejos], "veto", NOW)]
    assert ids == ["2026-12-P02"]
    assert aprobacion.proximos([manana], "explicit", NOW) == []


def test_modo_por_cliente():
    assert aprobacion.modo("epic-plane") == "veto"
    assert aprobacion.modo("rossacuore") == "explicit"
    assert aprobacion.modo("tortas-gourmet") == "explicit"
    assert aprobacion.modo("no-existe") == "explicit"


def test_aviso_alerta_si_dos_dias_sin_publicar():
    import aviso_nocturno
    rows = [dict(fila(id="2026-12-P02", date="2026-12-21"), _row=5)]
    asunto, cuerpo = aviso_nocturno.armar(rows, 0, "SHEET", "veto",
                                          NOW - dt.timedelta(days=3), NOW)
    assert asunto.startswith("⚠️") and "3 días" in asunto
    assert "range=R5" in cuerpo
    asunto2, _ = aviso_nocturno.armar(rows, 0, "SHEET", "veto",
                                      NOW - dt.timedelta(hours=10), NOW)
    assert asunto2.startswith("Epic.Plane · próximo post")


def test_hold_frena_aunque_este_aprobado_en_veto():
    assert not aprobacion.autorizado(fila(approved="TRUE", hold="TRUE"), "veto", NOW)
    # hold frena también en explicit, por si un cliente llega a tener la casilla.
    assert not aprobacion.autorizado(fila(approved="TRUE", hold="TRUE"), "explicit", NOW)


def test_hora_acepta_segundos_y_hora_de_un_digito():
    assert aprobacion.hora_programada(fila(time_utc="13:00:00")) == dt.datetime(
        2026, 12, 20, 13, 0, tzinfo=dt.timezone.utc)
    assert aprobacion.hora_programada(fila(time_utc="9:05")) == dt.datetime(
        2026, 12, 20, 9, 5, tzinfo=dt.timezone.utc)
    assert aprobacion.hora_programada(fila(time_utc="tarde")) is None


def test_aviso_no_da_alarma_falsa_si_meta_falla():
    import aviso_nocturno
    rows = [dict(fila(id="2026-12-P02", date="2026-12-21", topic=""), _row=5)]
    asunto, cuerpo = aviso_nocturno.armar(rows, 0, "SHEET", "veto", None, NOW,
                                          error_meta="Invalid OAuth access token")
    assert "no pude revisar Instagram" in asunto and "días sin publicar" not in asunto
    asunto2, cuerpo2 = aviso_nocturno.armar(rows, 0, "SHEET", "veto",
                                            NOW - dt.timedelta(hours=3), NOW)
    assert asunto2.endswith("2026-12-P02")


def test_ultimo_post_distingue_error_de_red(monkeypatch):
    import aviso_nocturno, daily_email
    def boom(*a, **k):
        raise TimeoutError("lento")
    monkeypatch.setattr(daily_email, "g", boom)
    assert aviso_nocturno.ultimo_post("IG", "TOK") == (None, "TimeoutError")
    monkeypatch.setattr(daily_email, "g", lambda *a, **k: {"_error": "token vencido"})
    assert aviso_nocturno.ultimo_post("IG", "TOK") == (None, "token vencido")


class _HojaFalsa:
    """Imita una pestaña de gspread con grilla de 17 columnas."""
    def __init__(self):
        self.col_count = 17
        self.log = []
    def add_cols(self, n):
        self.col_count += n
        self.log.append(("add_cols", n))
    def get_values(self, **k):
        return [["id"], ["2026-11-P01"]]
    def clear(self):
        self.log.append(("clear",))
    def update(self, values, range_name, value_input_option):
        if max(len(r) for r in values) > self.col_count:
            raise RuntimeError("exceeds grid limits")
        self.log.append(("update", len(values)))


def test_calendario_amplia_la_grilla_antes_de_borrar(monkeypatch):
    import sheets
    hoja = _HojaFalsa()
    monkeypatch.setattr(sheets, "get_worksheet", lambda sid=None: (object(), hoja))
    monkeypatch.setattr(sheets, "_apply_formatting", lambda *a: None)
    sheets.write_calendar_to_sheet([{"id": "2026-12-P01", "date": "2026-12-22"}])
    assert hoja.log[0] == ("add_cols", 1)
    assert hoja.log[1] == ("clear",) and hoja.log[2][0] == "update"


def test_post_puntual_no_publica_respaldo(monkeypatch, capsys):
    import publish, sheets, evergreen
    monkeypatch.setattr(sheets, "read_all_posts", lambda sid: ([fila(id="2026-12-P05", date="2030-01-01", _row=3)], 0))
    llamado = []
    monkeypatch.setattr(evergreen, "publicar", lambda *a, **k: llamado.append(a))
    publish.cmd_run_sheet({}, True, "P05", "IG", "TOK", "SHEET", "en",
                          slug="epic-plane", approval_mode="veto")
    assert llamado == []


def test_aviso_sale_aunque_no_pueda_leer_la_hoja():
    import aviso_nocturno
    asunto, cuerpo = aviso_nocturno.armar([], 0, "SHEET", "veto", NOW - dt.timedelta(hours=3),
                                          NOW, error_hoja="APIError: 403")
    assert "no pude leer la hoja" in asunto and "403" in cuerpo


def test_sin_columna_hold_solo_publica_aprobados(monkeypatch, capsys):
    import publish, sheets, evergreen
    def falla(sid):
        raise RuntimeError("sin permiso")
    monkeypatch.setattr(sheets, "ensure_hold_column", falla)
    monkeypatch.setattr(sheets, "read_all_posts", lambda sid: ([dict(fila(), _row=2)], 0))
    monkeypatch.setattr(publish, "asset_vivo", lambda u: True)
    publicados = []
    monkeypatch.setattr(publish, "publish_post", lambda *a, **k: publicados.append(a) or "ID")
    monkeypatch.setattr(sheets, "mark_published", lambda *a, **k: None)
    monkeypatch.setattr(evergreen, "publicar", lambda *a, **k: None)
    publish.cmd_run_sheet({}, False, None, "IG", "TOK", "SHEET", "en",
                          slug="epic-plane", approval_mode="veto")
    assert publicados == []
    assert "solo publica lo aprobado" in capsys.readouterr().out


def test_carrusel_revisa_todas_las_imagenes(monkeypatch):
    import publish, sheets, evergreen
    row = dict(fila(type="carousel", approved="TRUE",
                    asset_path="https://a/1.jpg, https://a/2.jpg https://a/3.jpg"), _row=2)
    monkeypatch.setattr(sheets, "read_all_posts", lambda sid: ([row], 0))
    vistos = []
    monkeypatch.setattr(publish, "asset_vivo", lambda u: vistos.append(u) or not u.endswith("3.jpg"))
    monkeypatch.setattr(evergreen, "publicar", lambda *a, **k: None)
    publish.cmd_run_sheet({}, True, None, "IG", "TOK", "SHEET", "en",
                          slug="epic-plane", approval_mode="veto")
    assert vistos == ["https://a/1.jpg", "https://a/2.jpg", "https://a/3.jpg"]


def test_aviso_cuenta_sin_posts_no_dice_varios_dias():
    import aviso_nocturno
    asunto, cuerpo = aviso_nocturno.armar([], 0, "SHEET", "veto", None, NOW)
    assert "aún no ha publicado" in asunto and "varios" not in asunto
    assert "varios" not in cuerpo and "ningún post publicado" in cuerpo
    asunto2, _ = aviso_nocturno.armar([], 0, "SHEET", "veto", NOW - dt.timedelta(days=4), NOW)
    assert asunto2 == "⚠️ Epic.Plane lleva 4 días sin publicar"


def test_asset_vivo_solo_descarta_si_el_archivo_no_existe(monkeypatch):
    import io, urllib.error, urllib.request
    import publish

    def responde(code):
        def _open(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO())
        return _open

    for code, vivo in [(401, False), (403, False), (404, False), (410, False),
                       (405, True), (500, True), (503, True)]:
        monkeypatch.setattr(urllib.request, "urlopen", responde(code))
        assert publish.asset_vivo("https://cdn.example/x.mp4") is vivo, code


def test_aviso_no_promete_mañana():
    import aviso_nocturno
    rows = [dict(fila(id="2026-12-P03", date="2026-12-21", time_utc="20:00", topic="Alas"), _row=4)]
    asunto, _ = aviso_nocturno.armar(rows, 0, "SHEET", "veto", NOW - dt.timedelta(hours=3), NOW)
    assert "mañana" not in asunto and asunto.endswith("Alas")
