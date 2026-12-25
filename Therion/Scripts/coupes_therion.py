#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
coupes_therion : coupes d'un réseau à partir des données existantes.

1) Coupe projetée de tout le réseau (--sans NOM pour écarter une cavité), silhouettes calculées avec les visées et l'habillage :
     python coupes_therion.py projetee --sql Outputs/Dent.sql --azimut 90 -o SORTIE/projetee
2) Coupe développée automatique d'un itinéraire (plus court chemin entre deux stations, --par impose un passage) :
     python coupes_therion.py itineraire --sql Outputs/Dent.sql --de Pq0 --a G0 --nom Auto_P40-Glaz -o SORTIE/itineraires
3) Coupes développées déjà dessinées dans un .cav TopoCalc'R, accrochées aux visées du projet :
     python coupes_therion.py dessinee "Dent de Crolles 260926.cav" --sql Outputs/Dent.sql -o SORTIE/coupes

Puis, pour les ranger dans les cavités :
     python Scripts/ranger_dessin.py --projetee SORTIE/projetee --itineraires SORTIE/itineraires --coupes SORTIE/coupes

Le .sql vient de « export database -fmt sql » dans Therion.
Une silhouette automatique donne la hauteur et l'encombrement de la galerie, pas un dessin : elle est à reprendre à la main.
Dépendances : numpy, shapely, et topocalcr2therion.py dans le même dossier.
"""
import itertools, random, argparse, collections, heapq, math, os, re, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import topocalcr2therion as T
import shapely
from shapely import STRtree
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import unary_union
U = 20.0            # unités de dessin par mètre


# ----------------------------------------------------------------------------
class Reseau:
    """Stations, visées et habillage lus dans l'export SQL de Therion."""
    def __init__(self, chemin):
        sv, st, sh, srf = {}, {}, [], set()
        for l in open(chemin, encoding="utf8", errors="replace"):
            l = l.strip()
            if l.startswith("insert into SHOT values"):
                v = l[l.index("(") + 1:l.rindex(")")].split(",")
                sh.append((int(v[0]), int(v[1]), int(v[2])))
            elif l.startswith("insert into STATION values"):
                m = re.match(r"insert into STATION values \((\d+), '((?:[^']|'')*)', (\d+), ([-\d.]+), ([-\d.]+), ([-\d.]+)", l)
                st[int(m[1])] = (m[2].replace("''", "'"), int(m[3]), tuple(float(q) for q in m.groups()[3:]))
            elif l.startswith("insert into SURVEY values"):
                m = re.match(r"insert into SURVEY values \((\d+)", l)
                q = re.findall(r"'((?:[^']|'')*)'", l)
                sv[int(m[1])] = q[1].split(".") if len(q) > 1 and q[1] else []
            elif l.startswith("insert into SHOT_FLAG") and "srf" in l:
                srf.add(int(re.search(r"\((\d+)", l)[1]))
        # stations raccordées (equate) : même position, un seul noeud
        self.P, self.nom, self.fam, noeud, vu = [], [], [], {}, {}
        for i, (n, s, p) in st.items():
            if n in (".", "-"):
                continue
            if p not in vu:
                vu[p] = len(self.P)
                self.P.append(p)
                self.nom.append([])
                q = sv.get(s, [])
                self.fam.append(q[-2] if len(q) > 1 else (q or ["reseau"])[0])
            noeud[i] = vu[p]
            q = sv.get(s, [])
            self.nom[vu[p]].append((n, n + ("@" + ".".join(q[:-1]) if len(q) > 1 else "")))
        self.P = np.array(self.P)
        self.hab, self.leg, deja = collections.defaultdict(list), [], set()
        for i, a, b in sh:
            if i in srf or a not in noeud:
                continue
            if b in noeud:
                c = frozenset((noeud[a], noeud[b]))
                if len(c) == 2 and c not in deja:
                    deja.add(c)
                    self.leg.append((noeud[a], noeud[b]))
            elif b in st:
                self.hab[noeud[a]].append(st[b][2])
        self.hab = {k: np.array(v) - self.P[k] for k, v in self.hab.items()}
        self.adj = collections.defaultdict(list)
        for j, (a, b) in enumerate(self.leg):
            self.adj[a].append((b, j))
            self.adj[b].append((a, j))

    def section(self, n, axe):
        """Habillage de la station n utile à une silhouette : ni dans l'axe de la visée, ni démesuré."""
        H = self.hab.get(n)
        if H is None:
            return np.zeros((0, 3))
        l = np.linalg.norm(H, axis=1)
        ok = (l > .05) & (l < min(60, 3 * np.median(l) + 3))
        H, l = H[ok], l[ok]
        a = axe / max(1e-9, np.linalg.norm(axe))
        return H[np.abs(H @ a) < .8 * l] if len(H) else H


