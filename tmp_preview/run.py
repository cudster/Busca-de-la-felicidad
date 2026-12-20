import json, re, subprocess, time, urllib.parse, urllib.request
from pathlib import Path
UA = "EpicPlanePreview/1.0 (aviation IG project; github actions)"
out = Path("tmp_preview/out"); out.mkdir(parents=True, exist_ok=True)
for f in out.glob("*"): f.unlink()
def get(u, dest=None):
    r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=60)
    b = r.read()
    if dest: Path(dest).write_bytes(b)
    return b
info = {}
for pid, titulos in json.load(open("tmp_preview/candidatas.json")).items():
    if pid.startswith("_"): continue
    for i, t in enumerate(titulos):
        key = f"{pid}_{i}"; v = info[key] = {"title": t}
        try:
            api = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&prop=imageinfo"
                   "&iiprop=url|size|mime|extmetadata&iiurlwidth=1200&titles=" + urllib.parse.quote("File:" + t))
            p = next(iter(json.loads(get(api))["query"]["pages"].values()))
            if "imageinfo" not in p:
                v["error"] = "no existe en Commons"; continue
            ii = p["imageinfo"][0]; em = ii.get("extmetadata", {})
            v.update(w=ii["width"], h=ii["height"], mime=ii["mime"],
                     license=em.get("LicenseShortName", {}).get("value"),
                     desc=re.sub("<[^>]+>", "", em.get("ImageDescription", {}).get("value", ""))[:300],
                     thumb=ii.get("thumburl"))
            time.sleep(3)
            src = out / f".{key}.jpg"
            get(ii["thumburl"], src)
            # Vista completa y el recorte 9:16 central aproximado
            subprocess.run(["ffmpeg","-v","error","-y","-i",str(src),"-vf","scale=640:-2",str(out/f"{key}_full.jpg")], check=True)
            subprocess.run(["ffmpeg","-v","error","-y","-i",str(src),"-vf",
                            "scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,scale=360:640",
                            str(out/f"{key}_crop.jpg")], check=True)
            src.unlink()
            # ¿weserv (lo que usa el script real) puede bajarla?
            crop = ("https://images.weserv.nl/?url=" + urllib.parse.quote(ii["thumburl"].split("?")[0], safe="") +
                    "&w=1620&h=2880&fit=cover&a=attention&output=jpg")
            try:
                get(crop, out / f".{key}_ws.jpg")
                subprocess.run(["ffmpeg","-v","error","-y","-i",str(out/f".{key}_ws.jpg"),"-vf","scale=360:640",str(out/f"{key}_weserv.jpg")], check=True)
                (out / f".{key}_ws.jpg").unlink(); v["weserv"] = "ok"
            except Exception as e:
                v["weserv"] = f"{type(e).__name__}: {e}"
            time.sleep(3)
        except Exception as e:
            v["error"] = f"{type(e).__name__}: {e}"
json.dump(info, open(out / "info.json", "w"), ensure_ascii=False, indent=1)
