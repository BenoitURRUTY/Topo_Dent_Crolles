#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ranger_dessin : range les dessins convertis dans la structure du projet Therion.

À lancer depuis le dossier du projet (celui de Dent-tot.th) :
    python Scripts/ranger_dessin.py --plan DOSSIER --croquis DOSSIER --coupes DOSSIER --projetee DOSSIER --itineraires DOSSIER
Chaque DOSSIER contient la sortie de topocalcr2therion.py ou de coupes_therion.py. On peut n'en donner qu'un.

Résultat, pour une cavité X :
    Data/X/data/X-plan.th2          scraps SP-X-1, SP-X-2...
    Data/X/data/X-coupe.th2         scraps SC-X-1... et X-coupe_extend.th, le sens des visées de la développée
    Data/X/X-maps.th                MP-X-plan-tot et MC-X-coupe-tot
    Data/X/X-tot.th, X.thconfig     les lignes « input » et « select », ajoutées une seule fois
et pour le réseau : Data/Dent-coupe_elevation.th2 et Dent-maps.th.

Un fichier retouché à la main n'est jamais écrasé : la nouvelle version est écrite à côté, en .nouveau.
Aucune bibliothèque à installer.
"""
import argparse, collections, glob, hashlib, json, os, re, sys

ETAT = os.path.join("Scripts", "ranger_dessin.json")
LICENCE = "# Copyright (C) 2026 Benoît Urruty\n# This work is under the Creative Commons Attribution-ShareAlike-NonCommecial License:\n#\t<http://creativecommons.org/licenses/by-nc-sa/4.0/>\n"


def lire(p):
    return open(p, encoding="utf8", newline="").read().replace("\r\n", "\n")


def empreinte(t):
    return hashlib.sha1(t.replace("\r\n", "\n").encode("utf8")).hexdigest()


class Projet:
    def __init__(self):
        self.tot = next(iter(sorted(glob.glob("*-tot.th"), key=len)), None)
        if not self.tot:
            sys.exit("Lance ce script depuis le dossier qui contient le fichier -tot.th du réseau.")
        self.nom = self.tot[:-7]
        self.survey = re.search(r"^\s*survey\s+(\S+)", lire(self.tot), re.M)[1].strip('"')
        self.etat = json.load(open(ETAT, encoding="utf8")) if os.path.exists(ETAT) else {}
        self.h = self.etat.setdefault("fichiers", {})
        self.gardes, self.cav = [], {}
        for t in sorted(glob.glob("Data/*/*-tot.th")):
            d, x = os.path.dirname(t).replace("\\", "/"), lire(t)
            m = re.search(r"^\s*survey\s+(\S+)", x, re.M)
            cfg = [q for q in glob.glob(d + "/*.thconfig") if re.search(r"^\s*source\s+\S+-tot\.th", lire(q), re.M)]
            if not m or not cfg:
                continue
            b = re.search(r"^\s*#?\s*select\s+MP-(\S+?)-plan(?:-tot)?@", lire(cfg[0]), re.M)
            data = next((q for q in ("data", "Data") if q in os.listdir(d)), "Data")
            self.cav[m[1].strip('"')] = dict(dir=d, tot=t, cfg=cfg[0], base=b[1] if b else os.path.basename(t)[:-7], data=data, survey=m[1].strip('"'))

    def ecrire(self, p, t, crlf=False):
        """n'écrase pas un fichier modifié depuis le dernier rangement"""
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        if os.path.exists(p):
            a = empreinte(lire(p))
            if a == empreinte(t):
                self.h[p] = a
                return
            if a != self.h.get(p):      # retouché, ou jamais écrit par ce script
                r, e = os.path.splitext(p)
                p = r + ".nouveau" + e
                self.gardes.append(p)
                open(p, "w", encoding="utf8", newline="\r\n" if crlf else "\n").write(t)
                return
        open(p, "w", encoding="utf8", newline="\r\n" if crlf else "\n").write(t)
        self.h[p] = empreinte(t)

    def ajouter(self, p, bloc, fin="endsurvey"):
        """ajoute dans un fichier existant les lignes qui manquent, avant la dernière ligne « endsurvey »"""
        brut = open(p, encoding="utf8", newline="").read()
        t = brut.replace("\r\n", "\n")
        actif = {re.sub(r"\s+", " ", l.split("#")[0]).strip().lower() for l in t.split("\n")}
        neuf = [l for l in bloc if l.startswith("#") or re.sub(r"\s+", " ", l).strip().lower() not in actif]
        if all(l.startswith("#") for l in neuf):
            return
        i = t.rfind(fin)
        if len(neuf) < len(bloc) and not any(l.startswith("#") and l in t for l in bloc):
            neuf = bloc[:1] + [l for l in neuf if not l.startswith("#")]
        neuf = [l for l in neuf if not (l.startswith("#") and l in t)]
        t = t[:i].rstrip() + "\n\n" + "\n".join(neuf) + "\n\n" + t[i:]
        open(p, "w", encoding="utf8", newline="\r\n" if "\r\n" in brut else "\n").write(t)

    def taire(self, p, connus, actuels, c):
        """met en commentaire l'appel des dessins qui ne servent plus"""
        brut = open(p, encoding="utf8", newline="").read()
        t = brut
        for q in connus:
            r = q[len(c["dir"]) + 1:]
            if q.startswith(c["dir"] + "/") and r not in [z[0] for z in actuels]:
                t = re.sub(r"^input %s" % re.escape(r), "# input " + r, t, flags=re.M)
        if t != brut:
            open(p, "w", encoding="utf8", newline="").write(t)

    def fin(self):
        os.makedirs("Scripts", exist_ok=True)
        json.dump(self.etat, open(ETAT, "w", encoding="utf8"), indent=1, ensure_ascii=False)


