/* Tiny dependency-free SVG charts: bars, donut and radar. Data comes from data-* attributes. */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  function el(name, attrs, parent, text) {
    var n = document.createElementNS(NS, name);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (text !== undefined) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }
  function short(s, n) { return s.length > n ? s.slice(0, n - 1) + "…" : s; }

  function bars(box, labels, values, h) {
    var W = 520, H = h, pl = 28, pb = 24, pt = 18, max = Math.max.apply(null, values.concat([1]));
    var step = Math.max(1, Math.ceil(max / 4)); max = step * 4;
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": "Bar chart" }, box);
    for (var g = 0; g <= 4; g++) {
      var y = pt + (H - pt - pb) * (1 - g / 4);
      el("line", { x1: pl, x2: W, y1: y, y2: y, "class": "ch-grid" }, svg);
      el("text", { x: pl - 6, y: y + 4, "text-anchor": "end" }, svg, String(g * step));
    }
    var slot = (W - pl) / values.length, bw = Math.min(46, slot * 0.58);
    values.forEach(function (v, i) {
      var bh = (H - pt - pb) * (v / max), x = pl + slot * i + (slot - bw) / 2, y = H - pb - bh;
      var r = el("rect", { x: x, y: y, width: bw, height: Math.max(bh, 0), rx: 5, "class": "ch-bar" + (i === values.length - 1 ? " last" : "") }, svg);
      el("title", {}, r, labels[i] + ": " + v);
      if (v) el("text", { x: x + bw / 2, y: y - 5, "text-anchor": "middle", "class": "ch-val" }, svg, String(v));
      el("text", { x: x + bw / 2, y: H - 6, "text-anchor": "middle" }, svg, labels[i]);
    });
  }

  function donut(box, labels, values, colors) {
    var total = values.reduce(function (a, b) { return a + b; }, 0);
    var svg = el("svg", { viewBox: "0 0 200 200", role: "img", "aria-label": "Donut chart", style: "max-width:230px;margin:0 auto" }, box);
    var R = 72, C = 2 * Math.PI * R, off = 0;
    el("circle", { cx: 100, cy: 100, r: R, fill: "none", stroke: "var(--surface-2)", "stroke-width": 30 }, svg);
    if (total) values.forEach(function (v, i) {
      var len = C * v / total;
      var c = el("circle", { cx: 100, cy: 100, r: R, fill: "none", stroke: colors[i] || "#5B3DF5", "stroke-width": 30,
        "stroke-dasharray": len + " " + (C - len), "stroke-dashoffset": -off, transform: "rotate(-90 100 100)" }, svg);
      el("title", {}, c, labels[i] + ": " + v);
      off += len;
    });
    el("text", { x: 100, y: 102, "text-anchor": "middle", style: "font:700 26px var(--display);fill:var(--text)" }, svg, String(total));
    el("text", { x: 100, y: 120, "text-anchor": "middle" }, svg, "loans");
    var legend = document.createElement("div"); legend.className = "legend";
    labels.slice(0, 8).forEach(function (l, i) {
      var s = document.createElement("span"), d = document.createElement("i"), t = document.createElement("em"), b = document.createElement("b");
      d.style.background = colors[i] || "#5B3DF5"; t.textContent = short(l, 20); t.style.fontStyle = "normal"; b.textContent = values[i];
      s.appendChild(d); s.appendChild(t); s.appendChild(b); legend.appendChild(s);
    });
    box.appendChild(legend);
  }

  function radar(box, labels, values, color) {
    var W = 460, H = 330, cx = W / 2, cy = H / 2 + 4, R = 105, n = labels.length;
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": "Genre affinity radar" }, box);
    var pt = function (i, f) { var a = -Math.PI / 2 + 2 * Math.PI * i / n; return [cx + Math.cos(a) * R * f, cy + Math.sin(a) * R * f]; };
    [0.25, 0.5, 0.75, 1].forEach(function (f) {
      el("polygon", { points: labels.map(function (_, i) { return pt(i, f).join(","); }).join(" "), fill: "none", "class": "ch-grid" }, svg);
    });
    labels.forEach(function (l, i) {
      var p = pt(i, 1), q = pt(i, 1.14);
      el("line", { x1: cx, y1: cy, x2: p[0], y2: p[1], "class": "ch-grid" }, svg);
      var anchor = Math.abs(q[0] - cx) < 8 ? "middle" : (q[0] > cx ? "start" : "end");
      el("text", { x: q[0], y: q[1] + 4, "text-anchor": anchor }, svg, short(l, 18));
    });
    var pts = values.map(function (v, i) { return pt(i, Math.max(v, 6) / 100); });
    el("polygon", { points: pts.map(function (p) { return p.join(","); }).join(" "), fill: color, "fill-opacity": 0.28, stroke: color, "stroke-width": 2.5, "stroke-linejoin": "round" }, svg);
    pts.forEach(function (p) { el("circle", { cx: p[0], cy: p[1], r: 4.5, fill: color, stroke: "#fff", "stroke-width": 1.5 }, svg); });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".chart[data-type]").forEach(function (box) {
      try {
        var d = box.dataset, labels = JSON.parse(d.labels || "[]"), values = JSON.parse(d.values || "[]");
        if (d.dark) box.classList.add("dark");
        if (d.type === "bars") bars(box, labels, values, parseInt(d.h || "180", 10));
        else if (d.type === "donut") donut(box, labels, values, JSON.parse(d.colors || "[]"));
        else if (d.type === "radar") radar(box, labels, values, d.color || "#5B3DF5");
      } catch (e) { /* a bad chart must never break the page */ }
    });
  });
})();
