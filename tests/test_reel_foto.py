"""La foto elegida a mano manda, y si falla no se reemplaza por una buscada."""
import json
import subprocess
from pathlib import Path

import media
import reel_local


def test_foto_elegida_no_cae_a_busqueda(monkeypatch):
    llamadas = []
    monkeypatch.setattr(media, "commons_file", lambda t, width=2400: None)
    monkeypatch.setattr(media, "commons_photo", lambda *a, **k: llamadas.append(a) or {"url": "x"})
    post = {"id": "2026-12-P01", "topic": "Boeing 767", "foto": "No existe.jpg"}
    assert reel_local.foto_de(post) is None
    assert llamadas == []


def test_foto_elegida_se_usa(monkeypatch):
    monkeypatch.setattr(media, "commons_file", lambda t, width=2400: "https://u/" + t)
    assert reel_local.foto_de({"id": "x-P01", "foto": "A.jpg"}) == "https://u/A.jpg"


def test_calendario_diciembre_tiene_foto_en_cada_post():
    d = json.loads(Path("calendar/2026-12.json").read_text(encoding="utf-8"))
    assert all(p.get("foto") for p in d["posts"])


def _img(tmp_path, w, h):
    f = tmp_path / f"{w}x{h}.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=red:s={w}x{h}", "-frames:v", "1", str(f)], check=True)
    return f


def test_encuadre_horizontal_va_completa_y_vertical_se_recorta(tmp_path):
    assert "overlay" in reel_local.encuadre(_img(tmp_path, 1600, 900))
    assert "overlay" not in reel_local.encuadre(_img(tmp_path, 900, 1600))


def test_gancho_una_linea_por_drawtext(tmp_path, monkeypatch):
    if not reel_local.FUENTE.exists():
        import pytest; pytest.skip("sin fuente DejaVu")
    f = reel_local.filtro_gancho('"We have a small problem. All four engines have stopped."',
                                 tmp_path / ".x.txt")
    archivos = sorted(tmp_path.glob(".x.*.txt"))
    assert f.count("drawtext=") == len(archivos) >= 3
    assert all("\n" not in a.read_text(encoding="utf-8") for a in archivos)


def test_encuadre_sin_medidas_usa_recorte_normal(tmp_path):
    malo = tmp_path / "no_es_imagen.jpg"
    malo.write_text("x")
    assert "overlay" not in reel_local.encuadre(malo)


def test_commons_lento_o_roto_devuelve_none(monkeypatch):
    import io, urllib.request
    def lento(*a, **k):
        raise TimeoutError("read timed out")
    monkeypatch.setattr(urllib.request, "urlopen", lento)
    assert media.commons_file("A.jpg") is None
    assert media.commons_photo("Boeing 747") is None
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"<html>no json"))
    assert media.commons_file("A.jpg") is None
    assert media.commons_photo("Boeing 747") is None