def silhouette(points, axe):
    """Enveloppe d'une visée dans le plan de coupe ; un tube de 40 cm si rien n'a été mesuré."""
    g = MultiPoint(points).convex_hull if len(points) > 2 else LineString(points)
    return g.buffer(.2, 4)


def fermer_trous(R):
    R = R.buffer(.25, 4).buffer(-.25, 4)
    P = max(T.polys(R) or [None], key=lambda p: p.area if p else 0)
    return Polygon(P.exterior, [r for r in P.interiors if Polygon(r).area > 3]) if P else None


def paquets(leg, Q, nmax, fam=None):
    """Visées -> paquets connexes de nmax stations au plus, sans visées qui se croisent dans la coupe."""
    adj = collections.defaultdict(list)
    for j, (a, b) in enumerate(leg):
        adj[a].append(j)
        adj[b].append(j)
    S = [LineString([Q[a], Q[b] + 1e-6]) for a, b in leg]
    x, y = STRtree(S).query(S, predicate="crosses")
    cr = collections.defaultdict(set)
    for a, b in zip(x, y):
        if a != b and not set(leg[a]) & set(leg[b]):
            cr[a].add(b)
    g, k, amorces = [-1] * len(leg), 0, collections.deque()
    ordre = iter(range(len(leg)))
    while True:
        s = None
        while amorces and s is None:
            q = amorces.popleft()
            s = q if g[q] < 0 else None
        if s is None:
            s = next((i for i in ordre if g[i] < 0), None)
        if s is None:
            return g, k
        st, inter, file, vus = set(), set(), collections.deque([s]), {s}
        while file:
            i = file.popleft()
            if g[i] >= 0:
                continue
            if i in inter or len(st | set(leg[i])) > nmax or (fam and fam[leg[i][0]] != fam[leg[s][0]]):
                amorces.append(i)
                continue
            g[i] = k
            st |= set(leg[i])
            inter |= cr[i]
            for q in leg[i]:
                for j in adj[q]:
                    if g[j] < 0 and j not in vus:
                        vus.add(j)
                        file.append(j)
        k += 1


def scraps_silhouettes(leg, Q, sil, prof, nmax, fam=None):
    """Assemble les silhouettes en scraps. prof(noeud) : valeur d'autant plus grande que le point est devant."""
    g, k = paquets(leg, Q, nmax, fam)
    par = collections.defaultdict(list)
    for j, q in enumerate(g):
        par[q].append(j)
    S = []
    for q, js in par.items():
        R = fermer_trous(unary_union([sil[j] for j in js]))
        if R is None:
            continue
        st = sorted({n for j in js for n in leg[j]})
        S.append(dict(R=R, st=st, js=js, z=float(np.median([prof(n) for n in st]))))
    return S


def bords(S):
    """Contour de chaque scrap : paroi, ou raccord invisible là où la galerie continue dans un scrap voisin."""
    par = collections.defaultdict(set)
    for i, s in enumerate(S):
        for n in s["st"]:
            par[n].add(i)
    for i, s in enumerate(S):
        v = {j for n in s["st"] for j in par[n]} - {i}
        V = unary_union([S[j]["R"] for j in v]) if v else None
        s["E"] = []
        R = shapely.geometry.polygon.orient(s["R"].simplify(.08), 1)
        for z, ring in enumerate([R.exterior, *R.interiors]):
            P = np.array(ring.segmentize(1.0).coords)
            m = shapely.points((P[1:] + P[:-1]) / 2)
            inv = shapely.contains(V, m) if V is not None and not z else np.zeros(len(m), bool)
            if inv.all() or not inv.any():
                s["E"].append(("wall -subtype invisible" if inv.any() else "wall", z, np.array(ring.coords), True))
                continue
            n = len(inv)
            r = next(q for q in range(n) if inv[q] != inv[q - 1])
            a = 0
            while a < n:
                b = a
                while b < n and inv[(r + b) % n] == inv[(r + a) % n]:
                    b += 1
                p = np.array([P[(r + q) % n] for q in range(a, b + 1)])
                s["E"].append(("wall -subtype invisible" if inv[(r + a) % n] else "wall", z, np.array(LineString(p).simplify(.05).coords), False))
                a = b
    return S