# ----------------------------------------------------------------------------
def carte(texte, nom):
    """couches d'une map : listes de scraps séparées par « break »"""
    m = re.search(r"^map %s\s*$(.*?)^endmap" % re.escape(nom), texte, re.M | re.S)
    return [q for q in ([l.strip() for l in c.split("\n") if l.strip()] for c in m[1].split("break")) if q] if m else []


def ecrire_carte(nom, couches, titre=None, suffixe=lambda s: ""):
    o = ["map %s%s" % (nom, ' -title "%s"' % titre if titre else "")]
    for i, c in enumerate(couches):
        o += (["  break"] if i else []) + ["  " + s + suffixe(s) for s in c]
    return o + ["endmap", ""]


def local(texte, survey, source):
    """noms de station vus depuis la cavité : « G1@Seance.Glaz » devient « G1@Seance »"""
    f = "." + survey + '"'
    for n in re.findall(r'station -name ("[^"]*")', texte):
        if not n.endswith(f) and not n.endswith("@" + survey + '"'):
            sys.exit("%s : la station %s n'est pas dans la cavité %s" % (source, n, survey))
    return re.sub(r'(station -name "[^"]*?)[.@]%s"' % re.escape(survey), r'\1"', texte)


def plan(P, rep, source="plan"):
    plans, ordre = collections.defaultdict(dict), []
    vus = {}
    for d in sorted(glob.glob(os.path.join(rep, "*", "")) + [rep]):
        if not os.path.exists(os.path.join(d, "dessin.th")):
            continue
        x = lire(os.path.join(d, "dessin.th"))
        ordre.append(max((carte(x, m) for m in re.findall(r"^map (\S+)", x, re.M)), key=lambda c: sum(map(len, c))))
        for f in sorted(glob.glob(os.path.join(d, "*.th2"))):
            if f.endswith(".nouveau.th2"):
                continue
            t = lire(f)
            s = collections.Counter(re.split(r"[.@]", n)[-1] for n in re.findall(r'station -name "([^"]*)"', t)).most_common(1)
            if not s:
                continue
            if s[0][0] not in P.cav:
                sys.exit("%s : aucune cavité « %s » dans Data" % (f, s[0][0]))
            plans[s[0][0]][os.path.basename(f)[:-4]] = t
    ordre.sort(key=lambda c: -sum(map(len, c)))
    # seuls les dessins de cette source sont remplacés : les croquis TopoDroid restent quand on relance le plan
    pl = P.etat.setdefault("plan", {})
    for sv in list(pl):
        pl[sv] = [q for q in pl[sv] if q[1] != source]
        if not pl[sv]:
            del pl[sv]
    for sv, L in plans.items():
        c = P.cav[sv]
        gros = max(L, key=lambda k: len(re.findall(r"^scrap ", L[k], re.M))) if source == "plan" else None
        for k, t in L.items():
            pre = re.search(r"^scrap (\S+)-\d+ ", t, re.M)[1]
            b = c["base"] if k == gros else k
            for s in re.findall(r"^scrap (\S+) ", t, re.M):
                vus[s] = ("SP-" + b + s[len(pre):], sv)
            t = re.sub(r"(?<![\w-])((?:eau-)?)%s(?=-\d)" % re.escape(pre), r"\1SP-" + b, local(t, sv, k))
            p = "%s/%s/%s-plan.th2" % (c["dir"], c["data"], b)
            P.ecrire(p, t)
            pl.setdefault(sv, []).append(["%s/%s-plan.th2" % (c["data"], b), source])
    P.etat.setdefault("sources", {})[source] = [[list(vus[s]) for s in c] for z in ordre for c in z]


