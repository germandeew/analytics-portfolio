"""Render the two portfolio BPMN models from their actual BPMNDI, offline.

Standard library only. Run this file to rebuild SVGs and index.html beside it;
--check validates/render-checks inputs in memory without changing any files.
"""
from __future__ import annotations

import argparse
import hashlib
import html
from math import hypot
from pathlib import Path
import re
import xml.etree.ElementTree as ET

B = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
D = "{http://www.omg.org/spec/BPMN/20100524/DI}"
C = "{http://www.omg.org/spec/DD/20100524/DC}"
I = "{http://www.omg.org/spec/DD/20100524/DI}"
S = "http://www.w3.org/2000/svg"
ET.register_namespace("", S)
MODELS = (
    ("hr-sourcing", "Подбор кандидатов через Telegram",
     "Ретроспективная BPMN-модель подтверждённого Telegram-кейса поиска кандидатов."),
    ("training", "Обучение и адаптация аналитиков",
     "Новая BPMN-схема обучения аналитиков на основе описанного опыта BRANDPOL."),
)
NOTICE = (
    "Подготовлено с AI 16.12.2026. Обе BPMN-схемы ретроспективные и созданы сейчас "
    "по описанным реальным кейсам: Telegram-подбор кандидатов и обучение аналитиков "
    "в BRANDPOL. Это не подтверждает самостоятельное описание этих процессов "
    "в BPMN в прошлом."
)


def node(parent, tag, **attrs):
    return ET.SubElement(parent, "{" + S + "}" + tag,
                         {k.replace("_", "-"): str(v) for k, v in attrs.items()})


def bounds(element):
    return tuple(float(element.attrib[k]) for k in ("x", "y", "width", "height"))


def lines_for(text, width, font):
    """Conservative wrapping, including long Russian words and explicit newlines."""
    limit = max(3, int(width / (font * .59)))
    result = []
    for paragraph in text.splitlines() or [text]:
        line = ""
        for word in paragraph.split():
            while len(word) > limit:
                if line:
                    result.append(line)
                    line = ""
                result.append(word[:limit])
                word = word[limit:]
            if len(line) + len(word) + bool(line) > limit:
                result.append(line)
                line = word
            else:
                line = (line + " " + word).strip()
        if line:
            result.append(line)
    return result