def ecrire(S, Q, pre, proj, nom, titre, textes=()):
    f = lambda v: "%.2f" % (v * U)
    org = np.round(np.mean([Q[n] for s in S for n in s["st"]], axis=0))
    for x, t in textes:
        i = min(range(len(S)), key=lambda i: S[i]["R"].distance(Point(x)))
        S[i].setdefault("T", []).append((x, t))
    o = ["encoding  utf-8", "# %s" % titre, "# Silhouette calculée avec les visées et l'habillage : à reprendre à la main.", ""]
    for i, s in enumerate(sorted(S, key=lambda s: -s["z"])):
        s["nom"] = "%s-%d" % (pre, i + 1)
        o += ["scrap %s -projection %s -scale [0 0 %g 0 0 0 10 0 m]" % (s["nom"], proj, 10 * U), ""]
        o += ['  point %s %s station -name "%s"' % (*map(f, Q[n] - org), nom(n)) for n in s["st"]] + [""]
        for ty, z, P, ferme in s["E"]:
            o.append("  line %s%s%s" % (ty, " -close on" if ferme else "", " -outline in" if z else ""))
            o += ["    %s %s" % (f(x - org[0]), f(y - org[1])) for x, y in P] + ["  endline"]
        for x, t in s.get("T", []):
            o.append('  point %s %s label -scale s -text "%s"' % (*map(f, np.array(x) - org), t.replace('"', "'")))
        o += ["endscrap", ""]
    return "\n".join(o)


def thconfig(source, sel, proj, nom, titre):
    return "\n".join(["encoding utf-8", "source %s" % source, "", "layout coupe", '  doc-title "%s"' % titre, "  cs UTM31" if proj != "extended" else "", "  base-scale 1 500", "  scale 1 1000",
                      "  color map-fg [100 100 80]", "  transparency on", "  opacity 85", "  symbol-hide point station", "  legend off", "  scale-bar 100 m", "endlayout", "",
                      "select %s" % sel, "export map -proj %s -fmt esri -o %s_SIG" % (proj, nom), "export map -proj %s -layout coupe -o %s.pdf" % (proj, nom), ""])


# ----------------------------------------------------------------------------
def projetee(a):
    N = Reseau(a.sql)
    N.leg = [q for q in N.leg if N.fam[q[0]] not in a.sans]
    az = math.radians(a.azimut)
    u, vue = np.array([math.cos(az), -math.sin(az), 0]), np.array([math.sin(az), math.cos(az), 0])     # droite de la coupe, direction du regard
    Q = np.c_[N.P @ u, N.P[:, 2]]
    sil = []
    for x, y in N.leg:
        axe = N.P[y] - N.P[x]
        pts = [Q[x], Q[y]]
        for n in (x, y):
            H = N.section(n, axe)
            if len(H):
                pts += list(Q[n] + np.c_[H @ u, H[:, 2]])
        sil.append(silhouette(np.array(pts), axe))
    S = bords(scraps_silhouettes(N.leg, Q, sil, lambda n: -float(N.P[n] @ vue), a.stations, N.fam))
    proj = "[elevation %g]" % a.azimut
    pre = "CP%g" % a.azimut
    lb = etiquettes(a.cav, N, Q) if a.cav else []
    t = ecrire(S, Q, pre, proj, lambda n: N.nom[n][0][1], "Coupe projetée, regard vers l'azimut %g" % a.azimut, lb)
    d = ["encoding utf-8", "input coupe_%g.th2" % a.azimut, ""] + T.carte("M-Coupe-%g" % a.azimut, S)
    ecrire_fichiers(a.sortie, [("coupe_%g.th2" % a.azimut, t), ("coupe_%g.th" % a.azimut, "\n".join(d))])
    print("Coupe projetée azimut %g : %d visées, %d scraps, %d stations au plus" % (a.azimut, len(N.leg), len(S), max(len(s["st"]) for s in S)))
    if not a.projet:            # ranger_dessin.py range ensuite la coupe dans le projet
        return
    # copie du projet avec l'appel de la coupe
    s = open(a.projet, encoding="utf8", errors="replace").read()
    m, i = re.search(r"^\s*survey\s+(\S+)", s, re.M), s.rfind("endsurvey")
    rac = os.path.splitext(a.projet)[0] + "_coupe_%g" % a.azimut
    rel = os.path.relpath(a.sortie, os.path.dirname(os.path.abspath(a.projet))).replace(os.sep, "/")
    open(rac + ".th", "w", encoding="utf8").write(s[:i].rstrip() + "\n\n# Coupe projetée\ninput %s/coupe_%g.th\n\n" % (rel, a.azimut) + s[i:])
    open(rac + ".thconfig", "w", encoding="utf8").write(thconfig(os.path.basename(rac) + ".th", "M-Coupe-%g@%s" % (a.azimut, m[1]), proj, "Outputs/Coupe_projetee_%g" % a.azimut, "Coupe projetée, azimut %g" % a.azimut))


