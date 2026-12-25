#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
topocalcr2therion : convertit un fichier TopoCalc'R (.cav) en Therion (.th / .th2).

Deux usages :

1) Projet Therion autonome (visées, habillage, raccords et dessin en plan) :
     python topocalcr2therion.py "Dent de Crolles 260926.cav" -o sortie

2) Dessin seul, accroché aux stations d'un projet Therion existant :
     python topocalcr2therion.py "Dent de Crolles 260926.cav" -o SORTIE/plan ^
            --projet Dent-tot.th --sql Outputs/Dent.sql --dessin-seul
     python Scripts/ranger_dessin.py --plan SORTIE/plan      (range le dessin dans les cavités)
   (le .sql est celui que produit « export database -fmt sql » dans le thconfig)

Le format .cav n'est pas documenté : il a été déduit de fichiers TopoCalc'R 3.06
(formats 508 et 511). Les formats plus anciens sont refusés.
Le script contrôle ce qu'il lit et signale ce qu'il ne comprend pas. Un .th2 retouché
à la main n'est jamais écrasé : la nouvelle version est écrite à côté, en « .nouveau.th2 ».

Dépendances : numpy et shapely (pip install numpy shapely).
"""
import argparse, bisect, collections, hashlib, json, math, os, re, struct, sys, unicodedata
import numpy as np
try:
    import shapely
    from shapely import STRtree
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import polygonize, unary_union
except ImportError:
    sys.exit("Il manque shapely : pip install shapely")

VERSION = "2.1"
ECHELLE = 20.0            # unités de dessin par mètre dans les .th2
# point de dessin : (type), visée, distance, angle ; le type n'existe pas avant la version 511
PT = {24: np.dtype([("t", "<i4"), ("r", "<i4"), ("x", "<f8"), ("y", "<f8")]), 20: np.dtype([("r", "<i4"), ("x", "<f8"), ("y", "<f8")])}


class FormatError(Exception):
    pass


# ----------------------------------------------------------------------------
# Lecture du .cav
# ----------------------------------------------------------------------------
class Cav:
    def __init__(self, chemin):
        self.b = open(chemin, "rb").read()
        self.nom = os.path.basename(chemin)
        m = re.search(rb"Version(\d{3})", self.b[:80])
        self.format = int(m[1]) if m else 0
        if not m:
            raise FormatError("ce n'est pas un fichier TopoCalc'R")
        if self.format < 500:
            raise FormatError("ancien format (Version%d). Ouvre-le et réenregistre-le avec TopoCalc'R 3.06" % self.format)
        self.tp = 24 if self.format >= 511 else 20      # vérifié sur 508 et 511
        self._stations()
        self._cavites()
        self._styles()
        self._dessins()

    def i4(self, o):
        return struct.unpack_from("<i", self.b, o)[0]

    def txt(self, o, n):
        return self.b[o:o + n].decode("cp1252", "replace")

    # --- stations -----------------------------------------------------------
    def _lire_station(self, o):
        """Station dont l'enregistrement commence à la position o, ou None."""
        b = self.b
        if o < 0 or o + 100 > len(b):
            return None
        k, p1, lien, n = self.i4(o), self.i4(o + 4), self.i4(o + 8), self.i4(o + 81)
        if not (0 <= k < 10 ** 7 and -1 <= p1 < 10 ** 7 and -1 <= lien < 10 ** 7 and 0 < n < 80):
            return None
        nom = b[o + 85:o + 85 + n]
        if len(nom) < n or any(c < 32 for c in nom):
            return None
        v = struct.unpack_from("<8d", b, o + 12)
        if not all(math.isfinite(q) and (q == 0 or 1e-12 < abs(q) < 1e8) for q in v) or abs(v[2]) > 9000:
            return None
        e = o + 85 + n
        c = self.i4(e + 4) if e + 8 <= len(b) else 0
        com = ""
        if 0 <= c < 5000:
            com = self.txt(e + 8, c)
            e += 8 + c
        return dict(k=k, nom=nom.decode("cp1252", "replace").strip(), lien=lien, x=v[0], y=v[1], z=v[2], d=v[3], com=" ".join(com.split()), deb=o, fin=e)

    def _stations(self):
        # chaque nom de station est précédé de 00 FF FF FF FF (plus rarement 00 00 00 00 00) et de sa longueur
        b, S, fin = self.b, {}, 0
        for m in re.finditer(rb"(?=\x00(?:\xff\xff\xff\xff|\x00\x00\x00\x00)[\x01-\x50]\x00\x00\x00[\x20-\xff])", b):
            o = m.start() - 76
            if o < fin:
                continue
            if S and o - fin > 200000:
                break
            s = self._lire_station(o)
            if s and s["k"] not in S:
                S[s["k"]] = s
                fin = s["fin"]
        n = 0
        while n in S:
            n += 1
        if n < 2:
            raise FormatError("aucune station trouvée")
        if n < len(S):
            print("  ATTENTION : %d stations lues, %d ignorées (numérotation interrompue)" % (n, len(S) - n))
        self.st = [S[i] for i in range(n)]
        self.fin_stations = max(s["fin"] for s in self.st)
        self.X = np.array([[s["x"], s["y"], s["z"]] for s in self.st])
        self.gal = [m.start() for m in re.finditer(rb"Galerie", b[:self.fin_stations])]
        # point de coordonnées connues : distance à l'entrée nulle et pas de gauche/droite/haut/bas
        self.fixes = [i for i, s in enumerate(self.st) if s["d"] == 0 and not any(struct.unpack_from("<4d", b, s["deb"] + 44))]
        for s in self.st:
            if not s["lien"] < n:
                s["lien"] = -1

    def galerie(self, i):
        return bisect.bisect(self.gal, self.st[i]["deb"])

    # --- visées -------------------------------------------------------------
    def _visee(self, o):
        b, n = self.b, len(self.st)
        if o + 90 > len(b):
            raise FormatError
        f, t = self.i4(o), self.i4(o + 4)
        if not (0 <= f < n and 0 <= t < n):
            raise FormatError
        az, cl, l = struct.unpack_from("<3d", b, o + 13)
        if not (0 <= az <= 400 and -100 <= cl <= 100 and 0 <= l < 2000):
            raise FormatError
        ns = self.i4(o + 74)
        if not 0 <= ns < 5000:
            raise FormatError
        q, H = o + 78, []
        for _ in range(ns):
            if q + 72 > len(b):
                raise FormatError
            a = struct.unpack_from("<3d", b, q + 5)
            c = self.i4(q + 66)
            if not (0 <= c < 5000 and -1e-6 <= a[0] <= 400.001 and abs(a[1]) <= 100.001 and 0 <= a[2] < 5000):
                raise FormatError
            H.append(a + (" ".join(self.txt(q + 70, c).split()),))
            q += 70 + c + 8
        return dict(f=f, t=t, az=az, cl=cl, l=l, hab=H), q

    def _cavites(self):
        b, n = self.b, len(self.st)
        o, C = self.fin_stations, []
        vide, dernier = 0, o
        while o < len(b) - 90:
            N = self.i4(o)
            ok = False
            if 0 < N <= n * 3 and 0 <= self.i4(o + 4) < n and 0 <= self.i4(o + 8) < n and self.i4(o + 4) != self.i4(o + 8):
                try:
                    p, V = o + 4, []
                    for _ in range(N):
                        v, p = self._visee(p)
                        V.append(v)
                    # contrôle : longueur mesurée ~ distance entre stations
                    bon = sum(abs(np.linalg.norm(self.X[v["f"]] - self.X[v["t"]]) - v["l"]) < max(3, .3 * v["l"]) for v in V)
                    if bon >= .7 * N and (N > 1 or V[0]["l"] > 0):
                        C.append(dict(vis=V, deb=o))
                        o = dernier = p
                        ok = True
                except (FormatError, struct.error):
                    pass
            if not ok:
                o += 1
                if o - dernier > 400000 and C:
                    break
        if not C:
            raise FormatError("aucune visée trouvée")
        # nom de la cavité : chaîne placée avant sa première station de galerie
        for c in C:
            ids = sorted({v["t"] for v in c["vis"]} | {v["f"] for v in c["vis"]})
            hors = [i for i in ids if i not in self.fixes] or ids
            i0 = min(hors)
            z = self.st[i0]["deb"]
            a = max([s["fin"] for s in self.st if s["fin"] <= z] or [0])
            # le nom est une chaîne précédée de l'entier 1
            c["nom"] = None
            for q in range(a, z - 8):
                m = self.i4(q)
                if 0 < m < 60 and self.i4(q - 4) == 1 and q + 4 + m <= z:
                    s = b[q + 4:q + 4 + m]
                    if all(ch >= 32 for ch in s) and re.search(rb"[A-Za-z0-9]", s) and not s.startswith(b"Galerie"):
                        c["nom"] = s.decode("cp1252", "replace").strip()
                        break
        m = re.search(rb"Version\d+([\x01-\x3c])\0\0\0", b[:200])
        if m and not C[0]["nom"]:
            C[0]["nom"] = self.txt(m.end(), m[1][0]).strip()
        for c in C:
            c["nom"] = c["nom"] or self.st[c["vis"][0]["f"]]["nom"]
        self.cav = C
        self.fin_visees = dernier
        for c in C:
            c["F"] = np.array([v["f"] for v in c["vis"]])
            c["T"] = np.array([v["t"] for v in c["vis"]])
            v = self.X[c["T"], :2] - self.X[c["F"], :2]
            c["A"] = np.arctan2(v[:, 1], v[:, 0])

    # --- styles de trait ----------------------------------------------------
    def _styles(self):
        b, L = self.b, []
        fin = self.st[0]["deb"] + 200000
        o = b.find(b"\x05\0\0\0Paroi\xff\xff\xff\xff", 0, fin)
        if o > 4:
            N = self.i4(o - 4)
            while len(L) < N:
                n = self.i4(o)
                if not 0 < n < 80:
                    break
                L.append(self.txt(o + 4, n))
                q, o = o + 8 + n, None
                for d in range(20, 60):
                    m = self.i4(q + d)
                    if 0 < m < 60 and b[q + d + 4 + m:q + d + 8 + m] == b"\xff\xff\xff\xff" and all(c >= 32 for c in b[q + d + 4:q + d + 4 + m]):
                        o = q + d
                        break
                if o is None:
                    break
        self.styles = L

    # --- dessins ------------------------------------------------------------
    def _ligne(self, o, rmax):
        b = self.b
        c = self.i4(o)
        e = o + 4 + self.tp * c
        if not 0 < c < 50000 or e + 18 > len(b):
            raise FormatError
        a = np.frombuffer(b, PT[self.tp], c, o + 4)
        if a["r"].min() < 0 or a["r"].max() >= rmax:
            raise FormatError
        if not (np.isfinite(a["x"]).all() and np.isfinite(a["y"]).all()) or np.abs(a["x"]).max() > 1e5 or np.abs(a["y"]).max() > 100:
            raise FormatError
        if self.tp == 24:
            if a["t"].min() < 0 or a["t"].max() > 50 or self.i4(e) != 0:
                raise FormatError
            e += 4
        s = self.i4(e)
        if not 0 <= s < 1000:
            raise FormatError
        return (a, s), e + 14

    def plan(self, a, c):
        """Points d'une ligne -> coordonnées. Chaque point est repéré par (distance, angle)
        depuis la station de départ de sa visée, l'angle étant compté depuis la visée."""
        r = a["r"]
        t = c["A"][r] - a["y"]
        return self.X[c["F"][r], :2] + np.c_[a["x"] * np.cos(t), a["x"] * np.sin(t)]

    def _saut(self, L, c):
        J = [np.linalg.norm(np.diff(self.plan(a, c), axis=0), axis=1) for a, _ in L if len(a) > 1]
        return float(np.percentile(np.concatenate(J), 85)) if J else 9e9

    def _dessins(self):
        b, n = self.b, len(self.st)
        rmax = max(len(c["vis"]) for c in self.cav)
        o, blocs, k = self.fin_visees, [], 0
        nz = np.frombuffer(b, "u1")
        while o < len(b) - 60:
            N = self.i4(o)
            if 0 < N < 200000 and 0 < self.i4(o + 4) < 50000:
                try:
                    p, L = o + 4, []
                    for _ in range(N):
                        l, p = self._ligne(p, rmax)
                        L.append(l)
                    if sum(len(a) for a, _ in L) >= 2 * N:
                        blocs.append(dict(L=L, deb=o, fin=p))
                        o = p
                        continue
                except (FormatError, struct.error):
                    pass
            o += 1
        # les blocs suivent l'ordre des cavités ; pour chaque cavité, le plan est le bloc le plus continu
        m, K = len(self.cav), []
        for bl in blocs:
            rm = max(int(a["r"].max()) for a, _ in bl["L"])
            K.append([self._saut(bl["L"], c) if rm < len(c["vis"]) else 9e9 for c in self.cav])
        # affectation croissante (programmation dynamique) minimisant le saut
        for c in self.cav:
            c["lignes"], c["textes"], c["autres"] = [], [], []
        if blocs:
            q = np.minimum(np.array(K), 60.0)
            poids = np.array([math.log(1 + sum(len(a) for a, _ in bl["L"])) for bl in blocs])
            D = q * poids[:, None]
            # une cavité sans bloc coûte un peu, un même indice peut prendre plusieurs blocs
            nb = len(blocs)
            T = np.full((nb, m), np.inf)
            pr = np.zeros((nb, m), int)
            T[0] = D[0] + 2.0 * np.arange(m)
            for i in range(1, nb):
                for j in range(m):
                    cand = [T[i - 1, h] + (0 if h == j else 2.0 * (j - h - 1)) + (4.0 if h == j else 0) for h in range(j + 1)]
                    h = int(np.argmin(cand))
                    T[i, j], pr[i, j] = cand[h] + D[i, j], h
            j = int(np.argmin(T[-1] + 2.0 * (m - 1 - np.arange(m))))
            aff = [0] * nb
            for i in range(nb - 1, -1, -1):
                aff[i] = j
                j = pr[i, j]
            for j, c in enumerate(self.cav):
                bl = [(q[i, j], i) for i in range(nb) if aff[i] == j]
                if not bl:
                    continue
                # le plan précède les coupes ; les petits blocs annexes sont écartés
                np_ = {i: sum(len(a) for a, _ in blocs[i]["L"]) for _, i in bl}
                mx = max(np_.values())
                bon = [(s, i) for s, i in bl if s < 8 and np_[i] >= .1 * mx]
                s, i = min(bon, key=lambda t: t[1]) if bon else min(bl)
                c["saut"] = s
                if s < 8:
                    c["lignes"] = blocs[i]["L"]
                    c["textes"] = self._textes(blocs[i]["fin"] + 4, len(c["vis"]))
                c["autres"] = [blocs[h]["L"] for _, h in bl if h != i or s >= 8]

    def _textes(self, o, rmax):
        b, T = self.b, []
        try:
            N = self.i4(o)
            if not 0 < N < 20000:
                return T
            o += 4
            for _ in range(N):
                m = self.i4(o)
                if not 0 < m < 500:
                    break
                a = np.frombuffer(b, PT[self.tp], m, o + 4)
                e = o + 4 + self.tp * m - (0 if self.tp == 24 else 4)
                q = None
                for d in (23, 55):
                    c = self.i4(e + d)
                    if 0 <= c < 2000 and all(ch >= 9 for ch in b[e + d + 4:e + d + 4 + c]):
                        q = e + d
                        break
                if q is None or a["r"].min() < 0 or a["r"].max() >= rmax:
                    break
                T.append((a, self.txt(q + 4, c).strip()))
                o = q + 4 + c + 13
        except (struct.error, ValueError):
            pass
        return T


