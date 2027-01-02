"""MEI (Music Encoding Initiative) reading and writing.

Phase 1 writes the facsimile: one <surface> per page with its working image
(and a link to the untouched original), and one <zone> per region, with the
region's rotation in MEI's own @rotate attribute (degrees clockwise).

Outside XML is read with a guarded parser: no DTDs, no entities, no network.
"""

from __future__ import annotations

import functools
import logging
import re
from importlib import resources
from urllib.parse import quote, unquote

from lxml import etree

from . import __version__
from .errors import InputRejected, ProjectDamaged
from .model import BOOL_SYMBOL_ATTRS, ProjectData
from .vocab import LICENCES

MEI_NS = "http://www.music-encoding.org/ns/mei"
XML_NS = "http://www.w3.org/XML/1998/namespace"
MEI_VERSION = "5.1"
_GEN_RE = re.compile(r"^project-generation:(\d{1,12})$")
log = logging.getLogger("lodovico.mei")


def _m(tag: str) -> str:
    return f"{{{MEI_NS}}}{tag}"


def _xid(el, value: str) -> None:
    el.set(f"{{{XML_NS}}}id", value)


def _fmt_num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:.4f}".rstrip("0").rstrip(".")


def _uri(rel: str) -> str:
    """Project-relative path -> valid URI reference (spaces, %, non-ASCII escaped)."""
    return quote(rel, safe="/")