def couches(P):
    s = P.etat.get("sources", {})
    return s.get("plan", []) + s.get("croquis", [])


def coupes(P, rep):
    P.etat.setdefault("coupe", {})
    faites = set()
    for f in sorted(glob.glob(os.path.join(rep, "*.extend"))):
        x, t = lire(f), lire(f[:-7] + ".th2")
        sv = re.search(r"^# Cavité : (\S+)", x, re.M)[1]
        c, k = P.cav[sv], os.path.basename(f)[:-7]
        if sv in faites:
            sys.exit("Deux coupes développées pour %s : une même visée ne peut pas avoir deux sens. N'en garder qu'une." % sv)
        faites.add(sv)
        pre = re.search(r"^scrap (\S+)-\d+ ", t, re.M)[1]
        b = "SC-" + c["base"]
        rn = lambda q: re.sub(r"(?<![\w-])((?:eau-)?)%s(?=-\d)" % re.escape(pre), r"\1" + b, q)
        P.ecrire("%s/%s/%s-coupe.th2" % (c["dir"], c["data"], c["base"]), rn(local(t, sv, k)))
        P.ecrire("%s/%s/%s-coupe_extend.th" % (c["dir"], c["data"], c["base"]), x, True)
        m = rn(lire(f[:-7] + ".map"))
        P.etat["coupe"][sv] = carte(m, re.search(r"^map (\S+)", m, re.M)[1])


def projetee(P, rep):
    f = next(iter(glob.glob(os.path.join(rep, "coupe_*.th2"))))
    t = lire(f)
    pre = re.search(r"^scrap (\S+)-\d+ ", t, re.M)[1]
    rn = lambda q: re.sub(r"(?<![\w-])%s(?=-\d)" % re.escape(pre), "SC-" + P.nom, q)
    P.ecrire("Data/%s-coupe_elevation.th2" % P.nom, rn(t))
    m = rn(lire(f[:-1]))
    P.etat["projetee"] = dict(azimut=float(re.search(r"\[elevation ([\d.]+)\]", t)[1]), couches=carte(m, re.search(r"^map (\S+)", m, re.M)[1]))


