"use client";

import { Check, ChevronLeft, ChevronRight, CircleAlert, Ruler, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { Category, FinishEntry, PageInfo, Room, RoomFinishes, Settings } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { Badge, Button, CatChip, cx, Field, Input, NumberInput, Select } from "./ui";

const CATS: Category[] = ["wet", "kitchen", "dry", "external", "excluded"];

function Metric({ label, value, unit, muted }: { label: string; value: string; unit?: string; muted?: boolean }) {
  return (
    <div className="rounded-lg bg-surface-2 px-3 py-2">
      <div className="text-[11.5px] text-ink-3">{label}</div>
      <div className={cx("num mt-0.5 text-[15px] font-semibold", muted && "text-ink-3")}>
        {value}
        {unit && value !== "—" && <span className="ms-1 text-[12px] font-normal text-ink-3">{unit}</span>}
      </div>
    </div>
  );
}

function FinishPickers({
  room,
  schedule,
  onPatch,
}: {
  room: Room;
  schedule: Record<string, FinishEntry>;
  onPatch: (b: Record<string, unknown>) => void;
}) {
  const { t } = useI18n();
  const external = room.category === "external";
  const kinds = ["floor", "wall", "ceiling", "skirting"] as const;
  const codes = Object.entries(schedule);
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <span className="text-[12.5px] font-medium text-ink-2">{t.finishes}</span>
        {room.finishes_source && (
          <Badge tone={room.finishes_source === "tag" ? "brand" : "gold"}>
            {room.finishes_source === "tag" ? t.fromTag : t.setByHand}
          </Badge>
        )}
      </div>
      <div className="space-y-2 rounded-lg border border-line p-2.5">
        {kinds.map((k) => {
          const val = room.finishes?.[k] ?? "";
          const opts = codes.filter(([, e]) => e.kind === k || (external && e.kind === `ext_${k}`));
          const entry = val ? schedule[val] : undefined;
          return (
            <div key={k}>
              <div className="flex items-center gap-2">
                <span className="w-16 shrink-0 text-[12.5px] text-ink-2">{t.finishKinds[k]}</span>
                <Select
                  aria-label={t.finishKinds[k]}
                  className="h-9 text-[13px]"
                  value={val}
                  onChange={(e) => onPatch({ finishes: { [k]: e.target.value || null } })}
                >
                  <option value="">{t.finishNone}</option>
                  {val && !entry && <option value={val}>{val} · {t.notInSchedule}</option>}
                  {opts.map(([code, e]) => (
                    <option key={code} value={code}>
                      {code} · {e.description.slice(0, 48)}
                    </option>
                  ))}
                </Select>
              </div>
              {entry && <p className="mt-1 ps-[4.5rem] text-[11.5px] leading-snug text-ink-3 line-clamp-2">{entry.description}</p>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function SharedFloor({
  room,
  schedule,
  onPatch,
}: {
  room: Room;
  schedule: Record<string, FinishEntry>;
  onPatch: (b: Record<string, unknown>) => void | Promise<boolean>;
}) {
  const { t, n } = useI18n();
  const sp = room.split;
  const [line, setLine] = useState((sp?.line ?? [50, 0, 50, 100]).join(", "));
  const [source, setSource] = useState(sp?.source && !sp.estimated ? sp.source : "");
  useEffect(() => {
    setLine((sp?.line ?? [50, 0, 50, 100]).join(", "));
  }, [sp?.line]);
  const parts = room.name.split(" / ");
  if (!sp && parts.length !== 2) return null;
  const shares = room.qty.shares;
  const kinds = ["floor", "wall", "ceiling", "skirting"] as const;
  const save = (extra: Record<string, unknown> = {}) => {
    const nums = line.split(/[,\s]+/).filter(Boolean).map(Number);
    onPatch({ split: { line: nums, source: source || undefined, ...extra } });
  };
  const setShareCode = (i: number, k: string, v: string) => {
    const cur = sp?.shares ?? [];
    const next = [0, 1].map((j) => {
      const f: RoomFinishes = { ...(cur[j]?.finishes ?? {}) };
      if (j === i) (f as Record<string, string>)[k] = v;
      return { ...(cur[j] ?? {}), finishes: f };
    });
    save({ shares: next });
  };
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <span className="text-[12.5px] font-medium text-ink-2">{t.sharedFloor}</span>
        {sp && <Badge tone={sp.estimated ? "warn" : "ok"}>{sp.estimated ? t.dividerEstimated : t.dividerConfirmed}</Badge>}
      </div>
      <div className="space-y-2.5 rounded-lg border border-line p-2.5">
        {!sp ? (
          <>
            <p className="text-[12.5px] text-ink-3">{t.sharedWhole}</p>
            {room.qty.wall_transition?.length === 2 && (
              <p className="flex items-start gap-1 text-[12.5px] text-warn" data-testid="wall-transition">
                <CircleAlert size={13} className="mt-0.5 shrink-0" />
                {t.wallTransition(
                  `${room.qty.wall_transition[0].name} ${room.qty.wall_transition[0].finishes.wall ?? "–"}`,
                  `${room.qty.wall_transition[1].name} ${room.qty.wall_transition[1].finishes.wall ?? "–"}`,
                  room.finishes?.wall ?? "–",
                )}
              </p>
            )}
            <Button size="sm" onClick={() => save()}>
              {t.divide}
            </Button>
          </>
        ) : (
          <>
            {room.qty.split_error && (
              <p className="flex items-center gap-1 text-[12.5px] text-err">
                <CircleAlert size={13} /> {room.qty.split_error}
              </p>
            )}
            {shares.map((sh, i) => (
              <div key={i} className="rounded-md bg-surface-2 p-2">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="truncate text-[13px] font-medium">{sh.name}</span>
                  <span className="num shrink-0 text-[12.5px] text-ink-2">
                    {t.shareArea} {n(sh.area_m2 ?? 0, 3)} {t.m2} · {t.shareWalls} {n(sh.wall_length_m ?? 0)} {t.m}
                  </span>
                </div>
                <div className="mt-1.5 grid grid-cols-2 gap-1.5">
                  {kinds.map((k) => (
                    <Select
                      key={k}
                      aria-label={`${sh.name} ${t.finishKinds[k]}`}
                      className="h-8 text-[12px]"
                      value={sh.finishes?.[k] ?? ""}
                      onChange={(e) => setShareCode(i, k, e.target.value)}
                    >
                      <option value="">
                        {t.finishKinds[k]}: {t.finishNone}
                      </option>
                      {Object.entries(schedule)
                        .filter(([, e]) => e.kind === k)
                        .map(([code]) => (
                          <option key={code} value={code}>
                            {t.finishKinds[k]}: {code}
                          </option>
                        ))}
                    </Select>
                  ))}
                </div>
              </div>
            ))}
            <Field label={t.dividerLine} hint={t.dividerHint}>
              <Input value={line} onChange={(e) => setLine(e.target.value)} dir="ltr" className="num" />
            </Field>
            <Field label={t.dividerSource} hint={sp.estimated ? sp.source : undefined}>
              <Input value={source} onChange={(e) => setSource(e.target.value)} />
            </Field>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="primary" onClick={() => save()}>
                {t.dividerSave}
              </Button>
              <Button size="sm" onClick={() => onPatch({ clear_split: true })}>
                {t.dividerRemove}
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function CounterField({
  room,
  onPatch,
}: {
  room: Room;
  onPatch: (b: Record<string, unknown>) => void | Promise<boolean>;
}) {
  const { t, n } = useI18n();
  const q = room.qty;
  const [tried, setTried] = useState(false);
  const auto = room.counter_auto_m;
  const manual = room.counter_length_m;
  let hint: React.ReactNode = t.counterHint;
  if (manual !== null && auto !== null) hint = t.counterOverride(n(auto));
  else if (auto !== null) hint = t.counterMeasured(n(auto), room.counter_runs.length);
  else if (q.counter_assumed)
    hint = (
      <span className="flex items-center gap-1 text-warn">
        <CircleAlert size={13} /> {tried ? t.counterNone : t.counterMissing}
      </span>
    );
  else if (tried) hint = t.counterNone;
  return (
    <Field label={t.counterLength} hint={hint}>
      <div className="flex gap-2">
        <NumberInput
          value={manual}
          min={0}
          placeholder={auto !== null ? n(auto) : q.perimeter_m !== null ? n(q.perimeter_m) : ""}
          onCommit={(v) => onPatch(v === null ? { clear_counter: true } : { counter_length_m: v })}
        />
        {manual !== null && auto !== null ? (
          <Button size="sm" className="shrink-0" onClick={() => onPatch({ clear_counter: true })}>
            {t.counterUseMeasured}
          </Button>
        ) : (
          <Button
            size="sm"
            className="shrink-0"
            icon={<Ruler size={14} />}
            onClick={async () => {
              if ((await onPatch({ measure_counter: true })) !== false) setTried(true);
            }}
          >
            {t.counterMeasure}
          </Button>
        )}
      </div>
    </Field>
  );
}

export function RoomDetail({
  room,
  settings,
  schedule,
  onPatch,
  onDelete,
  onBack,
}: {
  room: Room;
  settings: Settings;
  schedule: Record<string, FinishEntry>;
  onPatch: (b: Record<string, unknown>) => void | Promise<boolean>;
  onDelete: () => void;
  onBack: () => void;
}) {
  const { t, n, dir } = useI18n();
  const [name, setName] = useState(room.name);
  useEffect(() => setName(room.name), [room.id, room.name]);
  const q = room.qty;
  const Back = dir === "rtl" ? ChevronRight : ChevronLeft;
  const hasLabel = !!room.label_dims_mm;
  return (
    <div className="space-y-4">
      <button onClick={onBack} className="-ms-1 inline-flex items-center gap-1 text-[13px] text-ink-2 hover:text-ink">
        <Back size={16} /> {t.rooms}
      </button>
      <Field label={t.roomName}>
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => name !== room.name && onPatch({ name })}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        />
      </Field>
      <div>
        <span className="mb-1 block text-[12.5px] font-medium text-ink-2">{t.category}</span>
        <div className="flex flex-wrap gap-1.5">
          {CATS.map((c) => (
            <button
              key={c}
              onClick={() => onPatch({ category: c })}
              className={cx(
                "h-9 rounded-lg border px-3 text-[13px] font-medium transition-colors",
                room.category === c ? "border-transparent text-white" : "border-line-strong bg-surface text-ink-2 hover:bg-surface-2",
              )}
              style={room.category === c ? { background: `var(--c-${c})` } : undefined}
            >
              {t.cat[c]}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <Metric label={t.area} value={n(q.area_m2)} unit={t.m2} />
        <Metric label={t.perimeter} value={n(q.perimeter_m)} unit={t.m} />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-ink-3">
        <span>
          {t.source}: <b className="font-medium text-ink-2">{t.src[q.source] ?? q.source}</b>
        </span>
        {hasLabel && (
          <span>
            · {t.labelSize}: <span className="num">{room.label_dims_mm!.join(" × ")}</span>
          </span>
        )}
        <span>
          · {t.origin[room.source]} {room.source !== "manual" && <span className="num">({Math.round(room.confidence * 100)}%)</span>}
        </span>
      </div>
      {hasLabel && room.polygon.length >= 3 && room.manual_area_m2 === null && (
        <div className="flex gap-2">
          <Button size="sm" variant={q.source === "polygon" ? "primary" : "secondary"} onClick={() => onPatch({ area_source: "polygon" })}>
            {t.useOutline}
          </Button>
          <Button size="sm" variant={q.source === "label" ? "primary" : "secondary"} onClick={() => onPatch({ area_source: "label" })}>
            {t.useLabelSize}
          </Button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3">
        <Field label={`${t.height} (m)`}>
          <NumberInput
            value={room.height_m}
            placeholder={settings.ceiling_height_m ? `${settings.ceiling_height_m}` : t.heightDefault}
            onCommit={(v) => onPatch(v === null ? { clear_height: true } : { height_m: v })}
          />
        </Field>
        <Field label={t.doors}>
          <NumberInput value={room.doors} step="1" min={0} placeholder={String(settings.default_doors_per_room)} onCommit={(v) => onPatch({ doors: v ?? settings.default_doors_per_room })} />
        </Field>
        <Field label={`${t.areaOverride} (${t.m2})`}>
          <NumberInput value={room.manual_area_m2} onCommit={(v) => onPatch(v === null ? { clear_manual: true } : { manual_area_m2: v })} />
        </Field>
        <Field label={`${t.deduction} (${t.m2})`}>
          <NumberInput value={room.deduction_m2 || null} onCommit={(v) => onPatch({ deduction_m2: v ?? 0 })} />
        </Field>
      </div>

      <FinishPickers room={room} schedule={schedule} onPatch={onPatch} />

      <SharedFloor room={room} schedule={schedule} onPatch={onPatch} />

      {(q.counter_band || room.category === "kitchen") && (
        <CounterField room={room} onPatch={onPatch} />
      )}

      <div>
        <div className="mb-1.5 text-[12.5px] font-medium text-ink-2">{t.quantities}</div>
        <dl className="divide-y divide-line rounded-lg border border-line text-[13px]">
          {[
            [t.wallTile, q.wall_tile_m2, t.m2],
            [t.wallPaint, q.wall_paint_m2, t.m2],
            [t.skirting, q.skirting_m, t.m],
            [t.ceiling, q.ceiling_m2, t.m2],
            [t.waterproof, q.waterproof_m2, t.m2],
          ].map(([l, v, u]) => (
            <div key={l as string} className="flex justify-between px-3 py-1.5">
              <dt className="text-ink-2">{l}</dt>
              <dd className="num font-medium">{v === null ? "—" : `${n(v as number)} ${u}`}</dd>
            </div>
          ))}
        </dl>
        {q.height_m === null && (room.category === "wet" || room.category === "dry" || room.category === "kitchen") && (
          <p className="mt-1.5 flex items-center gap-1 text-[12px] text-warn">
            <CircleAlert size={13} /> {t.ceilingHeight} — {t.required}
          </p>
        )}
      </div>

      <Field label={t.notes}>
        <textarea
          defaultValue={room.notes}
          key={room.id}
          rows={2}
          onBlur={(e) => e.target.value !== room.notes && onPatch({ notes: e.target.value })}
          className="w-full rounded-lg border border-line-strong bg-surface px-3 py-2 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20"
        />
      </Field>

      <div className="flex gap-2">
        <Button
          variant={room.reviewed ? "secondary" : "primary"}
          className="flex-1"
          icon={<Check size={16} />}
          onClick={() => onPatch({ reviewed: !room.reviewed })}
        >
          {room.reviewed ? t.reviewed : t.markReviewed}
        </Button>
        <Button variant="danger" icon={<Trash2 size={16} />} onClick={onDelete} aria-label={t.deleteRoom} />
      </div>
    </div>
  );
}

export function RoomsList({
  page,
  rooms,
  selectedId,
  onSelect,
}: {
  page: PageInfo;
  rooms: Room[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const { t, n } = useI18n();
  const [filter, setFilter] = useState<"all" | Category | "todo">("all");
  const list = useMemo(
    () => rooms.filter((r) => (filter === "all" ? true : filter === "todo" ? !r.reviewed : r.category === filter)),
    [rooms, filter],
  );
  const totals = useMemo(() => {
    const o: Record<string, number> = {};
    for (const r of rooms) if (r.qty.area_m2 !== null && r.category !== "excluded") o[r.category] = (o[r.category] || 0) + r.qty.area_m2;
    return o;
  }, [rooms]);
  if (!rooms.length)
    return (
      <div className="rounded-xl border border-dashed border-line-strong px-4 py-8 text-center">
        <div className="text-sm font-medium">{t.noRooms}</div>
        <div className="mt-1 text-[12.5px] text-ink-3">{t.noRoomsHint}</div>
      </div>
    );
  const chips: { v: typeof filter; label: string; count: number }[] = [
    { v: "all", label: t.all, count: rooms.length },
    { v: "todo", label: t.unreviewed, count: rooms.filter((r) => !r.reviewed).length },
    ...(["wet", "kitchen", "dry", "external"] as Category[]).map((c) => ({ v: c, label: t.cat[c], count: rooms.filter((r) => r.category === c).length })),
  ];
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-2">
        {(["wet", "kitchen", "dry"] as Category[]).map((c) => (
          <div key={c} className="rounded-lg bg-surface-2 px-2.5 py-2">
            <CatChip cat={c} label={t.cat[c]} />
            <div className="num mt-0.5 text-[14px] font-semibold">
              {n(totals[c] ?? 0)} <span className="text-[11.5px] font-normal text-ink-3">{t.m2}</span>
            </div>
          </div>
        ))}
      </div>
      <div className="scroll-thin -mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1">
        {chips
          .filter((c) => c.count > 0 || c.v === "all")
          .map((c) => (
            <button
              key={c.v}
              onClick={() => setFilter(c.v)}
              className={cx(
                "h-8 shrink-0 rounded-full border px-3 text-[12.5px] font-medium",
                filter === c.v ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-2 hover:bg-surface-2",
              )}
            >
              {c.label} <span className="num opacity-70">{c.count}</span>
            </button>
          ))}
      </div>
      <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
        {list.map((r) => (
          <li key={r.id}>
            <button
              onClick={() => onSelect(r.id)}
              className={cx("flex w-full items-center gap-3 px-3 py-2.5 text-start hover:bg-surface-2", r.id === selectedId && "bg-brand-soft")}
            >
              <span className="h-8 w-1.5 shrink-0 rounded-full" style={{ background: `var(--c-${r.category})` }} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13.5px] font-medium">{r.name || "—"}</span>
                <span className="block text-[12px] text-ink-3">
                  {t.cat[r.category]} · {t.src[r.qty.source] ?? r.qty.source}
                  {Object.keys(r.finishes ?? {}).length > 0 && (
                    <span className="num ms-1.5 text-gold-ink">
                      {["floor", "wall", "ceiling", "skirting"].map((k) => r.finishes[k as keyof typeof r.finishes]).filter(Boolean).join(" ")}
                    </span>
                  )}
                </span>
              </span>
              <span className="num text-end text-[13px] font-semibold">
                {n(r.qty.area_m2)}
                <span className="block text-[11px] font-normal text-ink-3">{t.m2}</span>
              </span>
              {r.reviewed ? (
                <Check size={16} className="shrink-0 text-ok" aria-label={t.reviewed} />
              ) : (
                <span className={cx("h-2.5 w-2.5 shrink-0 rounded-full", r.confidence >= 0.75 ? "bg-ok" : r.confidence >= 0.5 ? "bg-gold" : "bg-err")} title={`${t.confidence} ${Math.round(r.confidence * 100)}%`} />
              )}
            </button>
          </li>
        ))}
      </ul>
      {page.label_count > 0 && <Badge>{t.labelsFound.replace("{n}", String(page.label_count))}</Badge>}
    </div>
  );
}

export { Select };