def build(data: ProjectData) -> bytes:
    nsmap = {None: MEI_NS}
    root = etree.Element(_m("mei"), nsmap=nsmap)
    root.set("meiversion", MEI_VERSION)
    head = etree.SubElement(root, _m("meiHead"))
    fd = etree.SubElement(head, _m("fileDesc"))
    ts = etree.SubElement(fd, _m("titleStmt"))
    etree.SubElement(ts, _m("title")).text = data.title or "Untitled Lodovico project"
    piece = data.piece
    if piece.composer:
        resp = etree.SubElement(ts, _m("respStmt"))
        who = etree.SubElement(resp, _m("persName"))
        who.set("role", "composer")
        who.text = piece.composer
    ps = etree.SubElement(fd, _m("pubStmt"))
    av = etree.SubElement(ps, _m("availability"))
    etree.SubElement(av, _m("useRestrict")).text = data.rights
    piece_bits = _piece_bits(data.piece)
    if data.corrections or data.rejections or piece_bits:
        ns = etree.SubElement(fd, _m("notesStmt"))
    if piece_bits:
        an = etree.SubElement(ns, _m("annot"))
        an.set("type", "lodovico-piece")
        for key, val in piece_bits:
            p_el = etree.SubElement(an, _m("p"))
            p_el.set("type", key)
            p_el.text = val
    for j in data.rejections:
        # a suggestion the person rejected (so it is not suggested again)
        an = etree.SubElement(ns, _m("annot"))
        an.set("type", f"lodovico-rejected kind:{j.kind} x:{j.x} y:{j.y} w:{j.w} h:{j.h}"
               + (f" origin:{j.origin}" if j.origin else ""))
        an.set("label", j.page_id)
        if j.rejected:
            p_el = etree.SubElement(an, _m("p"))
            p_el.set("type", "created")
            p_el.text = j.rejected
    if data.corrections:
        # Editorial corrections (sic/corr). The recognised, diplomatic content is never altered;
        # each correction is an annotation pointing at the zones it concerns.
        for c in data.corrections:
            an = etree.SubElement(ns, _m("annot"))
            _xid(an, c.id)
            an.set("type", f"lodovico-correction {c.type} {c.status}"
                   + (f" interval:{c.interval:+d}" if c.interval is not None else "")
                   + (f" origin:{c.origin}" if c.origin else ""))
            an.set("label", c.page_id)
            if c.targets:
                an.set("plist", " ".join(f"#{t}" for t in c.targets))
            for key in ("sic", "corr", "resp", "note", "created"):
                val = getattr(c, key)
                if val:
                    p_el = etree.SubElement(an, _m("p"))
                    p_el.set("type", key)
                    p_el.text = val
    manifests = []
    for p in data.pages:
        if p.iiif and p.iiif.manifest and p.iiif.manifest not in manifests:
            manifests.append(p.iiif.manifest)
    with_rights = [s for s in data.sources if s.rights is not None]
    if manifests or with_rights:
        sd = etree.SubElement(fd, _m("sourceDesc"))
        for src in with_rights:
            r = src.rights
            src_el = etree.SubElement(sd, _m("source"))
            _xid(src_el, f"rights-{src.id}")
            bibl = etree.SubElement(src_el, _m("bibl"))
            etree.SubElement(bibl, _m("title")).text = src.original_name
            av_el = etree.SubElement(bibl, _m("availability"))
            ur = etree.SubElement(av_el, _m("useRestrict"))
            ur.set("type", f"licence:{r.licence}")
            ur.text = "; ".join(x for x in (LICENCES.get(r.licence, {}).get("name", r.licence), r.attribution,
                                            "commercial use allowed" if r.allows_commercial()
                                            else "non-commercial use only", r.note) if x)
            # the same facts again, one per element, so that a rebuild from the MEI restores them exactly
            for key, val in (("attribution", r.attribution), ("note", r.note),
                             ("commercial", "default" if r.commercial is None else str(r.commercial).lower())):
                if val:
                    el = etree.SubElement(av_el, _m("useRestrict"))
                    el.set("type", f"lodovico-{key}")
                    el.text = val
            for kind, url in (("licence", r.licence_url), ("source", r.source_url)):
                if url:
                    ptr = etree.SubElement(bibl, _m("ptr"))
                    ptr.set("target", url)
                    ptr.set("type", kind)
        for i, murl in enumerate(manifests, 1):
            src_el = etree.SubElement(sd, _m("source"))
            _xid(src_el, f"iiif-manifest-{i}")
            bibl = etree.SubElement(src_el, _m("bibl"))
            etree.SubElement(bibl, _m("title")).text = "IIIF manifest"
            ptr = etree.SubElement(bibl, _m("ptr"))
            ptr.set("target", murl)
            ptr.set("type", "iiif-manifest")
    enc = etree.SubElement(head, _m("encodingDesc"))
    ai = etree.SubElement(enc, _m("appInfo"))
    app = etree.SubElement(ai, _m("application"))
    _xid(app, "lodovico")
    app.set("version", __version__)
    etree.SubElement(app, _m("name")).text = "Lodovico"
    etree.SubElement(app, _m("p")).text = f"project-generation:{data.generation}"
    etree.SubElement(app, _m("p")).text = f"project-id:{data.project_id}"

    music = etree.SubElement(root, _m("music"))
    if data.pages:
        fac = etree.SubElement(music, _m("facsimile"))
        sources = {s.id: s for s in data.sources}
        by_page: dict[str, list] = {}
        for r in data.regions:
            by_page.setdefault(r.page_id, []).append(r)
        for p in data.pages:
            s = etree.SubElement(fac, _m("surface"))
            _xid(s, p.id)
            s.set("label", p.label)
            s.set("ulx", "0")
            s.set("uly", "0")
            s.set("lrx", str(p.width))
            s.set("lry", str(p.height))
            g = etree.SubElement(s, _m("graphic"))
            g.set("target", _uri(p.image))
            g.set("width", f"{p.width}px")
            g.set("height", f"{p.height}px")
            g.set("type", "working" + (f" turned:{p.turned}" if p.turned else ""))
            src = sources.get(p.source_id)
            if src is not None:
                og = etree.SubElement(s, _m("graphic"))
                frag = f"#page={p.index_in_source + 1}"
                og.set("target", f"{_uri(src.stored)}{frag}")
                og.set("type", "original")
                og.set("label", src.original_name)
            if p.iiif and p.iiif.image:
                ig = etree.SubElement(s, _m("graphic"))
                ig.set("target", p.iiif.image)
                ig.set("type", "iiif-image")
            if p.iiif and p.iiif.canvas:
                cg = etree.SubElement(s, _m("graphic"))
                cg.set("target", p.iiif.canvas)
                cg.set("type", "iiif-canvas")
                if p.iiif.canvas_label:
                    cg.set("label", p.iiif.canvas_label)
            for r in by_page.get(p.id, []):
                z = etree.SubElement(s, _m("zone"))
                _xid(z, r.id)
                z.set("ulx", str(r.x))
                z.set("uly", str(r.y))
                z.set("lrx", str(r.x + r.w))
                z.set("lry", str(r.y + r.h))
                if r.rotate:
                    z.set("rotate", _fmt_num(r.rotate))
                tokens = [r.kind]
                if r.status == "suggested":
                    tokens.append("suggested")
                if r.cls:
                    tokens.append(f"cls:{r.cls}")
                if r.confidence is not None:
                    tokens.append(f"conf:{r.confidence:g}")
                if r.origin:
                    tokens.append(f"origin:{r.origin}")
                # corrections by the person (provenance: when, and what the reader had said)
                if r.pos is not None:
                    tokens.append(f"pos:{r.pos}")
                for spec in BOOL_SYMBOL_ATTRS:
                    flag = getattr(r, spec["field"])
                    if flag is not None:
                        tokens.append(spec["mei"] + ":" + ("yes" if flag else "no"))
                if r.edited:
                    tokens.append(f"edited:{r.edited}")
                if r.was:
                    tokens.append(f"was:{r.was}")
                if r.intent:
                    tokens.append(f"intent:{r.intent}")
                if r.clef_change:
                    tokens.append("clef-change")
                if r.ligature:
                    tokens.append(f"ligature:{r.ligature}")
                z.set("type", " ".join(tokens))
                if r.label:
                    z.set("label", r.label)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _piece_bits(piece) -> list[tuple[str, str]]:
    """The piece fields worth keeping, in a stable order. Empty ones are left out."""
    if piece is None:
        return []
    rows = []
    for key in ("composer", "parts", "part", "imprint", "year", "place", "library", "shelfmark", "notes"):
        val = getattr(piece, key, None)
        if val is None or val == "":
            continue
        rows.append((key, str(val)))
    return rows