# ----------------------------------------------------------------------------
# Correspondance des styles
# ----------------------------------------------------------------------------
def type_therion(nom):
    n = nom.lower()
    if "puits" in n: return "pit"
    if "ressaut" in n or "marche" in n: return "floor-step"
    if "chemin" in n: return "chimney"
    if "tiret" in n or "pointill" in n or "non lev" in n or "inférieur" in n: return "wall -subtype presumed"
    if "rocher" in n: return "rock-border"
    if "marmite" in n: return "water"
    if "courbe" in n: return "contour"
    if "circulation" in n: return "water-flow"
    if any(k in n for k in ("limite eau", "fin", "courbe", "marmite", "éboulis", "argil", "sable", "choco", "profonde", "massif")): return "border"
    return "wall"


DROIT = ("paroi", "pointillé", "rochers pas lissés")     # styles tracés en segments, les autres sont lissés


# ----------------------------------------------------------------------------
# Contours : une couleur de trait par étage, parois fermées en polygones, scraps de 40 stations au plus
# ----------------------------------------------------------------------------
def couleurs(cav):
    """Couleur de chaque style de trait. Les copains dessinent chaque étage d'une couleur : c'est ce qui permet
    de savoir quelles parois vont ensemble là où des galeries se superposent."""
    b, o, R = cav.b, 0, []
    for n in cav.styles:
        z = n.encode("cp1252", "replace") + b"\xff\xff\xff\xff"
        i = b.find(z, o)
        if i < 0:
            R.append((0, 0, 0))
            continue
        R.append(tuple(b[i + len(z):i + len(z) + 3]))
        o = i + len(z)
    # deux nuances proches comptent pour une seule couleur
    U = []
    for x in R:
        p = next((u for u in U if sum(abs(p - q) for p, q in zip(u, x)) < 110), None)
        if p is None:
            U.append(x)
    pr = lambda x: min(U, key=lambda u: sum(abs(p - q) for p, q in zip(u, x)))
    return ["n" if max(pr(x)) < 60 else "%02x%02x%02x" % pr(x) for x in R]


def dessiner(cav, c, pre, station, nmax, fleches=(), proj="plan"):
    """Scraps d'une cavité -> (texte du .th2, scraps, nombre de traits non accrochés)."""
    c, L, G = tout(cav, c)
    c["L"] = L
    S = scraps(cav, c, G, nmax)
    for s in S:
        s["z"] = float(np.median(cav.X[list(s["st"]), 2]))
    lg = [sum(q.length for q in g["reg"]["segl"]) for g in G if g["reg"]]
    c["long"] = sum(lg)
    c["couv"] = sum(g["reg"]["cov"] * n for g, n in zip([g for g in G if g["reg"]], lg)) / max(1e-6, c["long"])
    p = elements(cav, c, S)
    if S and len(fleches):
        tr = STRtree([s["R"] for s in S])
        for ty, q, az in fleches:
            v = [S[i] for i in tr.query(Point(q), predicate="intersects")]
            if v:       # galeries superposées : l'eau coule dans la plus basse, et chaque flèche n'est posée qu'une fois
                s = min(v, key=lambda s: s["z"]) if ty == "water-flow" else v[0]
                s.setdefault("P", []).append((ty, q, az))
    t, S2, sans = ecrire_scraps(cav, c, S, pre, station, proj)
    return t, S2, p + sans


def lignes(cav, c, COL):
    L=[]
    for a,s in c['lignes']:
        p=cav.plan(a,c);g=np.r_[True,np.linalg.norm(np.diff(p,axis=0),axis=1)>1e-4];p,r=p[g],a['r'][g]
        if len(p)<2:continue
        nm=cav.styles[s] if s<len(cav.styles) else 'Paroi lissée';f=len(p)>3 and np.linalg.norm(p[0]-p[-1])<.02
        if f:p=p.copy();p[-1]=p[0]
        ty=type_therion(nm);L.append(dict(p=p,r=r,ty=ty,nom=nm,ferme=f,col=COL[s] if s<len(COL) else 'n',mur=ty.startswith('wall')))
    return L

def proche(cav,c,L):
    """Pour chaque point de trait, visées voisines (indice, distance) : l'accroche notée dans le .cav n'est pas toujours la bonne galerie."""
    X=cav.X;c['segs']=[LineString([X[v['f'],:2],X[v['t'],:2]+1e-6]) for v in c['vis']];tr=STRtree(c['segs'])
    c['lw']=np.array([1.3*max(c['larg'].get(v['f'],2.5),c['larg'].get(v['t'],2.5))+1 for v in c['vis']])
    for l in L:
        pt=shapely.points(l['p']);a,b=tr.query(pt,predicate='dwithin',distance=12)
        d=shapely.distance(pt[a],np.array(c['segs'])[b]);ok=d<c['lw'][b];l['vs']=(a[ok],b[ok],d[ok]);pp=np.full(len(pt),-1)
        o=np.argsort(-l['vs'][2]);pp[l['vs'][0][o]]=l['vs'][1][o];l['pp']=pp