def etiquettes(chemin, N, Q, tout=False):
    """Noms des entrées et des grands puits, repris des textes du plan TopoCalc'R."""
    cav = T.Cav(chemin)
    idx = collections.defaultdict(list)
    for i, L in enumerate(N.nom):
        for n, _ in L:
            idx[n].append(i)
    R = []
    for c in cav.cav:
        for p, t in c["textes"]:
            t = " ".join(t.split())
            if not tout and not re.search(r"\b(1[3-9]|20)\d\d(,\d)? ?m\b", t) and not (re.search(r"[Pp]uits", t) and re.search(r"\b([3-9]\d|\d{3})\b", t)):
                continue
            if re.fullmatch(r"[-+]?\s*\d+([.,]\d+)?\s*m?", t) or len(t) < (3 if tout else 6):
                continue
            v = c["vis"][int(p["r"][0])]
            for k in (v["t"], v["f"]):
                C = [i for i in idx.get(T.nom_station(cav.st[k]["nom"]), ()) if np.linalg.norm(N.P[i][:2] - cav.X[k][:2]) < 15]
                if C:
                    i, m = C[0], re.search(r"\b(1[3-9]\d\d|20\d\d)(,\d)? ?m\b", t)
                    if m and abs(N.P[i][2] - float(m[1])) > 15:     # nom d'entrée : station proche à la bonne altitude
                        d = np.hypot(*(N.P[:, :2] - N.P[i][:2]).T) + 5 * np.abs(N.P[:, 2] - float(m[1]))
                        i = int(d.argmin()) if d.min() < 120 else None
                    if i is not None:
                        R.append((i, t))
                    break
    return R if tout else [(Q[i] + [0, 3], t) for i, t in R]


# ----------------------------------------------------------------------------
def recuit(cav, L, n0, P, par, ordre, H, dz, F, V, I, plafond=10.0, portee=11, essais=3):
    """Sens des visées par recuit simulé. Chaque trait passant d'une visée à une autre donne une contrainte : le saut entre
    les deux points ne dépend que du sens des visées situées entre elles."""
    X, r = cav.X, P["r"]
    prof = {}
    for x in ordre:
        prof[x] = 0 if not par[x] else prof[par[x][0]] + 1

    def chemin(a, b):
        """visées entre deux stations, avec leur contribution à E(b) - E(a)"""
        o = {}
        while a != b:
            if prof[a] >= prof[b]:
                if not par[a]:
                    return None
                a, i, g = par[a]
                o[i] = -g * H[i]
            else:
                b, i, g = par[b]
                o[i] = g * H[i]
        return o
    G = collections.defaultdict(list)
    for k in I:
        a, b = int(r[k]), int(r[k + 1])
        ch = chemin(int(F[a]), int(F[b]))
        if ch is not None:
            v = tuple(sorted(set(ch) | {a, b}))
            if len(v) <= portee:
                G[v].append((k, a, b, ch))
    tab, bits, inc = [], [], collections.defaultdict(list)
    for v, K in G.items():
        S = np.array(list(itertools.product((-1, 1), repeat=len(v))), float)
        c = np.zeros(len(S))

        def pt(j, q):
            t = np.arctan2(dz[j], S[:, v.index(j)] * max(H[j], 1e-9)) - P["y"][q]
            return P["x"][q] * np.cos(t), X[F[j], 2] + P["x"][q] * np.sin(t)
        for k, a, b, ch in K:
            xa, za = pt(a, k)
            xb, zb = pt(b, k + 1)
            c += np.minimum(np.hypot(S @ np.array([ch.get(i, 0) for i in v]) + xb - xa, zb - za), plafond)
        for j, i in enumerate(v):
            inc[i].append((len(tab), 1 << (len(v) - 1 - j)))
        tab.append(c.tolist())
        bits.append(v)
    var = sorted(inc)
    vois = {i: sorted({j for f, _ in inc[i] for j in bits[f]} - {i}) for i in var}
    best, rnd = (1e18, {}), random.Random(0)
    for _ in range(essais if var else 0):
        etat, sg = [0] * len(tab), {i: rnd.random() < .5 for i in var}
        for i in var:
            if sg[i]:
                for f, b in inc[i]:
                    etat[f] |= b
        n = len(var) * 400
        for it in range(n):
            t = 20 * (1 - it / n) ** 2 + .02
            E = {var[rnd.randrange(len(var))]}
            while rnd.random() < .45 and len(E) < 4:
                q = vois[max(E)]
                if not q:
                    break
                E.add(rnd.choice(q))
            d = {}
            for j in E:
                for f, b in inc[j]:
                    d[f] = d.get(f, 0) ^ b
            e = sum(tab[f][etat[f] ^ b] - tab[f][etat[f]] for f, b in d.items())
            if e <= 0 or rnd.random() < math.exp(-e / t):
                for f, b in d.items():
                    etat[f] ^= b
                for j in E:
                    sg[j] = not sg[j]
        c = sum(q[e] for q, e in zip(tab, etat))
        if c < best[0]:
            best = c, dict(sg)
    return best[1]


