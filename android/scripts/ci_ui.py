"""Pomocník pro test v emulátoru: čte výpis UI (uiautomator dump).
  ci_ui.py texts <ui.xml>            – vypíše všechny texty
  ci_ui.py find <ui.xml> <text>      – vypíše "X Y" středu prvku, jehož text/popis obsahuje <text>
"""
import re
import sys
import xml.etree.ElementTree as ET


def nodes(path):
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return []
    return list(root.iter("node"))


def label(n):
    return (n.get("text") or "").strip() or (n.get("content-desc") or "").strip()


def main():
    cmd, path = sys.argv[1], sys.argv[2]
    ns = nodes(path)
    if cmd == "texts":
        seen = []
        for n in ns:
            t = label(n)
            if t and t not in seen:
                seen.append(t)
        print(" | ".join(seen)[:1500])
    elif cmd == "layout":
        # přehled rozložení: třída, poloha a text prvků (pro ladění testu)
        out = []
        for n in ns:
            c = (n.get("class") or "").split(".")[-1]
            t = label(n)[:18]
            if c in ("View", "TextView", "Button", "ImageView") and not t:
                continue
            out.append(f"{c}{n.get('bounds')}{':' + t if t else ''}")
        print(" ; ".join(out)[:900])
    elif cmd == "video":
        # střed plochy videa (PlayerView / SurfaceView) – funguje na výšku i naležato
        for n in ns:
            c = n.get("class") or ""
            if "SurfaceView" in c or "PlayerView" in c or "TextureView" in c or "VLCVideoLayout" in c or "ViewFactoryHolder" in c:
                m = re.findall(r"\d+", n.get("bounds") or "")
                if len(m) == 4:
                    x1, y1, x2, y2 = map(int, m)
                    print((x1 + x2) // 2, y1 + (y2 - y1) // 3)
                    return
        print("")
    elif cmd == "vbounds":
        for n in ns:
            c = n.get("class") or ""
            if "SurfaceView" in c or "TextureView" in c or "VLCVideoLayout" in c or "ViewFactoryHolder" in c:
                m = re.findall(r"\d+", n.get("bounds") or "")
                if len(m) == 4:
                    print(" ".join(m))
                    return
        print("")
    elif cmd == "id":
        for n in ns:
            m = re.findall(r"\d+", n.get("bounds") or "")
            if (n.get("resource-id") or "").endswith("/" + sys.argv[3]) and len(m) == 4:
                print((int(m[0]) + int(m[2])) // 2, (int(m[1]) + int(m[3])) // 2)
                return
        print("")
    elif cmd == "find":
        want = sys.argv[3].lower()
        # 4. argument „last“ = poslední shoda (např. složka „Filmy“, ne záložka „Filmy“ nahoře)
        cand = [n for n in ns if want in label(n).lower()]
        cand = [n for n in cand if label(n).lower() == want] or cand          # přesná shoda má přednost
        if len(sys.argv) > 4 and sys.argv[4] == "last":
            cand = cand[::-1]
        for n in cand:
            if True:
                m = re.findall(r"\d+", n.get("bounds") or "")
                if len(m) == 4:
                    x1, y1, x2, y2 = map(int, m)
                    print((x1 + x2) // 2, (y1 + y2) // 2)
                    return
        print("")


main()