def groupes(cav,c,L):
    """Visées -> groupes connexes de même couleur, sans superposition, coupés aux grands puits."""
    X=cav.X;vis=c['vis'];m=len(vis);F,T=c['F'],c['T']
    vote=[collections.Counter() for _ in range(m)]
    proche(cav,c,L)
    for l in L:
        w=3 if l['mur'] else 1
        for r in l['r']:vote[r][l['col']]+=w
        for r,n in collections.Counter(l['pp'][l['pp']>=0]).items():vote[r][l['col']]+=w*n
    col=[v.most_common(1)[0][0] if v else None for v in vote]
    adj=collections.defaultdict(list)
    for i in range(m):adj[F[i]].append(i);adj[T[i]].append(i)
    # visées sans dessin : couleur de la voisine la plus proche
    file=collections.deque(i for i in range(m) if col[i])
    while file:
        i=file.popleft()
        for q in(F[i],T[i]):
            for j in adj[q]:
                if col[j] is None:col[j]=col[i];file.append(j)
    d=X[T]-X[F];H=np.hypot(d[:,0],d[:,1]);puits=(np.abs(d[:,2])>10)&(np.abs(d[:,2])>1.7*H)
    # regroupement : même couleur, station commune, pas de croisement en plan avec une visée à un autre niveau
    seg=[LineString([X[a,:2],X[b,:2]]) if H[i]>1e-6 else Point(X[a,:2]) for i,(a,b) in enumerate(zip(F,T))]
    tr=STRtree(seg);cr=collections.defaultdict(set)
    a_,b_=tr.query(seg,predicate='crosses')
    for a,b in zip(a_,b_):
        if a!=b and not {F[a],T[a]}&{F[b],T[b]}:cr[a].add(b)
    g=[-1]*m;k=0
    for s in range(m):
        if g[s]>=0 or puits[s]:continue
        inter=set();file=collections.deque([s]);vu={s}
        while file:
            i=file.popleft()
            if g[i]>=0 or i in inter:continue
            g[i]=k;inter|=cr[i]
            for q in(F[i],T[i]):
                for j in adj[q]:
                    if j not in vu and g[j]<0 and col[j]==col[s] and not puits[j]:vu.add(j);file.append(j)
        k+=1
    # une visée de puits rejoint le groupe du haut
    haut=lambda i:F[i] if d[i,2]<0 else T[i]
    for _ in range(3):
        for i in range(m):
            if g[i]<0:
                N=[g[j] for j in adj[haut(i)] if g[j]>=0] or [g[j] for q in(F[i],T[i]) for j in adj[q] if g[j]>=0]
                if N:g[i]=collections.Counter(N).most_common(1)[0][0]
    for i in range(m):
        if g[i]<0:g[i]=k;k+=1
    return np.array(g),col,puits
def attribuer(L,g,col,LW):
    """Chaque trait va au groupe de sa couleur auquel il se rapporte le plus."""
    gc={}
    for i,q in enumerate(g):gc.setdefault(q,col[i])
    kg=np.array([{}.get(0,0)]*0)
    for l in L:
        a,b,d=l['vs'];sc=collections.Counter()
        for q,n in collections.Counter(g[l['r']]).items():sc[q]+=.3*n*(1 if gc[q]==l['col'] else .15)
        # par point : meilleure visée de chaque groupe
        best={}
        for i,j,x in zip(a,b,d):
            q=g[j];w=(1-x/LW[j])*(1 if gc[q]==l['col'] else .15);best[(i,q)]=max(best.get((i,q),0),w)
        for (i,q),w in best.items():sc[q]+=w
        l['g']=sc.most_common(1)[0][0]
        l['gs']={q for q,n in collections.Counter(q for (i,q),w in best.items() if gc[q]==l['col']).items() if n>1}
def apparier(P,cout,libre):
    """Appariement des bouts de parois : glouton puis échanges deux à deux. cout[i,j], coût d'un bout laissé seul = libre."""
    n=len(P);mate=[-1]*n
    I,J=np.triu_indices(n,1);o=np.argsort(cout[I,J])
    for q in o:
        i,j=I[q],J[q]
        if cout[i,j]>=2*libre:break
        if mate[i]<0 and mate[j]<0:mate[i],mate[j]=j,i
    C=lambda i,j:(libre if i>=0 or j>=0 else 0) if i<0 or j<0 else cout[i,j]
    for _ in range(20):
        ch=False;pr=[(i,mate[i]) for i in range(n) if mate[i]<0 or i<mate[i]]
        for x in range(len(pr)):
            for y in range(x+1,len(pr)):
                a,b=pr[x];c,d=pr[y]
                if b<0 and d<0:
                    if cout[a,c]<2*libre-1e-9:pr[x]=(a,c);pr[y]=(-1,-1);ch=True
                    continue
                if a<0 or c<0:continue
                base=C(a,b)+C(c,d);A=C(a,c)+C(b,d);B=C(a,d)+C(b,c)
                if min(A,B)<base-1e-6:
                    if A<=B:pr[x],pr[y]=(a,c),((b,d) if b>=0 else (d,b))
                    else:pr[x],pr[y]=(a,d) if d>=0 else (a,-1),((b,c) if b>=0 else (c,b))
                    ch=True
        mate=[-1]*n
        for a,b in pr:
            if a>=0 and b>=0:mate[a],mate[b]=b,a
        if not ch:break
    return [(i,mate[i]) for i in range(n) if mate[i]>i]
def largeurs(cav,c):
    """Portée horizontale maximale mesurée autour de chaque station (habillage, sinon gauche/droite)."""
    R={}
    for i,s in enumerate(cav.st):
        l,r=struct.unpack_from('<2d',cav.b,s['deb']+44);w=max([q for q in(l,r) if 0<q<40] or [0])
        if w:R[i]=w
    for v in c['vis']:
        for a,cl,l,_ in v['hab']:
            h=l*math.cos(math.radians(cl))
            if h<60:R[v['t']]=max(R.get(v['t'],0),h)
    return R
def cordes(geo,segl,larg,jl,lmax=30):
    """Sections de galerie : pour chaque visée, plus courts segments paroi à paroi passant par elle."""
    if not geo or not segl:return []
    A=np.concatenate([np.array(q.coords)[:-1] for q in geo]);B=np.concatenate([np.array(q.coords)[1:] for q in geo])
    lo,hi=np.minimum(A,B),np.maximum(A,B);R=[]
    for j,s in enumerate(segl):
        a,b=np.array(s.coords[0]),np.array(s.coords[-1]);u=(b-a)/s.length;az=math.atan2(u[1],u[0])
        for f in ((.5,) if s.length<6 else (.2,.5,.8)):
            p=a+f*(b-a);k=np.where((lo<=p+lmax).all(1)&(hi>=p-lmax).all(1))[0]
            if not len(k):continue
            P,D=A[k]-p,B[k]-A[k];best=None
            for th in np.radians(np.arange(35,150,10)):
                d=np.array([math.cos(az+th),math.sin(az+th)])
                den=d[0]*D[:,1]-d[1]*D[:,0]
                with np.errstate(all='ignore'):
                    t_=(P[:,0]*D[:,1]-P[:,1]*D[:,0])/den;w=(P[:,0]*d[1]-P[:,1]*d[0])/den
                ok=(np.abs(den)>1e-12)&(w>=0)&(w<=1);q=t_[ok];pl,mo=q[q>=0],q[q<0]
                if len(pl) and len(mo):
                    x,y=pl.min(),mo.max()
                    if max(x,-y)<larg[j] and x-y<lmax and (best is None or x-y<best[0]):best=(x-y,p+(y-.03)*d,p+(x+.03)*d)
            if best:R.append((jl[j],f,best[0],best[1],best[2]))
    return R
def region(cav,c,L,js,autres=(),rot=.7,dmax=25,colle=.8):
    """Polygone de la galerie d'un groupe : parois + fermetures -> faces parcourues par les visées."""
    X=cav.X;vis=c['vis'];W=[l for l in L if l['mur']]
    if not W and not autres:return None
    W=W+list(autres);ref=set(js);st0={vis[j]['f'] for j in js}|{vis[j]['t'] for j in js}
    for l in W:ref|={r for r,n in collections.Counter(int(r) for r in l['r']).items() if n>1 and l['g']==c['_q'] and (c['_col'][r]==c['_col'][next(iter(js))] or {vis[r]['f'],vis[r]['t']}&st0)}
    js=sorted(ref)
    geo=[LineString(l['p']) for l in W];tr=STRtree(geo)
    bouts=[(k,e,W[k]['p'][0 if e==0 else -1]) for k in range(len(W)) if not W[k]['ferme'] for e in(0,1)]
    add=[];lib=[]
    for k,e,p in bouts:                      # bout posé contre une autre paroi
        pt=Point(p);b=(colle,None)
        for q in tr.query(pt.buffer(colle)):
            if q==k:continue
            dd=geo[q].distance(pt)
            if dd<b[0]:b=(dd,q)
        if b[1] is not None:
            q=geo[b[1]];s=q.project(pt);z=q.interpolate(s)
            # bout contre bout : laissé à l'appariement
            zz=np.array(z.coords[0]);u=zz-p;add.append((p,zz+u/max(1e-6,np.linalg.norm(u))*.03))
        else:lib.append((k,e,p))
    jl=[j for j in js if np.linalg.norm(X[vis[j]['f'],:2]-X[vis[j]['t'],:2])>.05]
    segl=[LineString([X[vis[j]['f'],:2],X[vis[j]['t'],:2]]) for j in jl]
    larg=[1.5*max(c['larg'].get(vis[j]['f'],3),c['larg'].get(vis[j]['t'],3))+2 for j in jl]
    if lib:
        P=np.array([p for _,_,p in lib]);n=len(P);D=np.linalg.norm(P[:,None]-P[None],axis=2)
        I,J=np.triu_indices(n,1);ok=D[I,J]<dmax;I,J=I[ok],J[ok];C=np.full((n,n),1e3)
        if len(I):
            U,V=P[I],P[J];u,v=U+.03*(V-U),V-.03*(V-U);s=shapely.linestrings(np.stack([u,v],1))
            nw=np.bincount(tr.query(s,predicate='intersects')[0],minlength=len(s))
            nl=np.zeros(len(s),int)
            if segl:nl=np.bincount(STRtree(segl).query(s,predicate='intersects')[0],minlength=len(s))
            # les visées du groupe qui passent dans la fermeture : normal en bout de galerie, donc pénalité modérée
            cst=D[I,J]+4*np.minimum(nw,3)+D[I,J]*1.0*np.minimum(nw,2)+2*np.maximum(nl-1,0)
            C[I,J]=C[J,I]=cst
        for i,j in apparier(P,C,dmax*.8):add.append((P[i],P[j]))
    fer=[LineString(s) for s in add if np.linalg.norm(s[0]-s[1])>1e-6]
    cor=cordes(geo,segl,larg,jl);net=shapely.union_all(geo+fer+[LineString(x[3:]) for x in cor],grid_size=.01);faces=[f for f in polygonize(net) if f.area>.02]
    if not faces:return None
    # poids : visées et habillage passant dans chaque face
    S=list(segl);S2=[]
    for j in js:
        v=vis[j];b=X[v['t'],:2]
        for a,cl,l,_ in v['hab']:
            h=l*math.cos(math.radians(cl))
            if .3<h<40:th=math.radians(a+rot);S2.append(LineString([b,b+.93*h*np.array([math.sin(th),math.cos(th)])]))
    ft=STRtree(faces);wl=np.zeros(len(faces));wh=np.zeros(len(faces))
    for R,w in((S,wl),(S2,wh)):
        if R:
            a,b=ft.query(R,predicate='intersects')
            for i,k in zip(a,b):w[k]+=faces[k].intersection(R[i]).length
    # station posée dans une face sans visée longue
    bon=[k for k in range(len(faces)) if (wl[k]>.2*min(4,math.sqrt(faces[k].area)) or wh[k]>.5*math.sqrt(faces[k].area)) and faces[k].area<40*(1+wl[k]+wh[k])]
    por=[max(1.,(l_-2)/1.5) for l_ in larg]
    if segl:
        att0=np.zeros(len(faces));a_,b_=ft.query(segl,predicate='intersects')
        for i,k in zip(a_,b_):att0[k]+=faces[k].intersection(segl[i]).length*2*por[i]
        # pilier ou vide entre deux galeries : ni visée ni habillage à la mesure de sa surface
        bon=[k for k in bon if faces[k].area<8 or att0[k]+1.5*wh[k]>.25*faces[k].area]
    if not bon:return None
    # une face bien plus grande que ce que les visées ont mesuré autour d'elles déborde de la galerie
    # (contour ouvert, ou boucle entre deux galeries) : elle est ramenée à la largeur mesurée
    por=[max(1.,(l_-2)/1.5) for l_ in larg]
    att=np.zeros(len(faces))
    if segl:
        a_,b_=ft.query(segl,predicate='intersects')
        qui=collections.defaultdict(list)
        for i,k in zip(a_,b_):
            qui[k].append(i);att[k]+=faces[k].intersection(segl[i]).length*2*por[i]
    for k in bon:
        w=max([por[i] for i in qui.get(k,[])] or [3])
        if faces[k].area>1.15*att[k]+2.5*w*w+2 and qui.get(k):
            z=faces[k].intersection(unary_union([segl[i].buffer(1.15*por[i]+.4) for i in qui[k]]))
            faces[k]=max(polys(z),key=lambda q:q.area) if polys(z) else faces[k]
    R=unary_union([faces[k] for k in bon])
    return dict(cor=cor,cells=[faces[k] for k in bon],R=R,murs=geo,W=W,fer=fer,segl=segl,cov=sum(R.intersection(s).length for s in segl)/max(1e-6,sum(s.length for s in segl)))