def deplier(cav, c, L, tours=6):
    """Retrouve le sens (gauche ou droite) de chaque visée d'une coupe développée. Il n'a pas été identifié dans le .cav :
    on garde le sens qui rend les traits continus. Renvoie les abscisses des stations, l'arbre de visées et la continuité."""
    X, F, V = cav.X, c["F"], c["T"]
    H, dz = np.hypot(*(X[V] - X[F])[:, :2].T), X[V, 2] - X[F, 2]
    P = np.concatenate([a for a, _ in L])
    n0 = np.cumsum([0] + [len(a) for a, _ in L])
    r = P["r"]
    I = np.concatenate([np.arange(u, v - 1) for u, v in zip(n0, n0[1:]) if v - u > 1])
    I = I[r[I] != r[I + 1]]
    util = set(int(q) for q in r)
    adj = collections.defaultdict(list)
    for i, (x, y) in enumerate(zip(F, V)):
        adj[x].append((y, i, 1))
        adj[y].append((x, i, -1))
    par, ordre = {}, []
    for q in sorted({int(F[i]) for i in util}):
        if q in par:
            continue
        par[q] = None
        f = collections.deque([q])
        while f:
            x = f.popleft()
            ordre.append(x)
            for y, i, g in adj[x]:
                if y not in par:
                    par[y] = (x, i, g)
                    f.append(y)
    # élagage : seules restent les visées utiles et celles qui les relient
    garde = set()
    for i in util:
        for x in (int(F[i]), int(V[i])):
            while x not in garde:
                garde.add(x)
                if not par[x]:
                    break
                x = par[x][0]
    ordre = [x for x in ordre if x in garde]
    s = np.ones(len(F))

    def absc():
        E = np.zeros(len(X))
        for y in ordre:
            if par[y]:
                x, i, g = par[y]
                E[y] = E[x] + g * s[i] * H[i]
        return E

    def pts(E):
        th = np.arctan2(dz[r], s[r] * np.maximum(H[r], 1e-9)) - P["y"]
        return np.c_[E[F[r]] + P["x"] * np.cos(th), X[F[r], 2] + P["x"] * np.sin(th)]

    def cout():
        p = pts(absc())
        return np.linalg.norm(p[I] - p[I + 1], axis=1)
    if not len(I):
        return absc(), pts(absc()), n0, par, ordre, s, 0.0, util
    for i, q in recuit(cav, L, n0, P, par, ordre, H, dz, F, V, I).items():
        s[i] = 1 if q else -1
    best = np.minimum(cout(), 15).sum()
    for _ in range(tours):
        ch = False
        for i in sorted(set(int(q) for q in r[np.r_[I, I + 1]])):
            s[i] *= -1
            x = np.minimum(cout(), 15).sum()
            if x < best - 1e-6:
                best, ch = x, True
            else:
                s[i] *= -1
        if not ch:
            break
    E = absc()
    return E, pts(E), n0, par, ordre, s, float(np.median(cout())), util


class Faux:
    pass


def extend(cav, c, sql, N, E, par, ordre, s):
    """Commandes « extend » qui donnent à la coupe développée de Therion la forme de la coupe dessinée.
    Renvoie aussi le nom, dans le projet, de chaque station qui peut accrocher le dessin."""
    acc, fam = T.accroche(cav, c, sql, 12)
    if not fam:
        raise SystemExit("  %s : cavité introuvable dans le projet" % c["nom"])
    nn = {b: i for i, L in enumerate(N.nom) for _, b in L}
    leg = {frozenset(q) for q in N.leg}
    f = "." + fam
    loc = lambda q: q[:-len(f)] if q.endswith(f) else q
    o, place, garde, arbre = [], {}, {}, set()
    for x in ordre:
        if x not in acc or acc[x] not in nn:
            continue
        b = nn[acc[x]]
        if not par[x]:
            o.append("  extend start " + loc(acc[x]))
            place[b], garde[x] = E[x], acc[x]
            continue
        y, i, g = par[x]
        a_ = nn[acc[y]] if y in garde else None
        if a_ is not None and b not in place and frozenset((a_, b)) in leg:
            o.append("  extend %s %s %s" % ("right" if g * s[i] > 0 else "left", loc(acc[y]), loc(acc[x])))
            place[b], garde[x] = E[x], acc[x]
            arbre.add(frozenset((a_, b)))
        elif b in place and abs(place[b] - E[x]) < .6:
            garde[x] = acc[x]
    o.append("  # visées hors de la coupe et bouclages : la développée ne doit pas y passer")
    for q in N.leg:
        if (q[0] in place or q[1] in place) and frozenset(q) not in arbre and N.fam[q[0]] == N.fam[q[1]] == fam:
            u, v = (loc(next(m for _, m in N.nom[z] if m.endswith(f))) for z in q)
            o += ["  extend ignore %s %s" % (u, v), "  extend ignore %s %s" % (v, u)]
    return ["encoding utf-8", "# Sens des visées de la coupe développée dessinée dans TopoCalc'R (%s), déduit du dessin." % cav.nom,
            "# Cavité : " + fam, "centerline"] + o + ["endcenterline", ""], garde