def _safe_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                           dtd_validation=False, huge_tree=False, remove_comments=True,
                           remove_pis=True)


def parse_safe(data: bytes, what: str = "the MEI file"):
    """Parse untrusted XML. Rejects DTDs/entities outright (MEI never needs them)."""
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in data.lower():
        raise InputRejected(f"{what} contains a DOCTYPE or entity declaration, which Lodovico refuses "
                            "for safety (it is a known way to attack programs that read XML).")
    try:
        return etree.fromstring(data, parser=_safe_parser())
    except etree.XMLSyntaxError as e:
        raise ProjectDamaged(f"{what} is not well-formed XML and could not be read.",
                             detail=repr(e)) from None
    except ValueError as e:
        raise ProjectDamaged(f"{what} could not be read.", detail=repr(e)) from None


@functools.lru_cache(maxsize=1)
def _schema():
    ref = resources.files("lodovico") / "schema" / "mei-all-5.1.rng"
    with resources.as_file(ref) as path:
        return etree.RelaxNG(etree.parse(str(path), parser=_safe_parser()))


def schema_errors(data: bytes) -> list[str]:
    """Check MEI against the official MEI 5.1 schema. Returns a list of problems (empty = valid)."""
    try:
        doc = parse_safe(data)
    except (InputRejected, ProjectDamaged) as e:
        return [e.message]
    try:
        schema = _schema()
    except Exception as e:  # noqa: BLE001
        log.warning("MEI schema unavailable: %r", e)
        return []
    if schema.validate(doc):
        return []
    return [f"line {err.line}: {err.message}" for err in list(schema.error_log)[:20]]