def itineraires(P, rep):
    """coupes à cheval sur plusieurs cavités : elles recopient leurs visées, donc un projet à part, non compté dans le réseau"""
    d, S = "Data/Itineraires", P.etat.setdefault("itineraires", {})
    for f in sorted(glob.glob(os.path.join(rep, "*.th"))):
        k = os.path.basename(f)[:-3]
        if not re.match(r"(Auto|Traversee)_", k) or not os.path.exists(f + "2"):
            continue
        n = k.split("_", 1)[1]
        x, t = lire(f), lire(f + "2")
        pre = re.search(r"^scrap (\S+)-\d+ ", t, re.M)[1]
        rn = lambda q: re.sub(r"(?<![\w-])((?:eau-)?)%s(?=-\d)" % re.escape(pre), r"\1SC-" + n, q)
        P.ecrire("%s/Data/%s-coupe.th2" % (d, n), rn(t))
        c = carte(rn(x), re.search(r"^map (\S+)", x, re.M)[1])
        x = re.sub(r"^survey .*$", 'survey %s -title "%s"' % (n, n.replace("_", " ").replace("-", " - ", 1)), x[:x.index("endcenterline")] + "endcenterline\n\n  input %s-coupe.th2\n\nendsurvey\n" % n, flags=re.M)
        P.ecrire("%s/Data/%s.th" % (d, n), re.sub(r"Itinéraire Auto_", "Itinéraire ", x), True)
        S[n] = c
    if not S:
        return
    o = ["encoding  utf-8", "", "# Coupes développées à cheval sur plusieurs cavités. Leurs visées sont recopiées du réseau :", "# ne pas appeler ce fichier depuis %s, elles seraient comptées deux fois." % P.tot, "", 'survey Itineraires -title "Itinéraires"', ""]
    o += ["  input Data/%s.th" % n for n in S]
    P.ecrire(d + "/Itineraires-tot.th", "\n".join(o + ["", "  input Itineraires-maps.th", "", "endsurvey", ""]), True)
    m = ["encoding  utf-8", "", LICENCE]
    for n, c in S.items():
        m += ecrire_carte("MC-%s-coupe-tot" % n, c, n.replace("_", " ").replace("-", " - ", 1), lambda s, n=n: "@" + n)
    P.ecrire(d + "/Itineraires-maps.th", "\n".join(m), True)
    t = ["encoding  utf-8", "", "# 1-SOURCES", "", "source Itineraires-tot.th", "", "# 2-LAYOUT", ""] + mise_en_page("my_layout-coupe", "Dent de Crolles - Itinéraires", 1000) + ["# 3-EXPORTS", "# une coupe à la fois : select, export, unselect", ""]
    for n in S:
        t += ["select MC-%s-coupe-tot@Itineraires" % n, "export map -projection extended -layout my_layout-coupe -o Outputs/%s-coupe.pdf" % n, "unselect MC-%s-coupe-tot@Itineraires" % n, ""]
    P.ecrire(d + "/Itineraires.thconfig", "\n".join(t), True)
    os.makedirs(d + "/Outputs", exist_ok=True)


def mise_en_page(nom, titre, ech):
    return ["layout " + nom, '  doc-title "%s"' % titre, '  doc-author "Benoît Urruty"', "  cs UTM31", "  base-scale 1 500", "  scale 1 %d" % ech, "  # une seule teinte : les galeries du dessus masquent en partie celles du dessous",
            "  color map-fg [100 100 80]", "  transparency on", "  opacity 85", "  symbol-hide point station", "  legend off", "  scale-bar 100 m", "endlayout", ""]


# ----------------------------------------------------------------------------
def cavites(P):
    """-maps.th, -tot.th et .thconfig de chaque cavité dessinée"""
    pl, co = P.etat.get("plan", {}), P.etat.get("coupe", {})
    for sv in sorted(set(pl) | set(co)):
        c = P.cav[sv]
        b, o = c["base"], ["encoding  utf-8", "", LICENCE]
        titre = re.search(r'^\s*survey\s+\S+\s+-title\s+"([^"]*)"', lire(c["tot"]), re.M)
        titre = (titre[1] if titre else b).replace("_", " ")
        bloc = ["## Dessins en plan et en coupe (rangés par Scripts/ranger_dessin.py)"]
        if sv in pl:
            L = [[s for s, v in q if v == sv] for q in couches(P)]
            o += ["# de haut en bas : chaque « break » passe à la couche située dessous"] + ecrire_carte("MP-%s-plan-tot" % b, [q for q in L if q], titre)
            bloc += ["input " + f for f in sorted((q[0] for q in pl[sv]), key=lambda f: not f.endswith("/%s-plan.th2" % b))]
        if sv in co:
            o += ecrire_carte("MC-%s-coupe-tot" % b, co[sv], titre)
            bloc += ["input %s/%s-coupe_extend.th" % (c["data"], b), "input %s/%s-coupe.th2" % (c["data"], b)]
        mp = "%s/%s-maps.th" % (c["dir"], b)
        P.ecrire(mp, "\n".join(o), True)
        P.ajouter(c["tot"], bloc + ["input %s-maps.th" % b])
        brut = open(c["cfg"], encoding="utf8", newline="").read()
        t = brut
        for on, a in ((sv in pl, "MP-%s-plan-tot" % b), (sv in co, "MC-%s-coupe-tot" % b)):
            if on:
                t = re.sub(r"^[ \t]*#[ \t]*select[ \t]+%s@\S+" % re.escape(a), "select %s@%s" % (a, sv), t, flags=re.M)
        if t != brut:
            open(c["cfg"], "w", encoding="utf8", newline="").write(t)