def dessinee(a):
    cav = T.Cav(a.cav)
    sql, N = (T.lire_sql(a.sql), Reseau(a.sql)) if a.sql else (None, None)
    COL = T.couleurs(cav)
    noms = dict(q.split("=", 1) for q in a.nom)
    n = 0
    print("  n°  cavité                    traits  visées  écart médian  scraps")
    for c in cav.cav:
        for L in c["autres"]:
            if len(L) < 5:
                continue
            n += 1
            nom = noms.get(str(n), "%s coupe %d" % (c["nom"], n))
            if not nom:
                continue
            E, P, n0, par, ordre, s, ecart, util = deplier(cav, c, L)
            if ecart > 3.6:
                print("  %2d  %-24s %7d %7d %9.1f m   ce n'est sans doute pas une coupe, laissé de côté" % (n, c["nom"][:24], len(L), len(util), ecart))
                continue
            idn = T.ident(nom)
            # cavité fictive dont le « plan » est la coupe : le même moteur ferme les contours et découpe les scraps
            idx = {x: k for k, x in enumerate(ordre)}
            f = Faux()
            f.st, f.b, f.styles, f.nom = [], b"", cav.styles, cav.nom
            f.X = np.array([[E[x], cav.X[x, 2], 0.0] for x in ordre])
            vis, ref = [], {}
            for x in ordre:
                if par[x]:
                    y, i, g = par[x]
                    ref[i] = len(vis)
                    u = (cav.X[x] - cav.X[y])[:2]
                    k = u / max(1e-9, np.linalg.norm(u)) * g * s[i]
                    hab = []
                    v = c["vis"][i]
                    if v["t"] == x:
                        for az, cl, l, _ in v["hab"]:
                            h, z = l * math.cos(math.radians(cl)), l * math.sin(math.radians(cl))
                            w = h * (math.sin(math.radians(az)) * k[0] + math.cos(math.radians(az)) * k[1])
                            hab.append((math.degrees(math.atan2(w, z)) - .7, 0.0, math.hypot(w, z), ""))
                    vis.append(dict(f=idx[y], t=idx[x], l=v["l"], hab=hab))
            dt = np.dtype([("r", "<i4"), ("x", "<f8"), ("y", "<f8")])
            lig = []
            for (q, st), u, v in zip(L, n0, n0[1:]):
                z = np.zeros(v - u, dt)
                z["x"], z["y"] = P[u:v].T
                z["r"] = [ref.get(int(j), 0) for j in q["r"]]
                # saut de plus de 10 m en changeant de visée : le trait est coupé plutôt que de barrer le dessin
                d_ = np.linalg.norm(np.diff(P[u:v], axis=0), axis=1)
                co = [0] + [k + 1 for k in range(v - u - 1) if d_[k] > 10 and q["r"][k] != q["r"][k + 1]] + [v - u]
                lig += [(z[i:j], st) for i, j in zip(co, co[1:]) if j - i > 1]
            f.plan = lambda q, _: np.c_[q["x"], q["y"]]
            d = dict(vis=vis, F=np.array([v["f"] for v in vis]), T=np.array([v["t"] for v in vis]), lignes=lig, textes=[], nom=nom, COL=COL)
            pris, nm = collections.Counter(), []
            for x in ordre:
                q = T.nom_station(cav.st[x]["nom"])
                pris[q] += 1
                nm.append(q if pris[q] == 1 else "%s_%d" % (q, pris[q]))
            # portée autour des stations, d'après les traits
            W = collections.defaultdict(list)
            for z, _ in lig:
                for q in z:
                    v = vis[q["r"]]
                    for k in (v["f"], v["t"]):
                        W[k].append(math.dist(f.X[k, :2], (q["x"], q["y"])))
            anc = T.largeurs
            T.largeurs = lambda *_: {k: float(np.percentile(q, 50)) for k, q in W.items()}
            ext, stat = extend(cav, c, sql, N, E, par, ordre, s) if a.sql else (None, None)
            t2, S, _ = T.dessiner(f, d, "CD-" + idn, (lambda k: stat.get(ordre[k])) if ext else (lambda k: nm[k]), a.stations, (), "extended")
            T.largeurs = anc
            o = ["encoding utf-8", "# Coupe développée « %s » reprise de %s. Le sens de chaque visée est déduit du dessin." % (nom, cav.nom), 'survey %s -title "%s"' % (idn, nom), "  centerline"]
            rac = [x for x in ordre if not par[x]]
            for x in rac:
                o.append("    fix %s %.2f %.2f %.2f" % (nm[idx[x]], *cav.X[x]))
            o += ["    extend start %s" % nm[idx[x]] for x in rac[:1]] + ["    units length meter", "    units compass clino degree", "    data normal from to length compass clino"]
            cour = None
            for x in ordre:
                if par[x]:
                    y, i, g = par[x]
                    q = "right" if g * s[i] > 0 else "left"
                    if q != cour:
                        o.append("    extend " + q)
                        cour = q
                    w = cav.X[x] - cav.X[y]
                    l = float(np.linalg.norm(w))
                    if l > .005:
                        o.append("    %s %s %.3f %.2f %.2f" % (nm[idx[y]], nm[idx[x]], l, math.degrees(math.atan2(w[0], w[1])) % 360, math.degrees(math.asin(max(-1, min(1, w[2] / l))))))
                    else:
                        o.append("    %s %s 0 0 0" % (nm[idx[y]], nm[idx[x]]))
            o += ["  endcenterline", "", "  input %s.th2" % idn, ""] + T.carte("M-" + idn, S) + ["endsurvey", ""]
            if ext:         # dessin accroché au projet : les visées restent dans leur cavité, on n'écrit que leur sens
                ecrire_fichiers(a.sortie, [(idn + ".th2", t2), (idn + ".extend", "\n".join(ext)), (idn + ".map", "\n".join(T.carte("M-" + idn, S)))])
            else:
                sortie(a, idn, o, t2, nom)
            print("  %2d  %-24s %7d %7d %9.1f m   %d (%s), galerie fermée à %.0f %%" % (n, c["nom"][:24], len(L), len(util), ecart, len(S), idn, 100 * d["couv"]))


