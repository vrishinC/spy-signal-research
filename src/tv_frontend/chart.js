"use strict";

// Chart model. Keep timestamps in UTC, including during DST transitions.
function timeLabels(timeZone) {
  const format = (options) => {
    const formatter = new Intl.DateTimeFormat("en-US", {timeZone, hourCycle: "h23", ...options});
    return t => formatter.format(t * 1000);
  };
  const date = {month: "short", day: "numeric"};
  const time = {hour: "2-digit", minute: "2-digit"};
  const labels = [format({year: "numeric"}), format({month: "short"}), format(date), format(time)];
  return {
    tick: (t, type) => (labels[type] || labels[3])(t),
    axis: format({...date, year: "numeric", ...time}),
    event: format({...date, year: "numeric", ...time, second: "2-digit", timeZoneName:"short"}),
  };
}

// Do not let the line renderer connect sparse forecasts across missed runs.
function style(line) {
  const color = line.color;
  const probability = /probab/i.test(line.pane);
  const options = {color, lastValueVisible: false, priceLineVisible: false};
  if (line.volume) options.priceFormat = {type: "volume"};
  if (line.kind === "histogram") return ["HistogramSeries", options];
  if (probability) {
    return ["LineSeries", {...options, lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: 2.6}];
  }
  if (line.kind === "area") {
    return ["AreaSeries", {...options, lineColor: color, lineWidth: 2, topColor: color, bottomColor: "transparent"}];
  }
  return ["LineSeries", {...options, lineWidth: line.pane === "price" ? 1 : 2}];
}

// Only replace a series for an initial load, a historical change or a rewind.
function reconcile(series, before, after) {
  let i = 0;
  while (i < before.length && i < after.length) {
    const a = before[i], b = after[i];
    if (a.time !== b.time || a.value !== b.value || a.color !== b.color ||
        a.close !== b.close || a.open !== b.open || a.high !== b.high || a.low !== b.low) break;
    i++;
  }
  if (!before.length || i < before.length - 1 || (i < before.length && before[i].time !== after[i]?.time)) {
    series.setData(after);
  } else {
    for (; i < after.length; i++) series.update(after[i]);
  }
}

// Preserve a panned viewport by timestamp even when the oldest bars roll off.
function viewport(range, previous, next) {
  if (!range || !previous.length || !next.length) return null;
  const following = range.to >= previous.length - 1;
  const i = Math.min(previous.length - 1, Math.max(0, Math.round((range.from + range.to) / 2)));
  const index = next.indexOf(previous[i]);
  if (!following && index < 0) return null;
  const offset = following ? next.length - previous.length : index - i;
  return {from: range.from + offset, to: range.to + offset};
}

function labelLane(placed, left, right, top, height) {
  const base = Math.max(14, top - 6);
  return [base, base - 18, base + 18, base - 36, base + 36].find(y =>
    y >= 14 && y <= height - 5 && !placed.some(([l, r, t]) =>
      Math.abs(t - y) < 18 && left < r + 8 && right + 8 > l));
}

function paneWeight(name) {
  if (name === "price") return 3.2;
  return /probab/i.test(name) ? 1.65 : 1;
}

if (typeof module !== "undefined") {
  module.exports = {timeLabels, style, reconcile, viewport, labelLane, paneWeight};
} else {
  connect();
}