def tout(cav,c):
    c['larg']=largeurs(cav,c);L=lignes(cav,c,c['COL']);g,col,pu=groupes(cav,c,L);attribuer(L,g,col,c['lw']);G=[]
    parG=collections.defaultdict(list)
    for i,q in enumerate(g):parG[q].append(i)
    LG=collections.defaultdict(list)
    for l in L:LG[l['g']].append(l)
    sta=collections.defaultdict(set)
    for q,js in parG.items():
        for j in js:sta[c['vis'][j]['f']].add(q);sta[c['vis'][j]['t']].add(q)
    vois=collections.defaultdict(set)
    for v in sta.values():
        for a in v:vois[a]|=v-{a}
    for q,js in parG.items():
        k0=LG[q][0]['col'] if LG[q] else col[js[0]]
        c['_q']=q;c['_col']=col;J=np.zeros(len(g),bool);J[js]=True
        au=[l for l in L if l['mur'] and l['g']!=q and l['col']==col[js[0]] and (J[l['r']].sum()>1 or q in l['gs'])]
        G.append(dict(id=q,js=js,L=LG[q],col=col[js[0]],vois=vois[q],reg=region(cav,c,LG[q],js,au)))
    c['puits']=pu;return c,L,G

def polys(R):
    return [p for p in getattr(R,'geoms',[R]) if p.geom_type=='Polygon' and p.area>.05]
def propre(R):
    R=shapely.set_precision(R,.01);P=polys(R if R.is_valid else R.buffer(0));return unary_union(P) if P else None
def scraps(cav,c,G,nmax=40):
    X=cav.X;vis=c['vis'];pu=c['puits'];S={}
    for g in G:
        if g['reg'] is None:continue
        R=propre(g['reg']['R'])
        if R is None:continue
        st={vis[j]['f'] for j in g['js']}|{vis[j]['t'] for j in g['js']}
        S[g['id']]=dict(id=g['id'],js=list(g['js']),R=R,st=st,col=g['col'],cor=list(g['reg']['cor']),src={g['id']})
    longueur=lambda js,A:sum(A.intersection(c['segs'][j]).length for j in js)
    vois=lambda:collections.defaultdict(set)
    def adj():
        o=collections.defaultdict(set)
        for q,s in S.items():
            for a in s['st']:o[a].add(q)
        return {tuple(sorted((a,b))) for v in o.values() for a in v for b in v if a<b}
    # 1. zone revendiquée deux fois par des groupes voisins de même couleur : au plus légitime
    for a,b in adj():
        if a not in S or b not in S or S[a]['col']!=S[b]['col']:continue
        I=S[a]['R'].intersection(S[b]['R'])
        if I.area<.05:continue
        x,y=(a,b) if longueur(S[a]['js'],I)<longueur(S[b]['js'],I) else (b,a)
        R=propre(S[x]['R'].difference(I))
        if R is None:del S[x]
        else:S[x]['R']=R
    # 2. fusion des petits groupes, sans superposition ni puits entre eux
    lien=collections.defaultdict(bool)
    bords=lambda a,b:any(pu[j] for j in S[a]['js'] if {vis[j]['f'],vis[j]['t']}&S[b]['st'] and False)
    for tour in range(6):
        ch=False
        for a,b in sorted(adj(),key=lambda p:min(len(S[p[0]]['st']),len(S[p[1]]['st'])) if p[0] in S and p[1] in S else 9e9):
            if a not in S or b not in S:continue
            A,B=S[a],S[b];n=len(A['st']|B['st']);m=min(len(A['st']),len(B['st']))
            if n>nmax-4:continue
            meme=A['col']==B['col']
            if not meme and m>10:continue
            I=A['R'].intersection(B['R']).area
            if I>.08*min(A['R'].area,B['R'].area):continue
            if A['R'].distance(B['R'])>1.5:continue
            com=A['st']&B['st'];zA=[X[q,2] for q in A['st']];zB=[X[q,2] for q in B['st']]
            if abs(np.median(zA)-np.median(zB))>(25 if meme else 12):continue
            R=propre(shapely.union_all([A['R'],B['R']],grid_size=.01))
            if R is None:continue
            A['R']=R;A['js']+=B['js'];A['st']|=B['st'];A['cor']+=B['cor'];A['src']|=B['src']
            if len(B['js'])>len(A['js'])-len(B['js']):A['col']=B['col']
            del S[b];ch=True
        if not ch:break
    # 3. découpe à nmax stations, dans les sections étroites
    out=[]
    for s in S.values():
        pile=[s]
        while pile:
            s=pile.pop()
            if len(s['st'])<=nmax-4:out.append(s);continue
            r=couper2(cav,c,s)
            if r is None:s['trop']=1;out.append(s)
            else:pile+=r
    # 4. un seul contour extérieur par scrap
    fin=[]
    for s in out:
        P=sorted(polys(s['R']),key=lambda p:-p.area);sta=list(s['st'])
        if len(P)==1:fin.append(dict(s,R=P[0]));continue
        pt=shapely.points(X[sta,:2]);D=np.array([shapely.distance(p,pt) for p in P]);qui=D.argmin(0);reste=[]
        for i,p in enumerate(P):
            st={q for q,w in zip(sta,qui) if w==i}
            if i and (len(st)<2 or p.area<1.5):reste+=list(st)
            else:fin.append(dict(s,R=p,st=st,js=[j for j in s['js'] if {vis[j]['f'],vis[j]['t']}&st]))
    fin=[s for s in fin if len(s['st'])>=1]
    for s in fin:
        if not s['R'].is_valid:s['R']=max(polys(shapely.make_valid(s['R'])),key=lambda q:q.area)
    # stations voisines ajoutées pour caler les bords, dans la limite de nmax
    for s in fin:
        v=[q for j in s['js'] for q in(vis[j]['f'],vis[j]['t']) if q not in s['st']]
        s['cal']=list(dict.fromkeys(v))
    voisins=collections.defaultdict(list)
    for j,v in enumerate(vis):voisins[v['f']].append(v['t']);voisins[v['t']].append(v['f'])
    for s in fin:
        e=list(dict.fromkeys(q for a in s['st'] for q in voisins[a] if q not in s['st']));e.sort(key=lambda q:s['R'].distance(Point(X[q,:2])))
        s['sts']=list(s['st'])+e[:max(0,nmax-len(s['st']))]
    return fin
def couper2(cav,c,s):
    vis=c['vis'];A=collections.defaultdict(list)
    for j in s['js']:A[vis[j]['f']].append((vis[j]['t'],j));A[vis[j]['t']].append((vis[j]['f'],j))
    cor={}
    for j,f,w,a,b in s['cor']:
        if j not in cor or w<cor[j][0]:cor[j]=(w,a,b)
    # composantes connexes d'abord
    vu={};k=0;ordre=[];par={}
    for r in s['st']:
        if r in vu:continue
        vu[r]=k;par[r]=None;q=[r]
        # parcours en profondeur à partir d'un bout
        loin=r;D={r:0};f=collections.deque([r])
        while f:
            a=f.popleft()
            for b,j in A[a]:
                if b not in D:D[b]=D[a]+1;f.append(b);loin=b
        par[loin]=None;vu[loin]=k;f=[loin]
        while f:
            a=f.pop();ordre.append(a);vu[a]=k
            for b,j in A[a]:
                if b not in par or (b==r and b!=loin and par[b] is None and b not in ordre):par[b]=(a,j);vu[b]=k;f.append(b)
        k+=1
    n=len(s['st']);sz=collections.Counter()
    for a in reversed(ordre):
        sz[a]+=1
        if par[a]:sz[par[a][0]]+=sz[a]
    cand=[]
    for a in ordre:
        if par[a]:
            j=par[a][1];w=cor[j][0] if j in cor else 15;fr=sz[a]/n;x=abs(fr-.5)*2+.05*min(w,20)+(1 if j not in cor else 0)+(3 if min(sz[a],n-sz[a])<4 else 0)
        elif k>1 and 3<sz[a]<n-3:x=abs(sz[a]/n-.5)*2-1
        else:continue
        cand.append((x,a))
    for _,a in sorted(cand,key=lambda q:q[0])[:12]:
        r=essai2(cav,c,s,a,ordre,par,cor)
        if r:return r
    return None