# ----------------------------------------------------------------------------
def itineraire(a):
    N = Reseau(a.sql)
    def cherche(n):
        n, _, s = n.partition("@")
        v = [i for i, L in enumerate(N.nom) if any(x == n and (not s or y.split("@", 1)[-1].startswith(s)) for x, y in L)]
        if not v:
            sys.exit("Station inconnue : " + n)
        return max(v, key=lambda i: N.P[i][2]) if len(v) > 1 else v[0]
    pas = [cherche(q) for q in [a.de, *a.par, a.a]]
    ch = [pas[0]]
    for A, B in zip(pas, pas[1:]):
        D, pr, tas = {A: 0}, {}, [(0, A)]
        while tas:
            d, x = heapq.heappop(tas)
            if x == B:
                break
            if d > D[x]:
                continue
            for y, _ in N.adj[x]:
                e = d + float(np.linalg.norm(N.P[x] - N.P[y]))
                if e < D.get(y, 1e18):
                    D[y], pr[y] = e, x
                    heapq.heappush(tas, (e, y))
        if B not in D:
            sys.exit("Pas de chemin topographié entre ces stations")
        r = [B]
        while r[-1] != A:
            r.append(pr[r[-1]])
        ch += r[::-1][1:]
    # développement : chaque visée est dépliée vers la droite
    P = N.P[ch]
    d = np.diff(P, axis=0)
    h = np.hypot(d[:, 0], d[:, 1])
    E = np.r_[0, np.cumsum(h)]
    Q = np.c_[E, P[:, 2]]
    leg = [(i, i + 1) for i in range(len(ch) - 1)]
    sil = []
    for i, _ in leg:
        k = d[i, :2] / h[i] if h[i] > .3 else (np.array([1.0, 0]) if i == 0 else sens)
        sens = k
        pts = [Q[i], Q[i + 1]]
        for q in (i, i + 1):
            H = N.section(ch[q], d[i])
            if len(H):
                pts += list(Q[q] + np.c_[np.clip(H[:, :2] @ k, -6, 6) if h[i] > .5 * abs(d[i, 2]) else H[:, :2] @ k, H[:, 2]])
        sil.append(silhouette(np.array(pts), d[i]))
    S = bords(scraps_silhouettes(leg, Q, sil, lambda n: 0.0, a.stations))
    noms, pris = [], collections.Counter()
    for i in ch:
        n = N.nom[i][0][0]
        pris[n] += 1
        noms.append(n if pris[n] == 1 else "%s_%d" % (n, pris[n]))
    idn = T.ident(a.nom)
    ou = {n: i for i, n in reversed(list(enumerate(ch)))}
    lb = [(Q[ou[i]] + [0, 4], t) for i, t in etiquettes(a.cav, N, None, True) if i in ou] if a.cav else []
    dedup = {}
    for p, t in lb:
        dedup.setdefault(t, p)
    t2 = ecrire(S, Q, "CD-" + idn, "extended", lambda n: noms[n] + "@" + idn, "Coupe développée automatique %s (plus court chemin)" % a.nom, [(p, t) for t, p in dedup.items()]).replace("@" + idn + '"', '"')
    o = ["encoding utf-8", "# Itinéraire %s : visées du plus court chemin, compensées par Therion" % a.nom, 'survey %s -title "%s"' % (idn, a.nom), "  centerline", "    extend start %s" % noms[0],
         "    units length meter", "    units compass clino degree", "    data normal from to length compass clino", "    extend right"]
    for i, j in leg:
        L = float(np.linalg.norm(d[i]))
        o.append("    %s %s %.3f %.2f %.2f" % (noms[i], noms[j], L, math.degrees(math.atan2(d[i, 0], d[i, 1])) % 360, math.degrees(math.asin(max(-1, min(1, d[i, 2] / L))))))
    o[4] = "    fix %s %.2f %.2f %.2f" % (noms[0], *P[0])
    o.insert(5, "    extend start %s" % noms[0])
    o += ["  endcenterline", "", "  input %s.th2" % idn, ""] + T.carte("M-" + idn, S) + ["endsurvey", ""]
    sortie(a, idn, o, t2, a.nom)
    print("%s : %d stations, %.0f m de parcours, %.0f m développés à l'horizontale, dénivelé %.0f m, %d scraps" % (a.nom, len(ch), float(np.linalg.norm(d, axis=1).sum()), E[-1], np.ptp(P[:, 2]), len(S)))


