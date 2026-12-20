import json, re, subprocess, urllib.parse, urllib.request
from pathlib import Path
UA = "EpicPlanePreview/1.0 (aviation IG project)"
out = Path("tmp_preview/out"); out.mkdir(parents=True, exist_ok=True)
info = {}
for pid, titulos in json.load(open("tmp_preview/candidatas.json")).items():
    for i, t in enumerate(titulos):
        key = f"{pid}_{i}"
        api = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&prop=imageinfo"
               "&iiprop=url|size|mime|extmetadata&iiurlwidth=2400&titles=" + urllib.parse.quote("File:" + t))
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": UA}), timeout=30))
            p = next(iter(d["query"]["pages"].values()))
            ii = p["imageinfo"][0]
            em = ii.get("extmetadata", {})
            desc = re.sub("<[^>]+>", "", em.get("ImageDescription", {}).get("value", ""))[:300]
            info[key] = {"title": t, "w": ii["width"], "h": ii["height"], "mime": ii["mime"],
                         "license": em.get("LicenseShortName", {}).get("value"), "desc": desc,
                         "thumb": ii.get("thumburl")}
            src = ii.get("thumburl") or ii["url"]
            crop = ("https://images.weserv.nl/?url=" + urllib.parse.quote(src.split("?")[0], safe="") +
                    "&w=1620&h=2880&fit=cover&a=attention&output=jpg")
            big = out / f".{key}.jpg"
            urllib.request.urlretrieve(crop, big)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(big), "-vf", "scale=360:640", str(out / f"{key}_crop.jpg")], check=True)
            full = out / f".{key}_full.jpg"
            urllib.request.urlretrieve(src.split("?")[0] if ii.get("thumburl") else src, full)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(full), "-vf", "scale=640:-2", str(out / f"{key}_full.jpg")], check=True)
            big.unlink(); full.unlink()
        except Exception as e:
            info[key] = {"title": t, "error": f"{type(e).__name__}: {e}"}
json.dump(info, open(out / "info.json", "w"), ensure_ascii=False, indent=1)
