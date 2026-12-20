import json, re, urllib.parse, urllib.request
d = json.load(open("calendar/2099-01.json"))
out = {}
for p in d["posts"]:
    t = p["foto"]
    api = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&prop=imageinfo"
           "&iiprop=extmetadata&titles=" + urllib.parse.quote("File:" + t))
    r = urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": "EpicPlanePreview/1.0"}), timeout=30)
    pg = next(iter(json.load(r)["query"]["pages"].values()))
    em = pg["imageinfo"][0]["extmetadata"]
    g = lambda k: re.sub("<[^>]+>", "", em.get(k, {}).get("value", "")).strip()
    out[p["id"]] = {"foto": t, "artist": g("Artist"), "license": g("LicenseShortName"),
                    "credit": g("Credit")[:120], "desc": g("ImageDescription")[:200]}
json.dump(out, open("tmp_preview/frames/meta.json", "w"), ensure_ascii=False, indent=1)
