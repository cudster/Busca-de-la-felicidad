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
    assert asunto2.startswith("Epic.Plane · mañana sale")