def essai2(cav,c,s,a0,ordre,par,cor):
    vis=c['vis']
    fils=collections.defaultdict(list)
    for a in ordre:
        if par[a]:fils[par[a][0]].append(a)
    B=set();f=[a0]
    while f:a=f.pop();B.add(a);f+=fils[a]
    Asta=s['st']-B
    if not Asta or not B:return None
    tr=[j for j in s['js'] if (vis[j]['f'] in B)!=(vis[j]['t'] in B)]
    ch=[]
    for j in tr:
        if j in cor:
            _,a,b=cor[j];u=(b-a)/max(1e-6,np.linalg.norm(b-a));ch.append(LineString([a-.1*u,b+.1*u]))
    R=s['R'];net=shapely.union_all([p.boundary for p in polys(R)]+ch,grid_size=.01);F=[f for f in polygonize(net) if f.representative_point().within(R)]
    js1=[j for j in s['js'] if vis[j]['f'] in Asta and vis[j]['t'] in Asta];js2=[j for j in s['js'] if vis[j]['f'] in B and vis[j]['t'] in B]
    P=cav.X[:,:2];cote=[]
    for f in F:
        a=sum(f.intersection(c['segs'][j]).length for j in js1)+sum(.5 for q in Asta if f.contains(Point(P[q])));b=sum(f.intersection(c['segs'][j]).length for j in js2)+sum(.5 for q in B if f.contains(Point(P[q])));cote.append(0 if a==b==0 else (1 if a>b else -1))
    for _ in range(20):
        if all(cote):break
        for i,f in enumerate(F):
            if not cote[i]:
                v=[(f.boundary.intersection(g.boundary).length,cote[k]) for k,g in enumerate(F) if k!=i and cote[k] and f.distance(g)<.02]
                if v:cote[i]=max(v)[1]
        else:
            if not any(cote):return None
    r=[]
    for z,st,js in((1,Asta,js1),(-1,B,js2)):
        Q=[f for f,q in zip(F,cote) if q==z]
        RR=propre(unary_union(Q)) if Q else None
        if RR is None:continue      # rien de dessiné de ce côté
        r.append(dict(s,js=js,st=set(st),R=RR,cor=[x for x in s['cor'] if x[0] in set(js)],bord=s.get('bord',set())|{q for j in tr for q in(vis[j]['f'],vis[j]['t'])}))
    return r if len(r)==2 or (r and len(r[0]['st'])<len(s['st'])*.9) else None


def bezier(P, ferme, k=None):
    """Courbe lissée passant par les points. k : tension de chaque segment (1 lissé, 0 droit)."""
    n, o = len(P), [(P[0], None)]
    for i in range(1, n):
        p0 = P[i - 2] if i > 1 else (P[-2] if ferme else P[0])
        p1, p2 = P[i - 1], P[i]
        p3 = P[i + 1] if i + 1 < n else (P[1] if ferme else P[-1])
        t = 1.0 if k is None else k[i - 1]
        o.append((p2, (p1 + (p2 - p0) / 6 * t, p2 - (p3 - p1) / 6 * t) if t else None))
    return o


def points_courbe(p1, p2, cp, n=8):
    if cp is None:
        return np.array([p1, p2])
    t = np.linspace(0, 1, n + 1)[:, None]
    return (1 - t) ** 3 * p1 + 3 * t * (1 - t) ** 2 * cp[0] + 3 * t * t * (1 - t) * cp[1] + t ** 3 * p2


def detacher(E):
    """Un pilier qui touche une autre paroi en un point est écarté de quelques centimètres : Therion refuse le contour sinon."""
    an, cour = [], []                                   # anneaux : listes d'indices de lignes
    for i, e in enumerate(E):
        cour.append(i)
        if e[3] or np.allclose(e[2][-1], E[cour[0]][2][0], rtol=0, atol=1e-4):
            an.append(cour)
            cour = []
    if cour:
        an.append(cour)
    # pilier réduit à un trait par la simplification : supprimé
    aire = lambda a: (lambda P: abs(np.dot(P[:, 0], np.roll(P[:, 1], 1)) - np.dot(P[:, 1], np.roll(P[:, 0], 1))) / 2 if len(P) > 2 else 0)(np.concatenate([E[i][2][:-1] for i in a]) - E[a[0]][2][0])
    for a in an[1:]:
        if aire(a) < .005:
            for i in a:
                E[i][2] = E[i][2][:0]
    an = an[:1] + [a for a in an[1:] if len(E[a[0]][2])]
    pts = [np.concatenate([E[i][2][:-1] for i in a]) for a in an]
    for j in range(1, len(pts)):                        # le contour extérieur reste en place, les piliers bougent
        autres = [Polygon(q).exterior for m, q in enumerate(pts) if m != j and len(q) > 2]
        for _ in range(6):
            P = pts[j]
            if min(o.distance(Polygon(P).exterior) for o in autres) > .003:
                break
            d = [min(o.distance(Point(p)) for o in autres) for p in P]
            k = int(np.argmin(d))
            if d[k] > .003:                             # un sommet voisin est posé sur un côté du pilier
                q = min(autres, key=lambda o: o.distance(Polygon(P).exterior))
                k = min(range(len(P)), key=lambda i: q.distance(LineString([P[i], P[(i + 1) % len(P)]])))
                P = pts[j] = np.insert(P, k + 1, (P[k] + P[(k + 1) % len(P)]) / 2, axis=0)
                k += 1
                for i in an[j]:                         # même sommet ajouté dans la ligne à écrire
                    q = E[i][2]
                    for z in range(len(q) - 1):
                        if np.allclose((q[z] + q[z + 1]) / 2, P[k], rtol=0, atol=1e-6):
                            E[i][2] = np.insert(q, z + 1, P[k], axis=0)
                            break
            cand = []
            for r in (.04, .02, .08):
                for t in np.arange(16) * math.pi / 8:
                    n = P[k] + r * np.array([math.cos(t), math.sin(t)])
                    q = Polygon(np.r_[P[:k], [n], P[k + 1:]])
                    if q.is_valid:
                        cand.append((min(.01, min(o.distance(Point(n)) for o in autres)) + min(.01, min(o.distance(q.exterior) for o in autres)), -r, float(t), n))
            if not cand:
                break
            n = max(cand, key=lambda q: q[:3])[3]
            for i in an[j]:
                E[i][2] = np.array([n if np.allclose(x, P[k], rtol=0, atol=1e-6) else x for x in E[i][2]])
            pts[j] = np.r_[P[:k], [n], P[k + 1:]]
    return an


def contours(E):
    """Lignes du contour d'un scrap, prêtes à écrire : [(point, contrôles)...]. Le lissage est réduit là où il ferait
    se croiser le contour, et les raccords entre lignes sont placés pour que MetaPost compte bien les tours."""
    an = detacher(E)
    K = [np.full(max(0, len(e[2]) - 1), 1.0 if e[4] and len(e[2]) > 2 else 0.0) for e in E]

    def onde(p, v):
        """petite déformation (10 %), comme celle que Therion applique pour caler le scrap sur les stations"""
        a = v * math.pi / 3
        return p + .04 * np.array([math.sin(2.5 * (p @ (math.cos(a), math.sin(a))) + v), math.cos(2.5 * (p @ (math.sin(a), -math.cos(a))) + v)])

    def anneau(a, v=0):
        """polygone d'un anneau courbe, arrondi comme dans le fichier ; ses points ; le segment de chaque point.
        v > 0 : le même, un peu déformé"""
        g = (lambda p: onde(gr(p) - org, v)) if v else (lambda p: gr(p) - org)
        P, w = [], []
        for i in a:
            for j in range(1, len(B[i])):
                q = points_courbe(g(B[i][j - 1][0]), g(B[i][j][0]), B[i][j][1] and tuple(map(g, B[i][j][1])), 12)[:-1] * ECHELLE
                P.append(q)
                w += [(i, j - 1)] * len(q)
        P = np.concatenate(P)
        return Polygon(P), P, w
    org = np.round(E[0][2][0])
    gr = lambda p: np.round(p * ECHELLE, 2) / ECHELLE   # précision du fichier
    for tour in range(14):
        B = [bezier(e[2], e[3], k) if len(e[2]) else [] for e, k in zip(E, K)]
        G, W = [], []
        for i, b in enumerate(B):
            for j in range(1, len(b)):
                q = np.round(points_courbe(b[j - 1][0], b[j][0], b[j][1]), 5)
                for u, v in zip(q, q[1:]):
                    if (u != v).any():
                        G.append(LineString([u, v]))
                        W.append((i, j - 1))
        G = np.array(G)
        x, y = STRtree(G).query(G, predicate="intersects")
        m = x < y
        x, y = x[m], y[m]
        I = shapely.intersection(G[x], G[y])
        A, C = shapely.get_coordinates(G).reshape(-1, 2, 2), set()
        for a, b, g in zip(x, y, I):
            if g.geom_type == "Point":
                c = np.array(g.coords[0])
                bout = lambda s: min(np.abs(s - c).max(1)) < 2e-5
                if bout(A[a]) and bout(A[b]):
                    continue                            # simple extrémité commune
            C |= {W[a], W[b]}
        C = [(i, j) for i, j in C if K[i][j] > 0]
        if not C:                                       # contrôle final sur les anneaux entiers, arrondis comme dans le fichier
            for a, v in ((a, v) for a in an for v in (range(7) if tour < 10 else (0,))):
                r, P, w = anneau(a, v)
                if not r.is_valid:
                    m = re.search(r"\[(\S+) (\S+)\]", shapely.is_valid_reason(r))
                    d = np.hypot(*(P - [float(m[1]), float(m[2])]).T)
                    C += [w[z] for z in np.nonzero(d < d.min() + (.2 + tour) * ECHELLE)[0] if K[w[z][0]][w[z][1]] > 0]
            C = list(set(C))
        if not C:
            break
        for i, j in C:
            K[i][j] = 0.0 if tour >= 2 else K[i][j] * .5
            if tour >= 5:                               # les voisins aussi
                K[i][max(0, j - 1):j + 2] = 0.0
    # raccords : MetaPost se trompe quand le contour tourne en passant par la direction ouest entre deux lignes
    cap = lambda d: math.degrees(math.atan2(d[1], d[0]))

    def bout(b, fin):
        """direction de la ligne à son début ou à sa fin"""
        j = len(b) - 1 if fin else 1
        p, q, c = b[j - 1][0], b[j][0], b[j][1]
        S = [p, *(c or ()), q]
        S = S[::-1] if fin else S
        for z in S[1:]:
            if np.linalg.norm(z - S[0]) > 1e-4:
                return (S[0] - z) if fin else (z - S[0])
        return q - p

    def passe_ouest(a, b, marge=12):
        t = (b - a + 180) % 360 - 180
        lo, hi = (a, a + t) if t >= 0 else (a + t, a)
        return any(lo - marge < w < hi + marge for w in (-180, 180, 540))

    def couper(b, fin, l):
        """sépare les l premiers (ou derniers) mètres : (morceau, reste)"""
        r = [(p, c) for p, c in b]
        j = len(r) - 1 if fin else 1
        p, q, c = r[j - 1][0], r[j][0], r[j][1]
        d = np.linalg.norm(q - p)
        t = min(.5, l / max(d, 1e-9))
        t = 1 - t if fin else t
        if c is None:
            m = p + t * (q - p)
            u, v = (m, None), (q, None)
        else:
            a1, a2, a3 = p + t * (c[0] - p), c[0] + t * (c[1] - c[0]), c[1] + t * (q - c[1])
            b1, b2 = a1 + t * (a2 - a1), a2 + t * (a3 - a2)
            m = b1 + t * (b2 - b1)
            u, v = (m, (a1, b1)), (q, (b2, a3))
        if fin:
            return [(m, None), v], r[:j] + [u]
        return [r[0], u], [(m, None), v] + r[j + 1:]
    for a in an:
        if len(a) < 2:
            continue
        for i, j in zip(a, a[1:] + a[:1]):
            u, v = cap(bout(B[i], True)), cap(bout(B[j], False))
            if not passe_ouest(u, v):
                continue
            essais = []
            for l in (.1, .2, .05):
                for prend in ((i, j) if "invisible" in E[i][0] else (j, i)):    # la ligne invisible gagne quelques cm
                    if prend == i:
                        m, r = couper(B[j], False, l)
                        x, y = B[i] + m[1:], r
                    else:
                        m, r = couper(B[i], True, l)
                        x, y = r, m + B[j][1:]
                    u, v = cap(bout(x, True)), cap(bout(y, False))
                    essais.append((next((m for m in (12, 6, 3, 1.5) if not passe_ouest(u, v, m)), 0), x, y))
            avant = B[i], B[j]
            for V in ((0, 1, 3, 5), (0,)):              # d'abord un raccord qui supporte la déformation
                for m, x, y in sorted((q for q in essais if q[0]), key=lambda q: -q[0]):
                    B[i], B[j] = x, y
                    if all(anneau(a, v)[0].is_valid for v in V):
                        break
                    B[i], B[j] = avant
                else:
                    continue
                break
    return B


