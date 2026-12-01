// Small time-series charts for the Nexus pages: one y-scale per chart (never
// two), a fixed 10-minute window ending now, 2 px lines, a recessive grid, a
// legend when there are two series, and a crosshair tooltip on hover/touch.
// Colours come from CSS variables (--series, --series-2) so dark and light
// each use their own validated steps. Text is set with textContent only.
"use strict";

(function () {
  const NS = "http://www.w3.org/2000/svg";
  const W = 330, H = 120, PAD = { l: 34, r: 8, t: 8, b: 18 }, WINDOW = 600;

  function svg(tag, attrs) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    return node;
  }
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function fmt(v, digits) { return v == null ? "—" : Number(v).toFixed(digits); }

  class NexusChart {
    // spec: { title, unit, digits, max(values, context) -> number,
    //         series: [{ key, label, color }] }   (one or two series)
    constructor(host, spec) {
      this.spec = spec;
      this.box = el("div", "chart");
      this.now = el("span", "now");
      this.box.append(this.now, el("div", "title", spec.title));
      if (spec.series.length > 1) {
        const legend = el("div", "legend");
        for (const s of spec.series) {
          const item = el("span", "legend-item");
          const swatch = el("span", "swatch");
          swatch.style.background = s.color;
          item.append(swatch, s.label);
          legend.append(item);
        }
        this.box.append(legend);
      }
      this.svg = svg("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img",
                              "aria-label": spec.title + " over the last 10 minutes" });
      this.grid = svg("g");
      this.paths = spec.series.map(s => svg("path", {
        fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round",
        "stroke-linecap": "round", "vector-effect": "non-scaling-stroke" }));
      this.cross = svg("line", { stroke: "var(--muted)", "stroke-width": 1, "vector-effect": "non-scaling-stroke",
                                 visibility: "hidden" });
      this.dots = spec.series.map(s => svg("circle", { r: 4, fill: s.color, stroke: "var(--surface)",
                                                       "stroke-width": 2, visibility: "hidden" }));
      const hit = svg("rect", { x: PAD.l, y: 0, width: W - PAD.l - PAD.r, height: H, fill: "transparent" });
      this.svg.append(this.grid, ...this.paths, this.cross, ...this.dots, hit);
      this.tip = el("div", "tip");
      this.box.append(this.svg, this.tip);
      host.append(this.box);
      const move = ev => this.hover(ev);
      hit.addEventListener("pointermove", move);
      hit.addEventListener("pointerdown", move);
      hit.addEventListener("pointerleave", () => this.hide());
      this.t = []; this.cols = [];
    }

    draw(t, columns, context) {
      // t: unix seconds; columns: one array of values per series (null = gap)
      const spec = this.spec, all = columns.flat().filter(v => v != null);
      const max = Math.max(spec.max(all, context) || 1, 1e-9);
      const end = t.length ? t[t.length - 1] : 0;
      const x = i => PAD.l + Math.max(0, (t[i] - (end - WINDOW)) / WINDOW) * (W - PAD.l - PAD.r);
      const y = v => PAD.t + (1 - Math.min(v, max) / max) * (H - PAD.t - PAD.b);
      this.t = t; this.cols = columns; this.x = x; this.y = y;
      this.grid.replaceChildren();
      for (const frac of [0, 0.5, 1]) {
        const v = max * frac, yy = y(v);
        this.grid.append(svg("line", { x1: PAD.l, x2: W - PAD.r, y1: yy, y2: yy, stroke: "var(--grid)",
                                       "stroke-width": 1, "vector-effect": "non-scaling-stroke" }));
        const label = svg("text", { x: PAD.l - 5, y: yy + 3, "text-anchor": "end", class: "axis" });
        label.textContent = fmt(v, max < 10 && v % 1 ? 1 : 0);
        this.grid.append(label);
      }
      for (const [txt, xx, anchor] of [["−10 min", PAD.l, "start"], ["now", W - PAD.r, "end"]]) {
        const label = svg("text", { x: xx, y: H - 4, "text-anchor": anchor, class: "axis" });
        label.textContent = txt;
        this.grid.append(label);
      }
      columns.forEach((vals, si) => {
        let d = "", pen = false;
        vals.forEach((v, i) => {
          if (v == null) { pen = false; return; }
          d += (pen ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1);
          pen = true;
        });
        this.paths[si].setAttribute("d", d);
      });
      const last = columns.map(vals => vals.length ? vals[vals.length - 1] : null);
      this.now.textContent = "now " + last.map((v, i) =>
        (spec.series.length > 1 ? spec.series[i].label.toLowerCase() + " " : "") + fmt(v, spec.digits) + spec.unit
      ).join(" · ");
    }

    hover(ev) {
      if (!this.t.length) return;
      const box = this.svg.getBoundingClientRect();
      const vx = (ev.clientX - box.left) / box.width * W;
      let best = 0;
      this.t.forEach((_, i) => { if (Math.abs(this.x(i) - vx) < Math.abs(this.x(best) - vx)) best = i; });
      const bx = this.x(best);
      this.cross.setAttribute("x1", bx); this.cross.setAttribute("x2", bx);
      this.cross.setAttribute("y1", PAD.t); this.cross.setAttribute("y2", H - PAD.b);
      this.cross.setAttribute("visibility", "visible");
      this.cols.forEach((vals, si) => {
        const v = vals[best];
        if (v == null) { this.dots[si].setAttribute("visibility", "hidden"); return; }
        this.dots[si].setAttribute("cx", bx); this.dots[si].setAttribute("cy", this.y(v));
        this.dots[si].setAttribute("visibility", "visible");
      });
      const spec = this.spec;
      this.tip.textContent = new Date(this.t[best] * 1000).toLocaleTimeString() + " · " +
        this.cols.map((vals, si) => (spec.series.length > 1 ? spec.series[si].label + " " : "") +
                      fmt(vals[best], spec.digits) + spec.unit).join(" · ");
      this.tip.style.display = "block";
      const chartBox = this.box.getBoundingClientRect();
      const left = box.left - chartBox.left + bx / W * box.width;
      this.tip.style.left = Math.min(Math.max(4, left - this.tip.offsetWidth / 2),
                                     chartBox.width - this.tip.offsetWidth - 4) + "px";
      this.tip.style.top = (box.top - chartBox.top - 4) + "px";
    }

    hide() {
      this.cross.setAttribute("visibility", "hidden");
      for (const d of this.dots) d.setAttribute("visibility", "hidden");
      this.tip.style.display = "none";
    }
  }

  window.NexusChart = NexusChart;
})();