def ecrire_fichiers(rep, F):
    """Un .th2 retouché à la main n'est pas écrasé : la nouvelle version va dans un .nouveau.th2."""
    o = T.Sortie(rep)
    for n, t in F:
        o.ecrire(n, t, protege=n.endswith(".th2"))
    o.fin()
    if o.gardes:
        print("  Fichier retouché à la main, conservé : %s (nouvelle version en .nouveau.th2)" % ", ".join(o.gardes))


def sortie(a, idn, th, th2, titre):
    ecrire_fichiers(a.sortie, [(idn + ".th", "\n".join(th)), (idn + ".th2", th2),
                               (idn + ".thconfig", thconfig(idn + ".th", "M-%s@%s" % (idn, idn), "extended", idn, "Coupe développée " + titre))])


def main():
    p = argparse.ArgumentParser(description="Coupes Therion à partir des données existantes.")
    s = p.add_subparsers(dest="quoi", required=True)
    q = s.add_parser("projetee")
    q.add_argument("--projet", help="fichier .th principal : écrire aussi une copie du projet qui appelle la coupe")
    q.add_argument("--azimut", type=float, default=90, help="direction du regard, en degrés")
    q.add_argument("--sans", action="append", default=[], help="cavité à laisser de côté (répétable)")
    q.set_defaults(f=projetee)
    r = s.add_parser("itineraire")
    r.add_argument("--de", required=True)
    r.add_argument("--a", required=True)
    r.add_argument("--par", action="append", default=[], help="station de passage (répétable)")
    r.add_argument("--nom", required=True)
    r.set_defaults(f=itineraire)
    e = s.add_parser("dessinee")
    e.add_argument("cav")
    e.add_argument("--nom", action="append", default=[], metavar="N=NOM", help="nom du dessin numéro N (voir la liste affichée) ; NOM vide : ne pas le convertir")
    e.add_argument("--sql", help="export SQL du projet : accroche la coupe aux visées du projet au lieu de les recopier")
    e.set_defaults(f=dessinee)
    for z in (q, r):
        z.add_argument("--sql", required=True)
        z.add_argument("--cav", help=".cav TopoCalc'R d'où reprendre les noms de puits et d'entrées")
    for z in (q, r, e):
        z.add_argument("-o", "--sortie", required=True)
        z.add_argument("--stations", type=int, default=40)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
