"""Přehled výsledků testů do výpisu běhu; chyby i do poznámek."""
import glob
import xml.etree.ElementTree as E
for f in sorted(glob.glob("app/build/test-results/*/*.xml")):
    r = E.parse(f).getroot()
    print("TESTY", f.split("/")[3], r.get("name"), r.get("tests"), "chyb", int(r.get("failures")) + int(r.get("errors")))
    for c in r.iter("testcase"):
        for x in c.findall("failure") + c.findall("error"):
            t = [l.strip() for l in (x.text or "").splitlines()]
            s = " ".join([t[0][:300]] + [l for l in t if "cz.marek" in l or "Caused" in l][:7])
            print("  CHYBA", c.get("name"), s)
            print(f"::error title={f.split('/')[3][4:12]} {c.get('name')}::{s[:900]}")