def generation_of(data: bytes) -> int | None:
    try:
        doc = parse_safe(data)
    except Exception:  # noqa: BLE001
        return None
    for p in doc.iterfind(f".//{_m('application')}/{_m('p')}"):
        m = _GEN_RE.match((p.text or "").strip())
        if m:
            return int(m.group(1))
    return None


def facsimile_from_mei(data: bytes) -> dict:
    """Pull pages and regions out of an MEI file, for recovering a damaged project.

    Returns plain dictionaries; the caller re-checks them against the model.
    """
    doc = parse_safe(data)
    title_el = doc.find(f".//{_m('titleStmt')}/{_m('title')}")
    out: dict = {"title": (title_el.text or "") if title_el is not None else "",
                 "pages": [], "regions": [], "project_id": None, "piece": {}}
    who = doc.find(f".//{_m('titleStmt')}/{_m('respStmt')}/{_m('persName')}")
    if who is not None and (who.get("role") == "composer") and (who.text or "").strip():
        out["piece"]["composer"] = who.text.strip()
    for p in doc.iterfind(f".//{_m('application')}/{_m('p')}"):
        t = (p.text or "").strip()
        if t.startswith("project-id:"):
            out["project_id"] = t.split(":", 1)[1]
    manifests = [p.get("target") for p in doc.iterfind(f".//{_m('ptr')}") if p.get("type") == "iiif-manifest"]
    out["corrections"] = []
    out["rejections"] = []
    for an in doc.iterfind(f".//{_m('notesStmt')}/{_m('annot')}"):
        toks = (an.get("type") or "").split()
        if toks and toks[0] == "lodovico-piece":
            for p_el in an.iterfind(_m("p")):
                key = p_el.get("type") or ""
                if key not in ("composer", "parts", "part", "imprint", "year", "place", "library", "shelfmark", "notes"):
                    continue
                text = (p_el.text or "").strip()
                if not text:
                    continue
                if key == "parts":
                    try:
                        out["piece"]["parts"] = int(text)
                    except ValueError:
                        pass
                else:
                    out["piece"][key] = text
            continue
        if toks and toks[0] == "lodovico-rejected":
            j: dict = {"page_id": an.get("label", "")}
            for t in toks[1:]:
                if t.startswith("kind:"):
                    j["kind"] = t[5:]
                elif t.startswith("origin:"):
                    j["origin"] = t[7:]
                elif t[:2] in ("x:", "y:", "w:", "h:"):
                    try:
                        j[t[0]] = int(t[2:])
                    except ValueError:
                        pass
            p_el = an.find(_m("p"))
            if p_el is not None and p_el.get("type") == "created":
                j["rejected"] = p_el.text or ""
            out["rejections"].append(j)
            continue
        if not toks or toks[0] != "lodovico-correction":
            continue
        c: dict = {"id": an.get(f"{{{XML_NS}}}id"), "page_id": an.get("label", ""),
                   "targets": [t[1:] for t in (an.get("plist") or "").split() if t.startswith("#")]}
        rest = toks[1:]
        if rest:
            c["type"] = rest[0]
        if len(rest) > 1:
            c["status"] = rest[1]
        for t in rest[2:]:
            if t.startswith("interval:"):
                try:
                    c["interval"] = int(t[9:])
                except ValueError:
                    pass
            elif t.startswith("origin:"):
                c["origin"] = t[7:]
        for p_el in an.iterfind(_m("p")):
            if p_el.get("type") in ("sic", "corr", "resp", "note", "created"):
                c[p_el.get("type")] = p_el.text or ""
        out["corrections"].append(c)
    out["rights"] = {}
    for src_el in doc.iterfind(f".//{_m('sourceDesc')}/{_m('source')}"):
        xid = src_el.get(f"{{{XML_NS}}}id") or ""
        if not xid.startswith("rights-"):
            continue
        rights: dict = {}
        for ur in src_el.iterfind(f".//{_m('useRestrict')}"):
            t = ur.get("type") or ""
            if t.startswith("licence:"):
                rights["licence"] = t[8:]
            elif t in ("lodovico-attribution", "lodovico-note"):
                rights[t.split("-", 1)[1]] = ur.text or ""
            elif t == "lodovico-commercial":
                rights["commercial"] = {"true": True, "false": False}.get((ur.text or "").strip())
        for ptr in src_el.iterfind(f".//{_m('ptr')}"):
            if ptr.get("type") == "licence":
                rights["licence_url"] = ptr.get("target")
            elif ptr.get("type") == "source":
                rights["source_url"] = ptr.get("target")
        out["rights"][xid[7:]] = rights
    for s in doc.iterfind(f".//{_m('surface')}"):
        sid = s.get(f"{{{XML_NS}}}id")
        working = original = None
        iiif: dict = {}
        for g in s.iterfind(_m("graphic")):
            t = g.get("type")
            if t == "original":
                original = unquote(g.get("target") or "")
            elif t == "iiif-image":
                iiif["image"] = g.get("target")
            elif t == "iiif-canvas":
                iiif["canvas"] = g.get("target")
                iiif["canvas_label"] = g.get("label", "")
            else:
                working = working or g
        turned = 0
        if working is not None:
            for t in (working.get("type") or "").split():
                if t.startswith("turned:") and t[7:] in ("90", "180", "270"):
                    turned = int(t[7:])
        if iiif and len(manifests) == 1:
            iiif["manifest"] = manifests[0]
        try:
            page = {"id": sid, "label": s.get("label", ""), "width": int(s.get("lrx")),
                    "height": int(s.get("lry")),
                    "image": unquote(working.get("target") or "") if working is not None else None,
                    "original": original, "iiif": iiif or None, "turned": turned}
        except (TypeError, ValueError):
            continue
        out["pages"].append(page)
        for z in s.iterfind(_m("zone")):
            try:
                ulx, uly = int(z.get("ulx")), int(z.get("uly"))
                lrx, lry = int(z.get("lrx")), int(z.get("lry"))
                reg = {"id": z.get(f"{{{XML_NS}}}id"), "page_id": sid, "x": ulx, "y": uly,
                       "w": lrx - ulx, "h": lry - uly, "rotate": float(z.get("rotate", "0")),
                       "label": z.get("label", ""), "kind": "music"}
                for i, tok in enumerate((z.get("type") or "music").split()):
                    if i == 0:
                        reg["kind"] = tok
                    elif tok == "suggested":
                        reg["status"] = "suggested"
                    elif tok.startswith("cls:"):
                        cls = tok[4:]
                        reg["cls"] = "accid.sharp" if cls == "accid.dblsharp" else "accid.flat" if cls == "accid.dblflat" else cls
                    elif tok.startswith("conf:"):
                        reg["confidence"] = float(tok[5:])
                    elif tok.startswith("origin:"):
                        reg["origin"] = tok[7:]
                    elif tok.startswith("pos:"):
                        reg["pos"] = int(tok[4:])
                    elif any(tok in (spec["mei"] + ":yes", spec["mei"] + ":no") for spec in BOOL_SYMBOL_ATTRS):
                        spec = next(s for s in BOOL_SYMBOL_ATTRS if tok.startswith(s["mei"] + ":"))
                        reg[spec["field"]] = tok == spec["mei"] + ":yes"
                    elif tok.startswith("edited:"):
                        reg["edited"] = tok[7:]
                    elif tok.startswith("was:"):
                        reg["was"] = tok[4:]
                    elif tok.startswith("intent:") and tok[7:] in ("reading", "emendation"):
                        reg["intent"] = tok[7:]
                    elif tok == "clef-change":
                        reg["clef_change"] = True
                    elif tok.startswith("ligature:"):
                        reg["ligature"] = tok[9:]
                out["regions"].append(reg)
            except (TypeError, ValueError):
                continue
    return out
