"use client";

import { Hand, Maximize, MousePointer2, PaintBucket, PenLine, Ruler, ZoomIn, ZoomOut } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { pageImage, type PageInfo, type Room } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { CAT_COLOR, cx, IconButton, Spinner } from "./ui";

export type Tool = "select" | "pan" | "calibrate" | "fill" | "draw";

interface Props {
  page: PageInfo;
  rooms: Room[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  tool: Tool;
  setTool: (t: Tool) => void;
  onCalibrate: (p1: number[], p2: number[]) => void;
  onFill: (x: number, y: number) => void;
  onDraw: (poly: number[][]) => void;
  onEditPolygon: (roomId: string, poly: number[][]) => void;
  busy?: boolean;
  preview?: number[][] | null;
}

type View = { s: number; tx: number; ty: number };

function centroid(poly: number[][]): number[] {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x0, y0] = poly[i];
    const [x1, y1] = poly[(i + 1) % poly.length];
    const f = x0 * y1 - x1 * y0;
    a += f;
    cx += (x0 + x1) * f;
    cy += (y0 + y1) * f;
  }
  if (Math.abs(a) < 1e-9) return poly[0] ?? [0, 0];
  return [cx / (3 * a), cy / (3 * a)];
}

export function Viewer(p: Props) {
  const { t, n } = useI18n();
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>({ s: 1, tx: 0, ty: 0 });
  const viewRef = useRef(view);
  viewRef.current = view;
  const [imgLoaded, setImgLoaded] = useState(false);
  const [pts, setPts] = useState<number[][]>([]); // calibrate / draw points
  const [cursor, setCursor] = useState<number[] | null>(null);
  const [editPoly, setEditPoly] = useState<{ id: string; poly: number[][]; idx: number } | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const gesture = useRef<{ kind: "pan" | "pinch" | "vertex" | "tap"; sx: number; sy: number; view: View; dist?: number; mid?: number[]; moved: boolean } | null>(null);

  const W = p.page.width, H = p.page.height;

  const fit = useCallback(
    (toRooms = false) => {
      const el = box.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      let [x0, y0, x1, y1] = [0, 0, W, H];
      const pts = toRooms ? p.rooms.flatMap((rm) => rm.polygon ?? []) : [];
      if (pts.length) {
        const xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]);
        const m = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) * 0.08;
        [x0, y0, x1, y1] = [Math.min(...xs) - m, Math.min(...ys) - m, Math.max(...xs) + m, Math.max(...ys) + m];
      }
      const s = Math.min(r.width / (x1 - x0), r.height / (y1 - y0)) * 0.94;
      setView({ s, tx: (r.width - (x1 - x0) * s) / 2 - x0 * s, ty: (r.height - (y1 - y0) * s) / 2 - y0 * s });
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [W, H, p.rooms.length > 0],
  );

  useLayoutEffect(() => {
    setImgLoaded(false);
    setPts([]);
    setEditPoly(null);
    fit(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.page.id]);

  // after detection fills an empty sheet, zoom to the rooms
  const hadRooms = useRef(p.rooms.length > 0);
  useEffect(() => {
    if (!hadRooms.current && p.rooms.length > 0) fit(true);
    hadRooms.current = p.rooms.length > 0;
  }, [p.rooms.length, fit]);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let first = true;
    const ro = new ResizeObserver(() => {
      if (first) return void (first = false);
      fit(true);
    });
    ro.observe(el);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setPts([]);
    setCursor(null);
  }, [p.tool]);

  const toPage = (clientX: number, clientY: number) => {
    const r = box.current!.getBoundingClientRect();
    const v = viewRef.current;
    return [(clientX - r.left - v.tx) / v.s, (clientY - r.top - v.ty) / v.s];
  };

  const zoomAt = (factor: number, clientX?: number, clientY?: number) => {
    const r = box.current!.getBoundingClientRect();
    const cx0 = clientX !== undefined ? clientX - r.left : r.width / 2;
    const cy0 = clientY !== undefined ? clientY - r.top : r.height / 2;
    setView((v) => {
      const s = Math.min(Math.max(v.s * factor, 0.02), 40);
      const k = s / v.s;
      return { s, tx: cx0 - (cx0 - v.tx) * k, ty: cy0 - (cy0 - v.ty) * k };
    });
  };

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      if (e.ctrlKey || Math.abs(e.deltaY) > 0) zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), e.clientX, e.clientY);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const finishDraw = useCallback(
    (list: number[][]) => {
      if (list.length >= 3) p.onDraw(list);
      setPts([]);
    },
    [p],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input,textarea,select")) return;
      if (e.key === "Escape") {
        setPts([]);
        setEditPoly(null);
        if (p.tool !== "select") p.setTool("select");
      } else if (e.key === "Enter" && p.tool === "draw") finishDraw(pts);
      else if (e.key === "Backspace" && p.tool === "draw") setPts((x) => x.slice(0, -1));
      else if (e.key === "+" || e.key === "=") zoomAt(1.25);
      else if (e.key === "-") zoomAt(0.8);
      else if (e.key === "0") fit(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const selected = p.rooms.find((r) => r.id === p.selectedId) || null;

  const onPointerDown = (e: React.PointerEvent) => {
    (e.target as Element).setPointerCapture?.(e.pointerId);
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      gesture.current = {
        kind: "pinch", sx: 0, sy: 0, view: viewRef.current, moved: true,
        dist: Math.hypot(a.x - b.x, a.y - b.y), mid: [(a.x + b.x) / 2, (a.y + b.y) / 2],
      };
      return;
    }
    const vIdx = (e.target as Element).getAttribute?.("data-vertex");
    if (vIdx !== null && vIdx !== undefined && selected && p.tool === "select") {
      setEditPoly({ id: selected.id, poly: selected.polygon.map((q) => [...q]), idx: Number(vIdx) });
      gesture.current = { kind: "vertex", sx: e.clientX, sy: e.clientY, view: viewRef.current, moved: false };
      return;
    }
    const kind = p.tool === "pan" || e.button === 1 ? "pan" : "tap";
    gesture.current = { kind, sx: e.clientX, sy: e.clientY, view: viewRef.current, moved: false };
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (pointers.current.has(e.pointerId)) pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const g = gesture.current;
    if (p.tool === "draw" || p.tool === "calibrate") setCursor(toPage(e.clientX, e.clientY));
    if (!g) return;
    if (g.kind === "pinch" && pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      const mid = [(a.x + b.x) / 2, (a.y + b.y) / 2];
      const r = box.current!.getBoundingClientRect();
      const k = d / (g.dist || d);
      const s = Math.min(Math.max(g.view.s * k, 0.02), 40);
      const m0 = [g.mid![0] - r.left, g.mid![1] - r.top];
      const px = (m0[0] - g.view.tx) / g.view.s, py = (m0[1] - g.view.ty) / g.view.s;
      setView({ s, tx: mid[0] - r.left - px * s, ty: mid[1] - r.top - py * s });
      return;
    }
    const dx = e.clientX - g.sx, dy = e.clientY - g.sy;
    if (Math.hypot(dx, dy) > 4) g.moved = true;
    if (g.kind === "vertex" && editPoly) {
      const q = toPage(e.clientX, e.clientY);
      setEditPoly((ep) => (ep ? { ...ep, poly: ep.poly.map((v, i) => (i === ep.idx ? q : v)) } : ep));
      return;
    }
    if ((g.kind === "pan" || (g.kind === "tap" && g.moved)) && pointers.current.size === 1) {
      g.kind = "pan";
      setView({ s: g.view.s, tx: g.view.tx + dx, ty: g.view.ty + dy });
    }
  };

  const onPointerUp = (e: React.PointerEvent) => {
    pointers.current.delete(e.pointerId);
    const g = gesture.current;
    if (pointers.current.size > 0) return; // still pinching
    gesture.current = null;
    if (!g) return;
    if (g.kind === "vertex") {
      if (editPoly && g.moved) p.onEditPolygon(editPoly.id, editPoly.poly);
      setEditPoly(null);
      return;
    }
    if (g.kind !== "tap" || g.moved) return;
    const q = toPage(e.clientX, e.clientY);
    if (p.tool === "calibrate") {
      const next = [...pts, q];
      if (next.length === 2) {
        p.onCalibrate(next[0], next[1]);
        setPts([]);
      } else setPts(next);
    } else if (p.tool === "fill") {
      p.onFill(q[0], q[1]);
    } else if (p.tool === "draw") {
      if (pts.length >= 3 && Math.hypot(q[0] - pts[0][0], q[1] - pts[0][1]) < 10 / viewRef.current.s) finishDraw(pts);
      else setPts([...pts, q]);
    } else if (p.tool === "select") {
      const id = (e.target as Element).getAttribute?.("data-room");
      p.onSelect(id || null);
    }
  };

  const s = view.s;
  const tools: { id: Tool; icon: React.ReactNode; label: string }[] = [
    { id: "select", icon: <MousePointer2 size={18} />, label: t.tools.select },
    { id: "pan", icon: <Hand size={18} />, label: t.tools.pan },
    { id: "fill", icon: <PaintBucket size={18} />, label: t.tools.fill },
    { id: "draw", icon: <PenLine size={18} />, label: t.tools.draw },
    { id: "calibrate", icon: <Ruler size={18} />, label: t.tools.calibrate },
  ];

  const roomShapes = useMemo(
    () =>
      p.rooms
        .filter((r) => r.polygon?.length >= 3)
        .map((r) => ({ r, poly: editPoly?.id === r.id ? editPoly.poly : r.polygon })),
    [p.rooms, editPoly],
  );

  return (
    <div className="relative h-full w-full overflow-hidden bg-[var(--viewer-bg)]" dir="ltr">
      <div
        ref={box}
        className={cx(
          "absolute inset-0 touch-none select-none",
          p.tool === "pan" ? "cursor-grab active:cursor-grabbing" : p.tool === "select" ? "cursor-default" : "cursor-crosshair",
        )}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onPointerLeave={() => setCursor(null)}
      >
        <div
          className="absolute left-0 top-0 origin-top-left bg-white shadow-[var(--shadow-lg)]"
          style={{ width: W, height: H, transform: `translate(${view.tx}px, ${view.ty}px) scale(${s})` }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={pageImage(p.page.id)}
            alt=""
            draggable={false}
            onLoad={() => setImgLoaded(true)}
            className="pointer-events-none absolute inset-0 h-full w-full"
            style={{ imageRendering: s * (W / (p.page.img_w || W)) > 1.5 ? "pixelated" : "auto" }}
          />
          <svg className="absolute inset-0" width={W} height={H} viewBox={`0 0 ${W} ${H}`} style={{ overflow: "visible" }}>
            {roomShapes.map(({ r, poly }) => {
              const sel = r.id === p.selectedId;
              const col = CAT_COLOR[r.category];
              return (
                <polygon
                  key={r.id}
                  data-room={r.id}
                  points={poly.map((q) => q.join(",")).join(" ")}
                  fill={col}
                  fillOpacity={sel ? 0.32 : 0.16}
                  stroke={sel ? "var(--gold)" : col}
                  strokeWidth={(sel ? 3 : 1.6) / s}
                  strokeDasharray={!r.reviewed && r.confidence < 0.6 ? `${6 / s} ${4 / s}` : undefined}
                  className={p.tool === "select" ? "cursor-pointer" : "pointer-events-none"}
                />
              );
            })}
            {roomShapes.map(({ r, poly }) => {
              const c = r.label_pos && !editPoly ? r.label_pos : centroid(poly);
              const fs = 12 / s;
              return (
                <g key={`l-${r.id}`} className="pointer-events-none" fontFamily="var(--font-sans)">
                  <text
                    x={c[0]}
                    y={c[1] - fs * 0.2}
                    fontSize={fs}
                    fontWeight={600}
                    textAnchor="middle"
                    fill="#1b2333"
                    stroke="white"
                    strokeWidth={3 / s}
                    paintOrder="stroke"
                  >
                    {r.name || "—"}
                  </text>
                  <text x={c[0]} y={c[1] + fs * 1.0} fontSize={fs * 0.9} textAnchor="middle" fill="#4a5468" stroke="white" strokeWidth={3 / s} paintOrder="stroke">
                    {r.qty.area_m2 !== null ? `${n(r.qty.area_m2)} m²` : ""}
                  </text>
                </g>
              );
            })}
            {roomShapes
              .filter(({ r }) => r.split_line)
              .map(({ r }) => {
                const [a, b] = r.split_line as number[][];
                const sel = r.id === p.selectedId;
                return (
                  <line
                    key={`d-${r.id}`}
                    className="pointer-events-none"
                    x1={a[0]}
                    y1={a[1]}
                    x2={b[0]}
                    y2={b[1]}
                    stroke="#e8590c"
                    strokeWidth={(sel ? 3.5 : 2) / s}
                    strokeDasharray={r.split?.estimated ? `${8 / s} ${5 / s}` : undefined}
                  />
                );
              })}
            {selected?.counter_runs?.map((run, i) => (
              <g key={`c-${i}`} className="pointer-events-none">
                <line
                  x1={run.from[0]}
                  y1={run.from[1]}
                  x2={run.to[0]}
                  y2={run.to[1]}
                  stroke="white"
                  strokeWidth={8 / s}
                  strokeLinecap="round"
                />
                <line
                  x1={run.from[0]}
                  y1={run.from[1]}
                  x2={run.to[0]}
                  y2={run.to[1]}
                  stroke="var(--brand)"
                  strokeWidth={4.5 / s}
                  strokeLinecap="round"
                />
              </g>
            ))}
            {p.preview && p.preview.length >= 3 && (
              <polygon
                points={p.preview.map((q) => q.join(",")).join(" ")}
                fill="var(--gold)"
                fillOpacity={0.25}
                stroke="var(--gold)"
                strokeWidth={2.5 / s}
                className="pointer-events-none"
              />
            )}
            {selected && p.tool === "select" &&
              (editPoly?.id === selected.id ? editPoly.poly : selected.polygon).map((q, i) => (
                <circle
                  key={i}
                  data-vertex={i}
                  cx={q[0]}
                  cy={q[1]}
                  r={7 / s}
                  fill="white"
                  stroke="var(--gold)"
                  strokeWidth={2.5 / s}
                  className="cursor-move"
                />
              ))}
            {(p.tool === "draw" || p.tool === "calibrate") && pts.length > 0 && (
              <g className="pointer-events-none">
                <polyline
                  points={[...pts, ...(cursor ? [cursor] : [])].map((q) => q.join(",")).join(" ")}
                  fill={p.tool === "draw" ? "var(--gold)" : "none"}
                  fillOpacity={0.15}
                  stroke={p.tool === "draw" ? "var(--brand)" : "var(--err)"}
                  strokeWidth={2 / s}
                />
                {pts.map((q, i) => (
                  <circle key={i} cx={q[0]} cy={q[1]} r={(i === 0 ? 6 : 4) / s} fill="white" stroke="var(--brand)" strokeWidth={2 / s} />
                ))}
              </g>
            )}
          </svg>
        </div>
      </div>

      {!imgLoaded && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-ink-3">
          <Spinner size={24} />
        </div>
      )}
      {p.busy && (
        <div className="pointer-events-none absolute left-1/2 top-3 -translate-x-1/2 rounded-full bg-ink/85 px-3 py-1.5 text-white shadow">
          <Spinner />
        </div>
      )}

      {/* tool rail */}
      <div className="absolute left-3 top-3 flex flex-col gap-1 rounded-xl border border-line bg-surface p-1 shadow-[var(--shadow)]" role="toolbar">
        {tools.map((tl) => (
          <IconButton key={tl.id} label={tl.label} active={p.tool === tl.id} onClick={() => p.setTool(tl.id)}>
            {tl.icon}
          </IconButton>
        ))}
      </div>
      <div className="absolute bottom-3 left-3 flex gap-1 rounded-xl border border-line bg-surface p-1 shadow-[var(--shadow)]">
        <IconButton label={t.zoomOut} onClick={() => zoomAt(0.8)}>
          <ZoomOut size={18} />
        </IconButton>
        <IconButton label={t.fit} onClick={() => fit(true)}>
          <Maximize size={17} />
        </IconButton>
        <IconButton label={t.zoomIn} onClick={() => zoomAt(1.25)}>
          <ZoomIn size={18} />
        </IconButton>
      </div>
      {p.tool !== "select" && (
        <div className="pointer-events-none absolute bottom-3 left-1/2 max-w-[70%] -translate-x-1/2 rounded-lg bg-ink/85 px-3 py-2 text-center text-[13px] text-white shadow" dir="auto">
          {t.toolHints[p.tool]}
        </div>
      )}
    </div>
  );
}