function connect() {
  const $ = id => document.getElementById(id);
  const plot = $("plot"), terminal = $("terminal"), choose = $("choose"), tip = $("tooltip");
  const TV = window.LightweightCharts;
  const teal = "#36d8b1", red = "#ff7885";
  const kinds = {
    equityUp:["↑",teal,"Buy SPY"], equityDown:["↓",red,"Sell SPY"],
    longCall:["BC",teal,"Buy call"], longPut:["BP",red,"Buy put"],
    covered:["SC","#ffa44e","Covered call"], secured:["SP","#7dbfff","Secured put"],
    bullCall:["C+",teal,"Bull call"], bearPut:["P−",red,"Bear put"],
    bullPut:["PC","#7dbfff","Put credit"], bearCall:["CC","#ffa44e","Call credit"],
    exit:["EXIT","#d199ff","Close"], profit:["TP","#d199ff","Take profit"], stop:["SL","#d199ff","Stop"],
    hold:["H","#aecee9","Hold"],wait:["WAIT","#ffd361","No trade"], unavailable:["–","#a9b8ce","Unavailable"],
    correct:["✓",teal,"Correct"], incorrect:["×",red,"Incorrect"],
    bull: ["▲", teal, "Bullish"], bear: ["▼", red, "Bearish"], neutral: ["◆", "#ffd361", "Neutral"],
    abstain: ["●", "#a9b8ce", "Abstain"], pattern: ["✦", "#c7a4ff", "Pattern"],
    buy: ["B", "#87f2e6", "Sim buy"], sell: ["S", "#ffb997", "Sim sell"],
    decision: ["□", "#7fc2ff", "Decision"], open: ["O", "#87bcff", "Open"], close: ["C", "#c6d5ea", "Close"]
  };
  const nyDay = new Intl.DateTimeFormat("en-CA", {timeZone: "America/New_York"});
  let chart, price, data, labels, series = [], shape, timeline = [], hoverTime, selected;
  let bars, hits = [], separators = [], invalidators = [], enlarged = false;
  function send(type, fields) {
    parent.postMessage({isStreamlitMessage: true, type: "streamlit:" + type, ...fields}, location.origin);
  }
  const priceText = v => Number.isFinite(v) ? v.toFixed(2) : "—";
  const number = new Intl.NumberFormat("en-US", {maximumFractionDigits: 4});
  const numeric = v => Number.isFinite(v) ? number.format(v) : "—";

  function token(element, text, color) {
    const child = document.createElement("span");
    child.textContent = text;
    if (color) child.style.color = color;
    element.appendChild(child);
  }
  function quote(t) {
    const b = bars.get(t);
    return labels.axis(t) + (b ?
      "   O " + priceText(b.open) + "   H " + priceText(b.high) + "   L " + priceText(b.low) +
      "   C " + priceText(b.close) + "   V " + numeric(b.volume) : "   No candle");
  }
  function legend(t) {
    hoverTime = t;
    const stamp = t ?? data.candles.at(-1).time, b = bars.get(stamp);
    $("values").replaceChildren();
    token($("values"), labels.axis(stamp));
    if (b) {
      const color = b.close >= b.open ? teal : red;
      for (const k of ["open","high","low","close"]) {
        token($("values"), k[0].toUpperCase() + " " + priceText(b[k]), color);
      }
      token($("values"), "V " + numeric(b.volume));
    } else token($("values"), "No candle");
    $("overlays").replaceChildren();
    for (const line of series) {
      if (line.pane === "price") token($("overlays"), line.name + "  " + numeric(line.values.get(stamp)), line.color);
    }
  }

  // Series primitives share native coordinates, so markers scale, pan and export with the candles.
  function layer(owner, draw, order = "top") {
    const renderer = {draw: target => target.useMediaCoordinateSpace(({context, mediaSize}) => {
      context.save();
      draw(context, mediaSize.width, mediaSize.height);
      context.restore();
    })};
    const views = [{zOrder: () => order, renderer: () => renderer}];
    owner.attachPrimitive({
      attached: ({requestUpdate}) => invalidators.push(requestUpdate),
      paneViews: () => views
    });
  }

  function background(ctx, width, height) {
    const x = t => chart.timeScale().timeToCoordinate(t);
    const y = v => price.priceToCoordinate(v);
    for (const block of data.regimeBands || []) {
      const a=x(block.start), b=x(block.end);
      if (a!==null && b!==null) {
        ctx.fillStyle=block.color;
        ctx.fillRect(a,0,b-a,height);
      }
    }
    ctx.setLineDash([3, 4]);
    ctx.strokeStyle = "#405575";
    ctx.beginPath();
    for (const t of separators) {
      const a = x(t);
      if (a === null || a < 0 || a > width) continue;
      ctx.moveTo(a, 0);
      ctx.lineTo(a, height);
    }
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.font = "600 11px system-ui";
    const labelsAt = [];
    for (const zone of data.zones || []) {
      const a = x(zone.start), b = x(zone.end);
      if (a === null || b === null || b < 0 || a > width) continue;
      const top = y(zone.high), bottom = y(zone.low);
      const tail = y(zone.endHigh ?? zone.high), base = y(zone.endLow ?? zone.low);
      if ([top, bottom, tail, base].includes(null)) continue;
      ctx.beginPath();
      ctx.moveTo(a, top); ctx.lineTo(b, tail); ctx.lineTo(b, base); ctx.lineTo(a, bottom); ctx.closePath();
      ctx.fillStyle = ctx.strokeStyle = zone.color || "#b297ff";
      ctx.globalAlpha = 0.10; ctx.fill();
      ctx.globalAlpha = 0.8; ctx.stroke();
      if (!zone.label || Math.max(bottom, base) < 0 || Math.min(top, tail) > height) continue;
      const left = Math.max(5, a), right = left + ctx.measureText(zone.label).width;
      if (right > width - 5) continue;
      const labelY = labelLane(labelsAt, left, right, top, height);
      if (labelY !== undefined) labelsAt.push([left, right, labelY, zone]);
    }
    ctx.globalAlpha = 1;
    for (const [left, right, y, zone] of labelsAt) {
      ctx.fillStyle = "#0a101aed";
      ctx.fillRect(left - 3, y - 12, right - left + 6, 16);
      ctx.fillStyle = zone.color || "#b297ff";
      ctx.fillText(zone.label, left, y);
    }
  }

  function events(ctx, width, height) {
    hits = [];
    ctx.font = "bold 13px system-ui";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#0a1322";
    const slots = new Map();
    for (const e of data.events) {
      const x = chart.timeScale().timeToCoordinate(e.anchor);
      if (x === null || x < 0 || x > width) continue;
      const bar = bars.get(e.anchor);
      const below = ["bull","buy","decision","open","equityUp","longCall","bullCall","bullPut"].includes(e.kind);
      const slot = e.anchor + ":" + below;
      const row = slots.get(slot) || 0;
      slots.set(slot, row + 1);
      const base = bar ? price.priceToCoordinate(below ? bar.low : bar.high) : height / 2;
      if (base === null || base < 0 || base > height) continue;
      let y=base+(below ? 1 : -1)*(14+16*row);
      const [symbol, color] = kinds[e.kind] || kinds.abstain;
      const radius=ctx.measureText(symbol).width/2+3;
      y=Math.max(10,Math.min(height-10,y));
      const clashes=() => hits.some(h => Math.abs(h.x-x)<radius+h.radius && Math.abs(h.y-y)<15);
      if (clashes()) {
        const first=y;
        for(let n=1;n<=4;n++){
          y=first+(below ? 1 : -1)*16*n;
          if(y<9 || y>height-9 || Math.abs(y-base)>75) {y=first;break;}
          if(!clashes()) break;
        }
        if(clashes() && selected!==e.id) continue;
      }
      ctx.fillStyle = color;
      ctx.strokeText(symbol, x, y); ctx.fillText(symbol, x, y);
      if (selected === e.id) {
        ctx.save(); ctx.lineWidth = 1; ctx.strokeStyle = color;
        ctx.beginPath(); ctx.arc(x, y, 9, 0, Math.PI * 2); ctx.stroke(); ctx.restore();
      }
      hits.push({x, y, e, radius});
    }
  }

  function subpane(owner, pane) {
    if (/probab/i.test(pane)) {
      layer(owner, (ctx, width, height) => {
        const band = data.probabilityBand;
        if (band) {
          const a = owner.priceToCoordinate(band.high), b = owner.priceToCoordinate(band.low);
          if (a !== null && b !== null) {
            ctx.fillStyle = "#ffd36115"; ctx.fillRect(0, a, width, b - a);
          }
        }
        ctx.fillStyle = "#9eb0cc27";
        for (const e of data.events) {
          if (e.kind !== "abstain") continue;
          const x = chart.timeScale().timeToCoordinate(e.anchor);
          if (x !== null) ctx.fillRect(x - 2, 0, 4, height);
        }
      }, "bottom");
    }
    layer(owner, (ctx, width) => {
      ctx.font = "600 11px system-ui";
      let x = 10;
      const stamp = hoverTime ?? data.candles.at(-1).time;
      for (const line of series) {
        if (line.pane !== pane) continue;
        const text = line.name + "  " + numeric(line.values.get(stamp));
        const w = ctx.measureText(text).width + 12;
        if (x + w > width && x > 10) break;
        ctx.fillStyle = "#0a1322db"; ctx.fillRect(x - 4, 1, w, 18);
        ctx.fillStyle = line.color; ctx.fillText(text, x, 14);
        x += w;
      }
    });
  }

  function locate(p) {
    if (p.paneIndex || !p.point) return;
    let nearest, distance = 11;
    for (const h of hits) {
      const d = Math.hypot(h.x - p.point.x, h.y - p.point.y);
      if (d <= distance) { nearest = h.e; distance = d; }
    }
    return nearest;
  }
  function describe(e) {
    return e.name + " · " + labels.event(e.time) + (e.detail ? "\n" + e.detail : "");
  }
  function inspect(e, focus = false) {
    selected = e?.id;
    choose.value = selected || "";
    $("detail").textContent = e ? describe(e) : "";
    $("detail").hidden = !e;
    if (focus && e) {
      const scale = chart.timeScale(), range = scale.getVisibleLogicalRange();
      const i = scale.timeToIndex(e.anchor);
      if (range && i !== null && (i < range.from || i > range.to)) {
        const half = (range.to - range.from) / 2;
        scale.setVisibleLogicalRange({from: i - half, to: i + half});
      }
    }
    invalidators[0]?.();
  }
  function selectEvent(e, focus) {
    inspect(e, focus);
    send("setComponentValue", {value: e?.id || "", dataType: "json"});
  }
  choose.onchange = () => selectEvent(data.events.find(e => e.id === choose.value), true);

  function crosshair(p) {
    if (!data.candles.length) return;
    if (p.time !== hoverTime) legend(p.time);
    const e = locate(p);
    tip.hidden = !!p.paneIndex || !p.point || (!e && !p.time);
    if (tip.hidden) return;
    tip.textContent = e ? describe(e).slice(0, 400) : quote(p.time);
    const right = p.point.x < plot.clientWidth / 2;
    tip.style.left = Math.max(4, Math.min(plot.clientWidth - tip.offsetWidth - 4,
      p.point.x + (right ? 16 : -tip.offsetWidth - 16))) + "px";
    tip.style.top = plot.offsetTop + Math.max(4, Math.min(plot.clientHeight - tip.offsetHeight,
      p.point.y + 14)) + "px";
  }

  function create() {
    chart = TV.createChart(plot, {
      autoSize: true,
      layout: {
        attributionLogo: true, background: {type: TV.ColorType.Solid, color: "#0a1322"},
        textColor: "#a7bcd4", fontSize: 11, fontFamily: "system-ui",
        panes: {enableResize: true, separatorColor: "#293d56", separatorHoverColor: "#75b4ff"}
      },
      grid: {vertLines: {color: "#142237"}, horzLines: {color: "#192940"}},
      rightPriceScale: {borderColor: "#253850", minimumWidth: 65},
      localization: {timeFormatter: t => labels.axis(t)},
      timeScale: {
        timeVisible: true, secondsVisible: false, rightOffset: 3, borderColor: "#253850",
        tickMarkFormatter: (t,type) => labels.tick(t,type), minBarSpacing: 0.2,
        shiftVisibleRangeOnNewBar: false, lockVisibleTimeRangeOnResize: true
      },
      crosshair: {mode: TV.CrosshairMode.Normal, vertLine: {color:"#7491b3"}, horzLine: {color:"#7491b3"}}
    });
    price = chart.addSeries(TV.CandlestickSeries, {
      upColor: teal, downColor: red, wickUpColor: teal, wickDownColor: red, borderVisible: false,
      priceLineVisible: true, priceLineStyle: TV.LineStyle.Dashed, priceLineWidth: 1
    });
    price.priceScale().applyOptions({scaleMargins: {top: 0.16, bottom: 0.18}});
    layer(price, background, "bottom");
    layer(price, events);
    chart.subscribeCrosshairMove(crosshair);
    chart.subscribeClick(p => {
      const e = locate(p);
      if (e) selectEvent(e, false);
    });
  }
  function reset() {
    if (!chart) return;
    chart.panes().forEach((_,i) => chart.priceScale("right",i).setAutoScale(true));
    const width = Math.max(30, Math.floor(plot.clientWidth / 9));
    const end = timeline.length + 2;
    chart.timeScale().setVisibleLogicalRange({from: end - Math.min(width, Math.max(18, end + 1)), to: end});
  }
  function zoom(factor, pan = 0) {
    const range = chart?.timeScale().getVisibleLogicalRange();
    if (!range) return;
    const w = range.to - range.from;
    const to = range.to + pan * w;
    chart.timeScale().setVisibleLogicalRange({from: to - w * factor, to});
  }
  $("minus").onclick = () => zoom(1.25);
  $("plus").onclick = () => zoom(0.8);
  $("reset").onclick = reset;
  plot.onkeydown = e => {
    const keys = {ArrowLeft: () => zoom(1,-0.2), ArrowRight: () => zoom(1,0.2),
      Home: reset, "+": () => zoom(0.8), "-": () => zoom(1.25)};
    if (keys[e.key]) { e.preventDefault(); keys[e.key](); }
  };

  function size() {
    if (!chart) return;
    const min = 260 + (chart.panes().length - 1) * 100;
    plot.style.height = document.fullscreenElement ? "0px" :
      Math.max(min, enlarged ? 950 : (data.height || 560)) + "px";
    plot.style.minHeight = document.fullscreenElement ? "240px" : min + "px";
    $("expand").textContent = document.fullscreenElement || enlarged ? "Restore" : "Expand";
  }
  document.addEventListener("fullscreenchange", size);
  $("expand").onclick = async () => {
    if (document.fullscreenElement) await document.exitFullscreen();
    else if (enlarged) enlarged = false;
    else {
      try { await terminal.requestFullscreen(); }
      catch { enlarged = true; }
    }
    size();
  };
  new ResizeObserver(() => {
    if (!document.fullscreenElement) send("setFrameHeight", {height: Math.ceil(terminal.getBoundingClientRect().height)});
  }).observe(terminal);

  function download(blob, ext) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = data.symbol + "-" + data.timeframe + "." + ext;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }
  $("png").onclick = () => {
    if (!chart) return;
    const canvas = chart.takeScreenshot(true, false);
    const ctx = canvas.getContext("2d");
    ctx.scale(canvas.width / plot.clientWidth, canvas.height / plot.clientHeight);
    ctx.fillStyle = "#0a1322e8"; ctx.fillRect(0, 0, 335, 19);
    ctx.fillStyle = "#cee4ff"; ctx.font = "11px system-ui";
    ctx.fillText($("title").textContent + "   " + $("zone").textContent + "   ·   TradingView Lightweight Charts™", 7, 14);
    canvas.toBlob(blob => { if (blob) download(blob, "png"); });
  };
  $("csv").onclick = () => {
    const range = chart?.timeScale().getVisibleRange();
    if (!range) return;
    const fields = ["open","high","low","close","volume"];
    const indicators = series.filter(s => !s.volume);
    const names = indicators.map(s => '"' + s.name.replace(/^[\s=+@-]/, "_").replaceAll('"', '""') + '"');
    const rows = [["time_utc", ...fields, ...names].join(",")];
    for (const time of timeline) {
      if (time < range.from || time > range.to) continue;
      const b = bars.get(time);
      rows.push([new Date(time * 1000).toISOString(), ...fields.map(k => b?.[k]),
        ...indicators.map(s => s.values.get(time))].join(","));
    }
    download(new Blob([rows.join("\r\n")], {type:"text/csv"}), "csv");
  };

  function dispose() {
    chart?.remove();
    chart = price = undefined;
    series = []; timeline = []; hits = []; invalidators = []; priceRows = [];
    selected = hoverTime = undefined;
  }

  function render(next) {
    const old = data;
    const inputs = [...(next.lines || [])];
    if (next.volume) {
      inputs.unshift({
        pane: "Volume", name: "Volume", color: "#afc9e8", kind: "histogram", volume: true,
        data: next.candles.map(b => b.volume == null ? {time: b.time} :
          {time: b.time, value: b.volume, color: b.close >= b.open ? "#268e83" : "#c5586d"})
      });
    }
    const layout = JSON.stringify(inputs.map(l => [l.pane, l.name, l.color, l.kind]));
    const fresh = !chart || next.id !== old?.id;
    const needsReset = fresh || next.reset !== old?.reset;
    const range = chart?.timeScale().getVisibleLogicalRange();
    const previous = timeline;
    const rebuild = fresh || shape !== layout;
    if (rebuild || !next.candles.length) dispose();
    shape = layout;
    data = next;
    const tz = data.timezone || "America/New_York";
    labels = timeLabels(tz);
    $("zone").textContent = tz === "UTC" ? "UTC" : "ET";
    $("title").textContent = data.symbol + "  ·  " + data.timeframe;
    $("count").textContent = number.format(data.candles.length) + " bars";
    plot.hidden = !data.candles.length;
    tip.hidden = true;
    $("empty").hidden = !plot.hidden;
    $("events").hidden = !data.events.length;
    if (plot.hidden) {
      $("empty").textContent = "No completed candles in this range.";
      $("values").replaceChildren(); $("overlays").replaceChildren();
      $("detail").hidden = true;
      return;
    }
    bars = new Map(data.candles.map(b => [b.time, b]));
    separators = [];
    let day;
    for (const t of bars.keys()) {
      const session = nyDay.format(t * 1000);
      if (day && day !== session) separators.push(t);
      day = session;
    }
    if (separators.length >= bars.size - 1) separators = [];

    const extra = new Set(data.events.filter(e => !bars.has(e.anchor)).map(e => e.anchor));
    const candles = [...data.candles, ...Array.from(extra, time => ({time}))];
    const times = new Set(candles.map(c => c.time));
    const panes = ["price"];
    if (!chart) create();
    if (tz !== old?.timezone) {
      chart.applyOptions({localization: {timeFormatter: t => labels.axis(t)},
        timeScale: {tickMarkFormatter: (t, type) => labels.tick(t, type)}});
    }
    reconcile(price, priceRows, candles);
    priceRows = candles;
    inputs.forEach((line, i) => {
      if (!panes.includes(line.pane)) panes.push(line.pane);
      const pane = panes.indexOf(line.pane);
      if (!series[i]) {
        const [kind, options] = style(line);
        const owner = chart.addSeries(TV[kind], options, pane);
        if (pane && !series.some(s => s.pane === line.pane)) {
          owner.priceScale().applyOptions({scaleMargins: {top: 0.26, bottom: line.volume ? 0 : 0.10}});
          subpane(owner, line.pane);
        }
        series[i] = {...line, owner, data: []};
      }
      const s = series[i];
      const rows = line.data.map(p => p.value == null ? {time: p.time} : p);
      for (const p of rows) times.add(p.time);
      s.values = new Map(rows.map(p => [p.time, p.value]));
      reconcile(s.owner, s.data, rows);
      s.data = rows;
    });
    timeline = [...times].sort((a,b) => a-b);
    if (rebuild) chart.panes().forEach((pane,i) => pane.setStretchFactor(paneWeight(panes[i])));
    size();
    const preserved = viewport(range, previous, timeline);
    if (needsReset || !preserved) reset();
    else chart.timeScale().setVisibleLogicalRange(preserved);
    legend(timeline.includes(hoverTime) ? hoverTime : undefined);

    choose.replaceChildren(new Option("Inspect events (" + data.events.length + ")", ""));
    $("key").replaceChildren();
    const used = new Set(data.events.map(e => e.kind));
    for (const [kind,[glyph,color,name]] of Object.entries(kinds)) {
      if (used.has(kind)) token($("key"), glyph + "  " + name, color);
    }
    for (const e of [...data.events].reverse()) {
      choose.add(new Option(labels.event(e.time) + "  " + e.name, e.id));
    }
    if (data.followLatest) selected=undefined;
    inspect(data.events.find(e => e.id === selected));
  }
  let priceRows = [];
  window.addEventListener("message", e => {
    if (e.source !== parent || e.origin !== location.origin || e.data?.type !== "streamlit:render") return;
    try {
      render(e.data.args.payload);
    } catch (error) {
      dispose(); priceRows = [];
      plot.hidden = true;
      $("empty").hidden = false;
      $("empty").textContent = "Chart unavailable. " + error.message;
    }
  });
  send("componentReady", {apiVersion: 1});
}