def reseau(P):
    n, pl, pj = P.nom, P.etat.get("plan", {}), P.etat.get("projetee")
    o = ["encoding  utf-8", "", LICENCE]
    bloc = ["##### Dessin (rangé par Scripts/ranger_dessin.py) #####"]
    if pl:
        rang = {}
        for i, c in enumerate(couches(P)):
            for _, sv in c:
                rang.setdefault(sv, []).append(i)
        rang = sorted(rang, key=lambda s: sorted(rang[s])[len(rang[s]) // 2])
        o += ["# Une cavité après l'autre, à la main si besoin : décalage possible avec [x y m] below"]
        o += ecrire_carte("MP-%s-plan-tot" % n, [["MP-%s-plan-tot@%s" % (P.cav[s]["base"], s)] for s in rang], "Dent de Crolles")
        o += ["# Tout le réseau par étages : les cavités sont mélangées pour que chaque galerie passe au-dessus de celles qu'elle surplombe.", "# C'est la carte à prendre pour le plan général."]
        o += ecrire_carte("MP-%s-plan-etages" % n, [[s + "@" + v for s, v in c] for c in couches(P)], "Dent de Crolles")
    if pj:
        o += ["# Coupe projetée, regard vers l'azimut %g" % pj["azimut"]] + ecrire_carte("MC-%s-coupe_elevation-tot" % n, pj["couches"], "Dent de Crolles")
        bloc.append("input Data/%s-coupe_elevation.th2" % n)
    P.ecrire("%s-maps.th" % n, "\n".join(o), True)
    P.ajouter(P.tot, bloc + ["input %s-maps.th" % n])


def main():
    a = argparse.ArgumentParser(description="Range les dessins convertis dans la structure du projet.")
    for q in ("plan", "croquis", "coupes", "projetee", "itineraires"):
        a.add_argument("--" + q, metavar="DOSSIER")
    a.add_argument("--sans-croquis", action="store_true", help="retirer les croquis TopoDroid, une fois ces séances dessinées dans TopoCalc'R")
    a = a.parse_args()
    P = Projet()
    if a.sans_croquis:
        for sv in list(P.etat.get("plan", {})):
            P.etat["plan"][sv] = [q for q in P.etat["plan"][sv] if q[1] != "croquis"]
        P.etat.get("sources", {}).pop("croquis", None)
        for c in P.cav.values():        # les appels des croquis sont mis en commentaire
            P.taire(c["tot"], [q for q in P.h if q.endswith("-plan.th2")], P.etat["plan"].get(c["survey"], []), c)
    for q, f in (("plan", plan), ("croquis", lambda P, r: plan(P, r, "croquis")), ("coupes", coupes), ("projetee", projetee), ("itineraires", itineraires)):
        if getattr(a, q):
            f(P, getattr(a, q))
    cavites(P)
    reseau(P)
    P.fin()
    print("%d cavités en plan (%d scraps), %d en coupe développée." % (len(P.etat.get("plan", {})), sum(map(len, couches(P))), len(P.etat.get("coupe", {}))))
    if P.gardes:
        print("Fichiers retouchés à la main, conservés. Nouvelle version à côté :\n  " + "\n  ".join(P.gardes))


if __name__ == "__main__":
    main()