# ----------------------------------------------------------------------------
# Écriture Therion
# ----------------------------------------------------------------------------
def ident(s, defaut="cavite"):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9-]+", "_", s)).strip("_-") or defaut


def nom_station(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_.'/-]+", "_", s) or "x"


class Sortie:
    """Écrit les fichiers sans écraser un .th2 retouché depuis la conversion précédente."""
    def __init__(self, rep):
        self.rep = rep
        os.makedirs(rep, exist_ok=True)
        self.f = os.path.join(rep, "conversion.json")
        self.h = json.load(open(self.f, encoding="utf8")) if os.path.exists(self.f) else {}
        self.gardes = []

    def ecrire(self, nom, texte, protege=False):
        p, data = os.path.join(self.rep, nom), texte.encode("utf8")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if protege and os.path.exists(p):
            actuel = hashlib.sha1(open(p, "rb").read()).hexdigest()
            if actuel != self.h.get(nom) and actuel != hashlib.sha1(data).hexdigest():
                p = p[:-4] + ".nouveau.th2"
                self.gardes.append(nom)
                open(p, "wb").write(data)
                return
        open(p, "wb").write(data)
        self.h[nom] = hashlib.sha1(data).hexdigest()

    def fin(self):
        json.dump(self.h, open(self.f, "w", encoding="utf8"), indent=1)


def elements(cav, c, S):
    """Répartit les traits et les textes dans les scraps. Ajoute à chaque scrap s['E'] : (type, options, points, fermé, lissé)."""
    L, X = c["L"], cav.X
    murs = [l for l in L if l["mur"]]
    geo = [LineString(l["p"]) for l in murs]
    tr = STRtree(geo) if geo else None
    pres = np.array(["presumed" in l["ty"] for l in murs])
    reste = list(geo)
    zone = STRtree([s["R"] for s in S]) if S else None

    def segments(ring):
        """Contour -> suites (type de paroi, points) : paroi dessinée, présumée, ou raccord invisible."""
        P = np.array(ring.coords)
        M = shapely.points((P[1:] + P[:-1]) / 2)
        k = np.zeros(len(M), int)
        if tr is not None:
            a, b = tr.query(M, predicate="dwithin", distance=.025)
            for i, j in zip(a, b):
                k[i] = 1 if not pres[j] or k[i] == 1 else 2
        d = np.linalg.norm(P[1:] - P[:-1], axis=1)
        n = len(k)                                   # petits raccords absorbés par la paroi voisine
        for i in range(n):
            if k[i] == 0 and d[i] < .15 and (k[i - 1] or k[(i + 1) % n]):
                k[i] = k[i - 1] or k[(i + 1) % n]
        if (k == k[0]).all():
            return [(int(k[0]), P, True)]
        r0 = next(i for i in range(n) if k[i] != k[i - 1])
        o, i = [], 0
        while i < n:
            j = i
            while j < n and k[(r0 + j) % n] == k[(r0 + i) % n]:
                j += 1
            o.append((int(k[(r0 + i) % n]), np.array([P[(r0 + q) % n] for q in range(i, j + 1)]), False))
            i = j
        return o
    TY = {0: "wall -subtype invisible", 1: "wall", 2: "wall -subtype presumed"}
    for s in S:
        s["E"], s["T"] = [], []
        R = shapely.geometry.polygon.orient(s["R"], 1)      # contour parcouru avec le vide à gauche
        for z, ring in enumerate([R.exterior, *R.interiors]):
            for ty, P, ferme in segments(ring):
                q = np.array(LineString(P).simplify(.02).coords) if not ferme else np.array(shapely.simplify(ring, .02).coords)
                s["E"].append([TY[ty], " -outline in" if z else "", q, ferme, ty > 0])
    # parois qui ne bordent aucun contour : tracées sans participer au contour
    bords = [s["R"].boundary.buffer(.04) for s in S]
    tb = STRtree(bords) if bords else None

    def scrap_de(g, l):
        if zone is None:
            return None
        n = collections.Counter()
        for i in zone.query(g, predicate="dwithin", distance=3):
            n[i] = g.intersection(S[i]["R"].buffer(.3), grid_size=.01).length + .01 + (3 if l["g"] in S[i]["src"] else 0) + (1 if S[i]["col"] == l["col"] else 0)
        return S[n.most_common(1)[0][0]] if n else None
    perdus = 0
    for l, g in zip(murs, geo):
        if tb is not None:
            v = [bords[i] for i in tb.query(g, predicate="intersects")]
            if v:
                g = g.difference(unary_union(v))
        for p in getattr(g, "geoms", [g]):
            if p.length > .4:
                s = scrap_de(p, l)
                if s is None:
                    perdus += 1
                else:
                    s["E"].append([l["ty"], " -outline none", np.array(p.coords), False, True])
    for l in L:
        if not l["mur"]:
            s = scrap_de(LineString(l["p"]), l)
            if s is None:
                perdus += 1
            else:
                s["E"].append([l["ty"], "", l["p"], l["ferme"], l["ty"] != "rock-border"])
    for a, t in c["textes"]:
        if t and S:
            p = Point(cav.plan(a, c)[0])
            j = int(a["r"][0])
            v = {c["vis"][j]["f"], c["vis"][j]["t"]}
            s = min(S, key=lambda s: s["R"].distance(p) - (5 if v & s["st"] else 0))
            s["T"].append((np.array(p.coords[0]), t))
    return perdus


def ecrire_scraps(cav, c, S, pre, station, proj="plan"):
    """Texte du .th2 d'une cavité."""
    X = cav.X
    org = np.round(X[c["T"], :2].mean(0))
    f = lambda v: "%.2f" % (v * ECHELLE)
    o = ["encoding  utf-8", "# %s : dessin converti de TopoCalc'R (%s) par topocalcr2therion %s" % (c["nom"], cav.nom, VERSION), ""]
    sans, ne = 0, 0
    for s in sorted(S, key=lambda s: -s["z"]):
        noms = [(station(q), X[q, :2] - org) for q in s["sts"]]
        noms = [(n, p) for n, p in noms if n]
        if len(noms) < 2:
            s["nom"] = None
            sans += len(s["E"])
            continue
        ne += 1
        s["nom"] = nm = "%s-%d" % (pre, ne)
        o += ["scrap %s -projection %s -scale [0 0 %g 0 0 0 10 0 m]" % (nm, proj, 10 * ECHELLE), ""]
        for n, (x, y) in noms:
            o.append('  point %s %s station -name "%s"' % (f(x), f(y), n))
        o.append("")
        bord = [e for e in s["E"] if e[0].startswith("wall") and "none" not in e[1]]
        trace = {id(e): b for e, b in zip(bord, contours(bord))} if bord else {}
        for k, e in enumerate(s["E"]):
            ty, op, q, ferme, lisse = e
            if not len(q):
                continue
            eau = ty == "water"
            if eau:
                ty, op = "border -subtype invisible", " -id eau-%s-%d" % (nm, k)
            o.append("  line %s%s%s" % (ty, " -close on" if ferme else "", op))
            for p, cp in trace.get(id(e)) or (bezier(q, ferme) if lisse and len(q) > 2 else [(p, None) for p in q]):
                o.append("    " + " ".join(f(v) for w in ((cp[0], cp[1], p) if cp else (p,)) for v in w - org))
            o.append("  endline")
            if eau:
                o += ["  area water", "    eau-%s-%d" % (nm, k), "  endarea"]
        for p, t in s["T"]:
            x, y = p - org
            t = re.sub(r"\s*[\r\n]+\s*", "<br>", t.replace('"', "'"))
            ech = "xs" if re.fullmatch(r"[-+]?\s*\d+([.,]\d+)?\s*m?\.?", t) else "s" if len(t) < 7 else "m"
            o.append('  point %s %s label -scale %s -text "%s"' % (f(x), f(y), ech, t))
        for ty, p, az in s.get("P", []):
            x, y = p - org
            o.append("  point %s %s %s%s" % (f(x), f(y), ty, " -orientation %.1f" % (round(az, 1) % 360) if az is not None else ""))
        o += ["endscrap", ""]
    return "\n".join(o), [s for s in S if s["nom"]], sans


def couches(S):
    """Couches de la carte, de haut en bas : deux scraps superposés ne sont jamais dans la même couche."""
    S = sorted(S, key=lambda s: -s["z"])
    g = [s["R"] for s in S]
    tr, niv = STRtree(g), {}
    for i, s in enumerate(S):
        n = 0
        for j in tr.query(g[i], predicate="intersects"):
            if j < i and g[i].intersection(g[j]).area > .3:
                n = max(n, niv[j] + 1)
        niv[i] = n
    r = collections.defaultdict(list)
    for i, n in niv.items():
        r[n].append(S[i])
    return [r[n] for n in sorted(r)]


def symboles_svg(chemin, cav):
    """Flèches d'eau, d'air et d'entrée d'un export SVG de TopoCalc'R (Plani). Le SVG est en mètres."""
    t = open(chemin, encoding="utf8", errors="replace").read()
    P = collections.defaultdict(list)
    for m in re.finditer(r'<tspan x="([-\d.]+)" y="([-\d.]+)">([^<]+)</tspan>', t):
        P[m[3]].append((float(m[1]), float(m[2])))
    D = [(cav.X[i, 0] - P[s["nom"]][0][0], cav.X[i, 1] + P[s["nom"]][0][1]) for i, s in enumerate(cav.st) if len(P.get(s["nom"], ())) == 1]
    if len(D) < 5:
        print("  SVG ignoré : stations non reconnues")
        return []
    dx, dy = np.median(np.array(D), axis=0)
    noms = {m[1]: m[2].strip().lower() for m in re.finditer(r'<symbol id="([^"]*)">\s*<desc>([^<]*)', t)}
    R = []
    for m in re.finditer(r'<use xlink:href="#([^"]*)"\s*transform="translate\(([-\d.]+),([-\d.]+)\)[^"]*rotate\(([-\d.]+)\)', t):
        n = noms.get(m[1], "")
        ty = "water-flow" if "eau" in n or "courant" == n.split()[-1:] else "air-draught" if "air" in n else None
        if ty:
            R.append((ty, np.array([float(m[2]) + dx, dy - float(m[3])]), (90 + float(m[4])) % 360))
    return R


def noms_uniques(cav, c):
    """Nom Therion de chaque station d'une cavité : deux points distincts ne doivent pas porter le même nom."""
    r, pris = {}, {}
    for i in sorted({v["f"] for v in c["vis"]} | {v["t"] for v in c["vis"]}):
        n = b = nom_station(cav.st[i]["nom"])
        k = 1
        while n in pris and np.linalg.norm(cav.X[pris[n]] - cav.X[i]) > .5:
            k += 1
            n = "%s_bis%d" % (b, k)
        pris.setdefault(n, i)
        r[i] = n
    return r


def points_fixes(cav):
    """Points de coordonnées connues, plus un point par morceau de réseau qui n'en contient aucun."""
    pere = list(range(len(cav.st)))

    def rac(i):
        while pere[i] != i:
            pere[i] = pere[pere[i]]
            i = pere[i]
        return i
    dedans, vus = set(), {}
    for c in cav.cav:
        for v in c["vis"]:
            dedans |= {v["f"], v["t"]}
            pere[rac(v["f"])] = rac(v["t"])
        for i, n in c["st"].items():
            j = vus.setdefault((c["id"], n), i)
            pere[rac(i)] = rac(j)
    for i, s in enumerate(cav.st):
        if s["lien"] >= 0 and i in dedans and s["lien"] in dedans:
            pere[rac(i)] = rac(s["lien"])
    fx = []
    for i in cav.fixes:         # un seul « fix » par point, même s'il existe sous plusieurs noms
        if i in dedans and all(np.linalg.norm(cav.X[i] - cav.X[j]) > .5 for j in fx):
            fx.append(i)
    fx = set(fx)
    faits = {rac(i) for i in fx}
    for i in sorted(dedans):
        if rac(i) not in faits:
            faits.add(rac(i))
            fx.add(i)
    return fx


def visees(cav, c, survey, fixes):
    """Texte du .th (visées et habillage) d'une cavité pour le mode autonome."""
    # rotation entre azimuts mesurés et quadrillage des coordonnées (déclinaison + convergence),
    # estimée galerie par galerie ; un écart de 180° signale une visée prise à l'envers
    R, G = {}, collections.defaultdict(list)
    for n, v in enumerate(c["vis"]):
        d = cav.X[v["t"]] - cav.X[v["f"]]
        if math.hypot(d[0], d[1]) > 2:
            R[n] = (math.degrees(math.atan2(d[0], d[1])) - v["az"] + 180) % 360 - 180
            G[cav.galerie(v["t"])].append((R[n] + 90) % 180 - 90)
    moy = float(np.median([x for g in G.values() for x in g])) if G else 0.0
    rot = {g: float(np.median(x)) if len(x) > 2 else moy for g, x in G.items()}
    tourne = lambda v: rot.get(cav.galerie(v["t"]), moy)

    def corrige(v):
        """(azimut, pente, unité, à l'envers) dans le sens from -> to. Les unités et le sens de visée ne sont pas
        lus dans le .cav : on retient l'hypothèse qui redonne le vecteur entre les deux stations."""
        d, best = cav.X[v["t"]] - cav.X[v["f"]], None
        for u in (1, .9):                                       # degrés, grades
            for da, sk in ((0, 1), (180, -1), (180, 1), (0, -1)):   # normal, visée inverse, azimut seul, pente seule
                a, k = v["az"] * u + da, v["cl"] * u * sk
                q, z = math.radians(a + tourne(v)), math.radians(k)
                e = float(np.linalg.norm(d - v["l"] * np.array([math.cos(z) * math.sin(q), math.cos(z) * math.cos(q), math.sin(z)])))
                if best is None or e < .5 * best[0] - .03:
                    best = (e, a % 360, k, u, da != 0 or sk < 0)
        return best[1:]
    o = ["encoding utf-8", "# %s : visées converties de TopoCalc'R (%s) par topocalcr2therion %s" % (c["nom"], cav.nom, VERSION), "",
         'survey %s -title "%s"' % (survey, c["nom"].replace('"', "'")), "  centerline"]
    fx = sorted(set(c["st"]) & fixes)
    S, memes = c["st"].get, []
    for i in fx:
        o.append("    fix %s %.2f %.2f %.2f" % (S(i), *cav.X[i]))
    o += ["    units length meter", "    units compass clino degree", "    # declination : rotation entre azimuts et coordonnées du .cav, par galerie",
          "    data normal from to length compass clino"]
    courant = None
    for n, v in enumerate(c["vis"]):
        d = "%.2f" % tourne(v)
        if d != courant:
            o.append("    declination %s degree" % d)
            courant = d
        com = cav.st[v["t"]]["com"]
        if com:
            o.append("  # " + com)
        if v["l"] < .005:
            if S(v["f"]) != S(v["t"]):
                memes.append("  equate %s %s  # visée de longueur nulle" % (S(v["f"]), S(v["t"])))
        else:
            a, k, u, inv = corrige(v)
            note = (["converti de grades"] if u != 1 else []) + (["visée notée à l'envers dans le .cav"] if inv else [])
            o.append("    %s %s %.2f %.1f %.1f%s" % (S(v["f"]), S(v["t"]), v["l"], a, k, "  # %s : %.1f %.1f" % (", ".join(note), v["az"], v["cl"]) if note else ""))
        for a, k, l, t in v["hab"]:
            if l > .005:
                o.append("    %s . %.2f %.1f %.1f%s" % (S(v["t"]), l, a % 360, k, "  # " + t if t else ""))
    o += ["  endcenterline", ""] + memes + [""]
    return o


# ----------------------------------------------------------------------------
# Accroche sur un projet Therion existant
# ----------------------------------------------------------------------------
def lire_sql(chemin):
    sv, st = {}, collections.defaultdict(list)
    for l in open(chemin, encoding="utf8", errors="replace"):
        l = l.lstrip()
        m = re.match(r"insert into SURVEY values \((\d+)", l, re.I)
        if m:
            q = re.findall(r"'((?:[^']|'')*)'", l)
            if len(q) > 1:
                sv[m[1]] = q[1].split(".") if q[1] else []
            continue
        m = re.match(r"insert into STATION values \((\d+), '((?:[^']|'')*)', (\d+), ([-\d.]+), ([-\d.]+), ([-\d.]+)", l, re.I)
        if m and m[2] not in (".", "-"):
            st[m[2].replace("''", "'")].append((m[3], np.array([float(v) for v in m.groups()[3:]])))
    if not sv or not st:
        raise SystemExit("Le .sql ne contient ni survey ni station : %s" % chemin)
    return {n: [(sv.get(s, []), x) for s, x in v] for n, v in st.items()}


def accroche(cav, c, sql, tol):
    """id de station -> nom complet dans le projet, d'après le nom ET la position."""
    ids = sorted({v["f"] for v in c["vis"]} | {v["t"] for v in c["vis"]})
    cand, vote = {}, collections.Counter()
    for i in ids:
        for sv, x in sql.get(nom_station(cav.st[i]["nom"]), ()):
            d = float(np.linalg.norm(x[:2] - cav.X[i, :2]))
            if d <= tol and sv:
                cand.setdefault(i, []).append((d, sv))
                vote[sv[-2] if len(sv) > 1 else sv[-1]] += 1
    res, fam = {}, None
    if vote:
        fam = vote.most_common(1)[0][0]
        for i, L in cand.items():
            L = [(d, sv) for d, sv in L if fam in sv]
            if L:
                sv = min(L, key=lambda q: q[0])[1]
                res[i] = nom_station(cav.st[i]["nom"]) + "@" + ".".join(sv[:-1])
    return res, fam


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Convertit un .cav TopoCalc'R en Therion.")
    ap.add_argument("cav")
    ap.add_argument("-o", "--sortie", default="conversion_therion", help="dossier de sortie")
    ap.add_argument("--projet", help="fichier .th principal d'un projet Therion existant (dessin seul)")
    ap.add_argument("--sql", help="export « database -fmt sql » de ce projet")
    ap.add_argument("--tolerance", type=float, default=12, help="écart maxi en m entre une station du .cav et du projet (12)")
    ap.add_argument("--stations", type=int, default=40, help="nombre maxi de stations par scrap (40)")
    ap.add_argument("--svg", help="export SVG « Plani » du même .cav : ajoute les flèches d'eau et d'air")
    ap.add_argument("--cs", default="UTM31", help="système de coordonnées du .cav (UTM31)")
    ap.add_argument("--nom", action="append", default=[], metavar="ANCIEN=NOUVEAU", help="renommer les fichiers d'une cavité (répétable), ex. --nom Glaz_2=Amalgame")
    ap.add_argument("--avec", action="append", default=[], metavar="FICHIER.th=MAP", help="ajouter un autre dessin au projet, ex. --avec Dessin_TopoDroid/dessin.th=M-TopoDroid")
    ap.add_argument("--cavite", action="append", help="ne convertir que cette cavité (répétable)")
    ap.add_argument("--dessin-seul", action="store_true", help="ne pas créer de copie du .th principal : ranger_dessin.py range ensuite le dessin dans le projet")
    ap.add_argument("--info", action="store_true", help="lire le .cav et afficher son contenu, sans rien écrire")
    a = ap.parse_args()
    if bool(a.projet) != bool(a.sql):
        ap.error("--projet et --sql vont ensemble")
    try:
        cav = Cav(a.cav)
    except FormatError as e:
        raise SystemExit("Fichier non reconnu : %s" % e)
    print("%s - TopoCalc'R format %d : %d stations, %d cavités, %d styles de trait" % (cav.nom, cav.format, len(cav.st), len(cav.cav), len(cav.styles)))
    if not cav.styles:
        print("  ATTENTION : styles de trait non lus, tout sera converti en paroi")
    vus = collections.Counter()
    for c in cav.cav:
        i = ident(c["nom"])
        vus[i] += 1
        c["id"] = i if vus[i] == 1 else "%s_%d" % (i, vus[i])
    if a.cavite:
        voulu = {ident(q).lower() for q in a.cavite}
        cav.cav = [c for c in cav.cav if c["id"].lower() in voulu]
        if not cav.cav:
            raise SystemExit("Aucune cavité de ce nom.")
    sql = lire_sql(a.sql) if a.sql else None
    out = None if a.info else Sortie(a.sortie)
    if out and sql is None:
        for c in cav.cav:
            c["st"] = noms_uniques(cav, c)
        fixes = points_fixes(cav)
    noms_voulus = dict(q.split("=", 1) for q in a.nom if "=" in q)
    scr_tous, couv, maxi = [], [], 0
    COL = couleurs(cav)
    for c in cav.cav:
        c['COL'] = COL
    fleches = symboles_svg(a.svg, cav) if a.svg and not a.info else []
    cartes, tot, pris = [], collections.Counter(), collections.Counter()
    print("  %-28s %7s %7s %7s %7s %7s  %s" % ("cavité", "visées", "habill.", "lignes", "textes", "scraps", "remarques"))
    for c in cav.cav:
        rem = []
        if c["autres"]:
            rem.append("%d dessin(s) en coupe non converti(s)" % len(c["autres"]))
        if not c["lignes"]:
            rem.append("pas de plan")
        noms = []
        if not a.info:
            if sql is not None:
                acc, fam = accroche(cav, c, sql, a.tolerance)
                if fam:             # nom des fichiers et des scraps : celui du survey correspondant
                    i = ident(fam)
                    pris[i] += 1
                    i = i if pris[i] == 1 else "%s_%d" % (i, pris[i])
                    c["id"] = ident(noms_voulus.get(i, i))
                ids = {v["f"] for v in c["vis"]} | {v["t"] for v in c["vis"]}
                if len(acc) < len(ids):
                    rem.append("%d stations sur %d hors projet" % (len(ids) - len(acc), len(ids)))
                stat = acc.get
            else:
                stat = c["st"].get
            if c["lignes"]:
                t, S, perdues = dessiner(cav, c, "TC-" + c["id"], stat, a.stations, fleches)
                noms = [s["nom"] for s in S]
                if perdues:
                    rem.append("%d traits non accrochés" % perdues)
                tot["perdues"] += perdues
                scr_tous += [dict(s, ref=s["nom"] + ("" if sql is not None else "@" + c["id"])) for s in S]
                maxi = max([maxi] + [len(s["sts"]) for s in S])
                couv.append((c["couv"], c["long"]))
                if noms:
                    out.ecrire(c["id"] + ".th2", t, protege=True)
            if sql is None:
                o = visees(cav, c, c["id"], fixes)
                if noms:
                    o += ["  input %s.th2" % c["id"], ""] + carte("M-" + c["id"], S)
                out.ecrire(c["id"] + ".th", "\n".join(o + ["endsurvey", ""]))
            if noms:
                cartes.append((c["id"], S))
        nh = sum(len(v["hab"]) for v in c["vis"])
        for k, v in (("vis", len(c["vis"])), ("hab", nh), ("lig", len(c["lignes"])), ("txt", len(c["textes"])), ("scr", len(noms))):
            tot[k] += v
        print("  %-28s %7d %7d %7d %7d %7d  %s" % ((c["id"] if sql is not None else c["nom"])[:28], len(c["vis"]), nh, len(c["lignes"]), len(c["textes"]), len(noms), " ; ".join(rem)))
    print("  %-28s %7d %7d %7d %7d %7d" % ("TOTAL", tot["vis"], tot["hab"], tot["lig"], tot["txt"], tot["scr"]))
    if a.info:
        return
    if sql is not None:
        t = ["encoding utf-8", "# Dessin TopoCalc'R accroché au projet. À appeler à l'intérieur du survey principal :", "#   input %s/dessin.th" % os.path.basename(os.path.abspath(a.sortie)), ""]
        t += ["input %s.th2" % i for i, _ in cartes] + [""]
        for i, S in cartes:
            t += carte("M-" + i, S)
        t += ["# Tout le réseau, de haut en bas. Chaque « break » passe à la couche située dessous."] + carte("M-TopoCalcR", scr_tous)
        out.ecrire("dessin.th", "\n".join(t))
        if not a.dessin_seul:
            fichier_projet(a, out)
    else:
        nom = ident(os.path.splitext(cav.nom)[0])
        dedans = {q: c for c in cav.cav for v in c["vis"] for q in (v["f"], v["t"])}
        eq, faits = [], set()
        for i, s in enumerate(cav.st):
            j = s["lien"]
            if j >= 0 and i in dedans and j in dedans and i != j and frozenset((i, j)) not in faits:
                faits.add(frozenset((i, j)))
                A, B = ("%s@%s" % (dedans[q]["st"][q], dedans[q]["id"]) for q in (i, j))
                if A != B:
                    eq.append("  equate %s %s%s" % (A, B, "  # " + s["com"] if s["com"] else ""))
        t = ["encoding utf-8", 'survey %s -title "%s"' % (nom, os.path.splitext(cav.nom)[0]), "  centerline", "    cs %s" % a.cs, "  endcenterline", ""]
        t += ["  input %s.th" % c["id"] for c in cav.cav] + [""] + eq + [""]
        t += carte("M-tout", scr_tous) if cartes else []
        out.ecrire("tout.th", "\n".join(t + ["endsurvey", ""]))
        out.ecrire("tout.thconfig", thconfig("tout.th", "M-tout@" + nom if cartes else None, a.cs, "tout"))
    out.fin()
    if couv:
        print("  Scraps : %d stations au plus. Galerie fermée entre ses parois sur %.0f %% du cheminement dessiné." % (maxi, 100 * sum(x * y for x, y in couv) / max(1e-6, sum(y for _, y in couv))))
    if out.gardes:
        print("  Fichiers retouchés à la main, conservés : %s (nouvelle version en .nouveau.th2)" % ", ".join(out.gardes))
    print("Écrit dans %s" % a.sortie)


def carte(nom, S):
    o = ["map " + nom]
    for i, n in enumerate(couches(S)):
        o += (["  break"] if i else []) + ["  " + s.get("ref", s["nom"]) for s in n]
    return o + ["endmap", ""]


def thconfig(source, sel, cs, nom):
    o = ["encoding utf-8", "source %s" % source, "", "layout dessin", "  cs %s" % cs, "  base-scale 1 500", "  scale 1 1000", "  # une seule teinte : les galeries du dessus masquent en partie celles du dessous",
         "  color map-fg [100 100 80]", "  transparency on", "  opacity 85", "  symbol-hide point station", "  legend off", "  scale-bar 100 m", "endlayout", ""]
    if sel:
        o += ["# pour une seule cavité : remplacer par une de ses maps, ex. select M-P40@Dent", "select %s" % sel, "export map -proj plan -fmt esri -o %s_SIG" % nom]
    o += ["export model -o %s.lox" % nom]
    if sel:
        o += ["# le PDF est long à calculer sur un grand réseau : mettre un # devant pour s'en passer", "export map -proj plan -layout dessin -o %s_plan.pdf" % nom]
    return "\n".join(o + [""])


def fichier_projet(a, out):
    """Copie du .th principal avec l'appel du dessin, et son thconfig, à côté du projet (jamais le fichier d'origine)."""
    t = open(a.projet, encoding="utf8", errors="replace").read()
    m = re.search(r"^\s*survey\s+(\S+)", t, re.M)
    i = t.rfind("endsurvey")
    if not m or i < 0:
        print("  %s : survey principal non trouvé, ajoute toi-même « input .../dessin.th »" % a.projet)
        return
    rac, _ = os.path.splitext(a.projet)
    rel = os.path.relpath(a.sortie, os.path.dirname(os.path.abspath(a.projet)) or ".").replace(os.sep, "/")
    t = t[:i].rstrip() + "\n\n# Dessin converti de TopoCalc'R\ninput %s/dessin.th\n" % rel + "".join("input %s\n" % q.split("=")[0] for q in a.avec)
    t2 = open(a.projet, encoding="utf8", errors="replace").read()
    t += "\nmap M-Dessin\n  M-TopoCalcR\n" + "".join("  %s\n" % q.split("=")[1] for q in a.avec if "=" in q) + "endmap\n\n" + t2[t2.rfind("endsurvey"):]
    open(rac + "_dessin.th", "w", encoding="utf8").write(t)
    p = rac + "_dessin.thconfig"
    if not os.path.exists(p):
        open(p, "w", encoding="utf8").write(thconfig(os.path.basename(rac) + "_dessin.th", "M-Dessin@" + m[1], a.cs, "Outputs/Dessin"))


if __name__ == "__main__":
    main()
