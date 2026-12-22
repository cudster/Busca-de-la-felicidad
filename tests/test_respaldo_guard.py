"""El respaldo sale solo si la cuenta no publicó en las últimas 20 horas."""
import datetime as dt

import aviso_nocturno
import publish

NOW = dt.datetime(2026, 12, 22, 17, 0, tzinfo=dt.timezone.utc)


def test_publico_hace_poco(monkeypatch):
    monkeypatch.setattr(aviso_nocturno, "ultimo_post",
                        lambda ig, tok: (NOW - dt.timedelta(hours=5), None))
    assert publish.publico_hace_poco("ig", "tok", NOW)
    monkeypatch.setattr(aviso_nocturno, "ultimo_post",
                        lambda ig, tok: (NOW - dt.timedelta(hours=30), None))
    assert not publish.publico_hace_poco("ig", "tok", NOW)


def test_si_meta_falla_el_respaldo_sigue(monkeypatch):
    monkeypatch.setattr(aviso_nocturno, "ultimo_post", lambda ig, tok: (None, "timeout"))
    assert not publish.publico_hace_poco("ig", "tok", NOW)
    assert not publish.publico_hace_poco(None, None, NOW)


def test_corrida_sin_nada_vencido_no_publica_respaldo_si_ya_hubo_post(monkeypatch):
    import evergreen, sheets
    llamado = []
    monkeypatch.setattr(sheets, "read_all_posts", lambda sid: ([], 0))
    monkeypatch.setattr(evergreen, "publicar", lambda *a, **k: llamado.append(a))
    monkeypatch.setattr(publish, "publico_hace_poco", lambda *a, **k: True)
    publish.cmd_run_sheet({}, dry_run=False, ig_id="ig", token="tok", sheet_id="S",
                          slug="epic-plane", approval_mode="explicit")
    assert llamado == []
    monkeypatch.setattr(publish, "publico_hace_poco", lambda *a, **k: False)
    publish.cmd_run_sheet({}, dry_run=False, ig_id="ig", token="tok", sheet_id="S",
                          slug="epic-plane", approval_mode="explicit")
    assert len(llamado) == 1