class Renderer:
    def __init__(self, path, title, description):
        self.source = path.read_bytes()
        self.model = ET.fromstring(self.source)
        self.elements = {e.attrib["id"]: e for e in self.model.iter()
                         if e.tag.startswith(B) and "id" in e.attrib}
        planes = self.model.findall(".//" + D + "BPMNPlane")
        if len(planes) != 1:
            raise ValueError(f"{path.name}: expected one BPMNDI plane, got {len(planes)}")
        self.shapes = planes[0].findall(D + "BPMNShape")
        self.edges = planes[0].findall(D + "BPMNEdge")
        if not self.shapes:
            raise ValueError(f"{path.name}: BPMNDI has no shapes")
        self.prefix = path.stem
        self.extents = []
        self.svg = ET.Element("{" + S + "}svg", {"role": "img",
            "aria-labelledby": self.prefix + "-title " + self.prefix + "-description"})
        node(self.svg, "title", id=self.prefix + "-title").text = title
        node(self.svg, "desc", id=self.prefix + "-description").text = description + " " + NOTICE
        node(self.svg, "metadata").text = (
            f"Source: models/{path.name}; SHA-256: {hashlib.sha256(self.source).hexdigest()}; "
            "Geometry: original BPMNDI; no BPMN model changes.")
        defs = node(self.svg, "defs")
        for name, fill in (("arrow", "#334155"), ("message", "white")):
            marker = node(defs, "marker", id=self.prefix + "-" + name,
                          markerWidth=10, markerHeight=9, refX=9, refY=4.5,
                          orient="auto", markerUnits="userSpaceOnUse")
            node(marker, "path", d="M 1 1 L 9 4.5 L 1 8 Z", fill=fill,
                 stroke="#334155", stroke_width=1.2)
        self.layer = node(self.svg, "g", stroke_linejoin="round", stroke_linecap="round")

    def track(self, box):
        x, y, w, h = box
        self.extents.append((x, y, x + w, y + h))

    def reference(self, di):
        key = di.get("bpmnElement")
        if key not in self.elements:
            raise ValueError(f"Missing BPMN element for DI reference: {key}")
        return key, self.elements[key]

    def text(self, parent, value, box, font=13, background=False, rotate=False):
        if not value.strip():
            return
        x, y, w, h = box
        available_w, available_h = (h - 12, w - 8) if rotate else (w - 12, h - 8)
        while True:
            lines = lines_for(value, available_w, font)
            if len(lines) * font * 1.24 <= available_h or font <= 10:
                break
            font -= .5
        height = len(lines) * font * 1.24
        # Track the actual text extent even when an external DI label is short.
        actual = (x, y + (h - height) / 2 - 2, w, height + 4)
        if not rotate:
            self.track(actual)
        if background:
            node(parent, "rect", x=actual[0], y=actual[1], width=w,
                 height=actual[3], rx=3, fill="white", opacity=.96)
        attrs = {"font_family": "Segoe UI, DejaVu Sans, Arial, sans-serif",
                 "font_size": font, "fill": "#172b43", "text_anchor": "middle"}
        if rotate:
            attrs["transform"] = f"rotate(-90 {x+w/2:g} {y+h/2:g})"
        text = node(parent, "text", **attrs)
        cx, cy = x + w / 2, y + h / 2
        for i, line in enumerate(lines):
            node(text, "tspan", x=cx,
                 y=cy + (i - (len(lines) - 1) / 2) * font * 1.24 + font * .34).text = line

    def label(self, di, value, fallback):
        label = di.find(D + "BPMNLabel/" + C + "Bounds")
        self.text(self.layer, value, bounds(label) if label is not None else fallback,
                  font=12, background=True)

    def task_icon(self, g, kind, x, y):
        icon = node(g, "g", transform=f"translate({x+9:g} {y+8:g})",
                    stroke="#334155", stroke_width=1.25, fill="none")
        if kind == "userTask":
            node(icon, "circle", cx=8, cy=4, r=3)
            node(icon, "path", d="M 2 17 V 12 Q 2 8 8 8 Q 14 8 14 12 V 17 M 5 17 V 12 M 11 17 V 12")
        elif kind in {"receiveTask", "sendTask"}:
            node(icon, "rect", x=0, y=1, width=17, height=12,
                 fill="#334155" if kind == "sendTask" else "white")
            node(icon, "path", d="M 0 1 L 8.5 8 L 17 1",
                 stroke="white" if kind == "sendTask" else "#334155")
        elif kind == "serviceTask":
            node(icon, "circle", cx=8, cy=8, r=5)
            node(icon, "circle", cx=8, cy=8, r=2)
            for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                node(icon, "line", x1=8 + dx * 5, y1=8 + dy * 5,
                     x2=8 + dx * 8, y2=8 + dy * 8)
        elif kind == "manualTask":
            node(icon, "path", d="M 2 11 L 2 8 L 5 8 L 5 2 L 8 2 L 8 7 L 15 7 L 16 11 L 13 17 L 6 17 Z")
        elif kind in {"scriptTask", "businessRuleTask"}:
            node(icon, "rect", x=1, y=1, width=14, height=16)
            for v in (5, 9, 13):
                node(icon, "line", x1=4, y1=v, x2=12, y2=v)

    def shape(self, di):
        key, semantic = self.reference(di)
        kind = semantic.tag.removeprefix(B)
        box = di.find(C + "Bounds")
        if box is None:
            raise ValueError(f"{key}: no DI bounds")
        x, y, w, h = bounds(box)
        if w <= 0 or h <= 0:
            raise ValueError(f"{key}: nonpositive DI bounds")
        self.track((x, y, w, h))
        name = semantic.get("name", "")
        g = node(self.layer, "g", data_bpmn_id=key, data_bpmn_type=kind)
        node(g, "title").text = name or kind
        if kind in {"participant", "lane"}:
            node(g, "rect", x=x, y=y, width=w, height=h,
                 fill="#f2f6fb" if kind == "participant" else "#fbfdff", stroke="#a5b4c6", stroke_width=1.3)
            node(g, "line", x1=x+36, y1=y, x2=x+36, y2=y+h, stroke="#a5b4c6")
            self.text(g, name, (x, y, 36, h), font=12, rotate=True)
        elif kind.endswith("Task") or kind in {"task", "subProcess", "callActivity"}:
            node(g, "rect", x=x, y=y, width=w, height=h, rx=10,
                 fill="white", stroke="#4b6584", stroke_width=3 if kind == "callActivity" else 1.7)
            self.task_icon(g, kind, x, y)
            marker = kind not in {"task", "subProcess", "callActivity"}
            self.text(g, name, (x+5, y+(24 if marker else 5), w-10, h-(32 if marker else 10)))
            loop = semantic.find(B + "multiInstanceLoopCharacteristics")
            if loop is not None:
                for d in (-4, 0, 4):
                    if loop.get("isSequential") == "true":
                        node(g, "line", x1=x+w/2-5, y1=y+h-10+d, x2=x+w/2+5,
                             y2=y+h-10+d, stroke="#334155")
                    else:
                        node(g, "line", x1=x+w/2+d, y1=y+h-15, x2=x+w/2+d,
                             y2=y+h-5, stroke="#334155")
            elif kind == "subProcess" and di.get("isExpanded") != "true":
                node(g, "rect", x=x+w/2-6, y=y+h-16, width=12, height=12, fill="white", stroke="#334155")
                node(g, "path", d=f"M {x+w/2-4} {y+h-10} h 8 M {x+w/2} {y+h-14} v 8", stroke="#334155")
        elif kind.endswith("Event"):
            cx, cy, r = x+w/2, y+h/2, min(w, h)/2
            node(g, "circle", cx=cx, cy=cy, r=r, fill="white", stroke="#334155",
                 stroke_width=3.5 if kind == "endEvent" else 1.7,
                 **({"stroke_dasharray": "4 3"} if semantic.get("cancelActivity") == "false" else {}))
            if kind not in {"startEvent", "endEvent"}:
                node(g, "circle", cx=cx, cy=cy, r=max(1, r-4), fill="none", stroke="#334155", stroke_width=1.2)
            if semantic.find(B + "messageEventDefinition") is not None:
                node(g, "rect", x=cx-9, y=cy-6, width=18, height=12, fill="white", stroke="#334155")
                node(g, "path", d=f"M {cx-9} {cy-6} L {cx} {cy+1} L {cx+9} {cy-6}", fill="none", stroke="#334155")
            elif semantic.find(B + "timerEventDefinition") is not None:
                node(g, "circle", cx=cx, cy=cy, r=r*.55, fill="white", stroke="#334155")
                node(g, "path", d=f"M {cx} {cy-r*.4} V {cy} L {cx+r*.3} {cy+r*.2}", fill="none", stroke="#334155", stroke_width=1.5)
            elif semantic.find(B + "terminateEventDefinition") is not None:
                node(g, "circle", cx=cx, cy=cy, r=r*.57, fill="#334155")
            self.label(di, name, (x-30, y+h+7, w+60, 38))
        elif kind in {"exclusiveGateway", "parallelGateway", "inclusiveGateway"}:
            cx, cy = x+w/2, y+h/2
            node(g, "polygon", points=f"{cx},{y} {x+w},{cy} {cx},{y+h} {x},{cy}", fill="#fff9e8", stroke="#766443", stroke_width=1.7)
            if kind == "exclusiveGateway":
                path = f"M {cx-7} {cy-8} L {cx+7} {cy+8} M {cx+7} {cy-8} L {cx-7} {cy+8}"
            else:
                path = f"M {cx-10} {cy} H {cx+10} M {cx} {cy-10} V {cy+10}"
            if kind == "inclusiveGateway":
                node(g, "circle", cx=cx, cy=cy, r=10, fill="none", stroke="#766443", stroke_width=2)
            else:
                node(g, "path", d=path, fill="none", stroke="#766443", stroke_width=2.3)
            self.label(di, name, (x-40, y+h+6, w+80, 38))
        elif kind == "textAnnotation":
            node(g, "path", d=f"M {x+12} {y} H {x} V {y+h} H {x+12}", fill="none", stroke="#64748b")
            self.text(g, semantic.findtext(B + "text", ""), (x+12, y, w-12, h), font=12)
        else:
            raise ValueError(f"{key}: unsupported BPMN shape type {kind}")

    def default_slash(self, flow_id, source_id, points):
        source = next((s for s in self.shapes if s.get("bpmnElement") == source_id), None)
        if source is None:
            raise ValueError(f"{flow_id}: default-flow source has no DI shape")
        blocked = [bounds(source.find(C + "Bounds"))]
        blocked.extend(bounds(b) for item in self.shapes + self.edges
                       for b in item.findall(D + "BPMNLabel/" + C + "Bounds"))
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            length = hypot(x2-x1, y2-y1)
            if length < 20:
                continue
            ux, uy = (x2-x1)/length, (y2-y1)/length
            for distance in (12, 18, 24, 32, 48):
                if distance > length-7:
                    continue
                cx, cy = x1+ux*distance, y1+uy*distance
                dx, dy = 5*(ux+uy), 5*(uy-ux)
                left, top = cx-abs(dx)-2, cy-abs(dy)-2
                right, bottom = cx+abs(dx)+2, cy+abs(dy)+2
                if any(left < x+w+5 and right > x-5 and top < y+h+5 and bottom > y-5
                       for x, y, w, h in blocked):
                    continue
                node(self.layer, "line", x1=cx-dx, y1=cy-dy, x2=cx+dx, y2=cy+dy,
                     stroke="#334155", stroke_width=2.2,
                     data_bpmn_default=flow_id, data_bpmn_source=source_id)
                self.track((left, top, right-left, bottom-top))
                return
        raise ValueError(f"{flow_id}: no clear default-marker position outside source/labels")

    def edge(self, di):
        key, semantic = self.reference(di)
        kind = semantic.tag.removeprefix(B)
        if kind not in {"sequenceFlow", "messageFlow", "association"}:
            raise ValueError(f"{key}: unsupported BPMN edge type {kind}")
        points = [(float(p.attrib["x"]), float(p.attrib["y"])) for p in di.findall(I + "waypoint")]
        if len(points) < 2:
            raise ValueError(f"{key}: fewer than two DI waypoints")
        for x, y in points:
            self.track((x-5, y-5, 10, 10))
        attrs = {"points": " ".join(f"{x:g},{y:g}" for x, y in points),
                 "fill": "none", "stroke": "#334155", "stroke_width": 1.6,
                 "data_bpmn_id": key, "data_bpmn_type": kind}
        if kind != "sequenceFlow":
            attrs["stroke_dasharray"] = "7 5" if kind == "messageFlow" else "2 4"
        if kind != "association" or semantic.get("associationDirection") in {"One", "Both"}:
            attrs["marker_end"] = f"url(#{self.prefix}-{'message' if kind == 'messageFlow' else 'arrow'})"
        node(self.layer, "polyline", **attrs)
        source = self.elements.get(semantic.get("sourceRef"))
        if kind == "sequenceFlow" and source is not None and source.get("default") == key:
            self.default_slash(key, semantic.attrib["sourceRef"], points)
        if kind == "messageFlow":
            node(self.layer, "circle", cx=points[0][0], cy=points[0][1], r=3, fill="white", stroke="#334155")
        if semantic.get("name"):
            mid = points[len(points)//2]
            self.label(di, semantic.attrib["name"], (mid[0]-58, mid[1]-31, 116, 28))

    def render(self):
        containers = [s for s in self.shapes if self.reference(s)[1].tag in {B+"participant", B+"lane"}]
        containers.sort(key=lambda s: bounds(s.find(C+"Bounds"))[2] * bounds(s.find(C+"Bounds"))[3], reverse=True)
        for shape in containers:
            self.shape(shape)
        for edge in self.edges:
            self.edge(edge)
        for shape in self.shapes:
            if shape not in containers:
                self.shape(shape)
        left, top = min(b[0] for b in self.extents)-32, min(b[1] for b in self.extents)-32
        right, bottom = max(b[2] for b in self.extents)+32, max(b[3] for b in self.extents)+32
        self.svg.set("viewBox", f"{left:g} {top:g} {right-left:g} {bottom-top:g}")
        self.svg.set("width", f"{right-left:g}")
        self.svg.set("height", f"{bottom-top:g}")
        self.svg.set("style", "background:white")
        result = ET.tostring(self.svg, encoding="unicode")
        ET.fromstring(result)
        return result


def index_html(rendered):
    cards = []
    for slug, title, description, svg in rendered:
        cards.append(f'''<section class="card" aria-labelledby="{slug}-heading">
<div class="card-head"><div><p class="eyebrow">BPMN 2.0 · {'HR sourcing' if slug == 'hr-sourcing' else 'Learning'}</p>
<h2 id="{slug}-heading">{html.escape(title)}</h2><p>{html.escape(description)}</p></div>
<nav aria-label="Файлы модели"><a class="button" href="./{slug}.svg" target="_blank" rel="noopener">Открыть SVG крупно ↗</a>
<a class="button secondary" href="./models/{slug}.bpmn" download>Скачать .bpmn</a></nav></div>
<div class="preview" tabindex="0" aria-label="Предпросмотр схемы; на узком экране доступна прокрутка">{svg}</div>
<p class="hint">Предпросмотр подстроен под ширину экрана. Откройте SVG отдельно для увеличения средствами браузера.</p></section>''')
    return '''<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BPMN — подбор и обучение аналитиков</title><style>
:root{color-scheme:light;font:16px/1.6 "Segoe UI",Arial,sans-serif;color:#172b43;background:#f2f5fa}
*{box-sizing:border-box}body{margin:0}main{max-width:1520px;margin:auto;padding:40px 24px 24px}
header{max-width:1020px;margin-bottom:32px}.eyebrow{font-size:.76rem;letter-spacing:.13em;text-transform:uppercase;font-weight:700;color:#526b88;margin:0 0 8px}
h1{font-size:clamp(2rem,4vw,3.2rem);line-height:1.15;letter-spacing:-.035em;margin:8px 0 20px}h2{font-size:1.5rem;line-height:1.3;margin:0 0 10px}
p{margin:0 0 12px}.notice{border-left:3px solid #718db0;padding:12px 18px;background:#e8eef7;border-radius:0 8px 8px 0;font-size:.94rem}
.card{background:white;border:1px solid #dce4ef;border-radius:16px;margin:0 0 28px;overflow:hidden;box-shadow:0 6px 24px #172b4307}
.card-head{padding:24px;display:flex;justify-content:space-between;gap:24px;align-items:flex-start}.card-head>div{max-width:900px}
.card-head p:not(.eyebrow){color:#52657d;font-size:.96rem}nav{display:flex;gap:8px;flex-wrap:wrap;flex-shrink:0;max-width:370px}
a{color:#244d82}.button{display:inline-block;text-decoration:none;background:#244d82;color:white;padding:10px 14px;border:1px solid #244d82;border-radius:8px;font-size:.85rem;font-weight:600;white-space:nowrap}
.secondary{background:white;color:#244d82;border-color:#c5d3e4}a:focus-visible,.preview:focus-visible{outline:3px solid #8eafe0;outline-offset:3px}
.preview{overflow:auto;border-top:1px solid #e6ecf4;border-bottom:1px solid #e6ecf4;background:white;padding:12px}
.preview>svg{display:block;width:100%;height:auto;min-width:800px}.hint{font-size:.82rem;color:#63758a;padding:12px 24px;margin:0}
footer{font-size:.85rem;color:#63758a;padding:0 0 24px}@media(max-width:850px){main{padding:24px 12px}.card-head{display:block;padding:18px}nav{margin-top:16px;max-width:none}.hint{padding:12px 18px}}
</style></head><body><main><header><p class="eyebrow">Портфолио · модели процессов</p>
<h1>Подбор кандидатов.<br>Обучение аналитиков.</h1><p>Две BPMN-модели с дорожками ответственности, событиями и условиями переходов. Геометрия взята из BPMNDI исходных файлов.</p>
<p class="notice">''' + html.escape(NOTICE) + '''</p></header>''' + "\n".join(cards) + '''
<footer>Автономные файлы: внешние скрипты, шрифты, CDN и сетевые обращения не используются. Исходные BPMN доступны рядом с каждой схемой.</footer>
</main></body></html>\n'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Render-check without writing files")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    rendered = []
    for slug, title, description in MODELS:
        path = root / "models" / (slug + ".bpmn")
        if not path.is_file():
            raise SystemExit(f"Waiting for model: models/{path.name}")
        renderer = Renderer(path, title, description)
        svg = renderer.render()
        rendered.append((slug, title, description, svg))
        print(f"{path.name}: {len(renderer.shapes)} shapes, {len(renderer.edges)} edges, SVG XML valid")
    page = index_html(rendered)
    if not args.check:
        for slug, _, _, svg in rendered:
            (root / (slug + ".svg")).write_text(svg + "\n", encoding="utf-8")
        (root / "index.html").write_text(page, encoding="utf-8")
        print("Written: hr-sourcing.svg, training.svg, index.html")


if __name__ == "__main__":
    main()
