"use client";

import { Plus, Trash2, X } from "lucide-react";
import { useState } from "react";
import type { FinishEntry, FinishKind, Rules, Settings } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { Badge, Button, CatChip, Field, IconButton, Input, NumberInput, Select, Switch } from "./ui";

const KIND_ORDER: FinishKind[] = ["floor", "wall", "ceiling", "skirting", "ext_floor", "ext_wall", "roof", "other"];

function ScheduleEditor({
  schedule,
  onChange,
}: {
  schedule: Record<string, FinishEntry>;
  onChange: (s: Record<string, FinishEntry>) => void;
}) {
  const { t } = useI18n();
  const [code, setCode] = useState("");
  const [kind, setKind] = useState<FinishKind>("floor");
  const [desc, setDesc] = useState("");
  const set = (c: string, e: Partial<FinishEntry>) => onChange({ ...schedule, [c]: { ...schedule[c], ...e } });
  const del = (c: string) => {
    const next = { ...schedule };
    delete next[c];
    onChange(next);
  };
  const entries = Object.entries(schedule).sort(
    ([a, x], [b, y]) => KIND_ORDER.indexOf(x.kind) - KIND_ORDER.indexOf(y.kind) || a.localeCompare(b, "en", { numeric: true }),
  );
  return (
    <div className="space-y-3">
      <p className="text-[12.5px] text-ink-3">{entries.length ? t.scheduleHint : t.scheduleEmpty}</p>
      {KIND_ORDER.filter((k) => entries.some(([, e]) => e.kind === k)).map((k) => (
        <div key={k}>
          <div className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-3">{t.finishKinds[k]}</div>
          <ul className="divide-y divide-line rounded-lg border border-line">
            {entries
              .filter(([, e]) => e.kind === k)
              .map(([c, e]) => (
                <li key={c} className="flex gap-2 p-2">
                  <span className="num mt-1 h-6 shrink-0 rounded bg-gold-soft px-1.5 text-[12px] font-semibold leading-6 text-gold-ink">{c}</span>
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <textarea
                      key={`${c}-${e.description}`}
                      defaultValue={e.description}
                      rows={2}
                      dir="ltr"
                      onBlur={(ev) => ev.target.value.trim() !== e.description && set(c, { description: ev.target.value.trim() })}
                      className="w-full resize-y rounded-md border border-transparent bg-transparent px-1.5 py-1 text-[12.5px] leading-snug hover:border-line focus:border-brand focus:outline-none"
                    />
                    {k === "wall" && (
                      <Select
                        aria-label={t.treatment}
                        className="h-8 text-[12.5px]"
                        value={e.treatment ?? "paint"}
                        onChange={(ev) => set(c, { treatment: ev.target.value as FinishEntry["treatment"] })}
                      >
                        {Object.entries(t.treatments).map(([v, l]) => (
                          <option key={v} value={v}>
                            {l}
                          </option>
                        ))}
                      </Select>
                    )}
                  </div>
                  <IconButton label={`${t.delete} ${c}`} className="h-8 w-8 shrink-0 hover:text-err" onClick={() => del(c)}>
                    <Trash2 size={14} />
                  </IconButton>
                </li>
              ))}
          </ul>
        </div>
      ))}
      <form
        className="grid grid-cols-[5rem_1fr] gap-2 rounded-lg border border-dashed border-line-strong p-2"
        onSubmit={(e) => {
          e.preventDefault();
          const c = code.trim().toUpperCase().replace(/\s+/g, "");
          if (!c) return;
          onChange({ ...schedule, [c]: { kind, description: desc.trim(), source: "manual" } });
          setCode("");
          setDesc("");
        }}
      >
        <Input aria-label={t.codeLabel} placeholder="F-5" value={code} onChange={(e) => setCode(e.target.value)} className="h-9 num" />
        <Select aria-label={t.category} value={kind} onChange={(e) => setKind(e.target.value as FinishKind)} className="h-9 text-[13px]">
          {KIND_ORDER.map((k) => (
            <option key={k} value={k}>
              {t.finishKinds[k]}
            </option>
          ))}
        </Select>
        <Input aria-label={t.description} placeholder={t.description} value={desc} onChange={(e) => setDesc(e.target.value)} className="col-span-2 h-9" />
        <Button type="submit" size="sm" icon={<Plus size={15} />} className="col-span-2" disabled={!code.trim()}>
          {t.addCode}
        </Button>
      </form>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3 rounded-xl border border-line bg-surface p-3.5">
      <h3 className="text-[13px] font-semibold text-ink">{title}</h3>
      {children}
    </section>
  );
}

function KeywordEditor({ cat, words, onChange }: { cat: keyof Rules; words: string[]; onChange: (w: string[]) => void }) {
  const { t } = useI18n();
  const [v, setV] = useState("");
  const add = () => {
    const w = v.trim().toUpperCase();
    if (w && !words.includes(w)) onChange([...words, w]);
    setV("");
  };
  return (
    <div>
      <div className="mb-1.5">
        <CatChip cat={cat} label={t.cat[cat]} />
      </div>
      <div className="flex flex-wrap gap-1.5 rounded-lg border border-line-strong bg-surface p-1.5">
        {words.map((w) => (
          <span key={w} className="inline-flex items-center gap-0.5 rounded-md bg-surface-2 py-0.5 ps-2 pe-0.5 text-[12px]">
            {w}
            <button aria-label={`remove ${w}`} onClick={() => onChange(words.filter((x) => x !== w))} className="rounded p-0.5 text-ink-3 hover:bg-line hover:text-ink">
              <X size={12} />
            </button>
          </span>
        ))}
        <form
          className="flex min-w-[120px] flex-1 items-center"
          onSubmit={(e) => {
            e.preventDefault();
            add();
          }}
        >
          <input value={v} onChange={(e) => setV(e.target.value)} placeholder={t.addKeyword} className="h-7 min-w-0 flex-1 bg-transparent px-1.5 text-[12.5px] focus:outline-none" />
          {v && (
            <button type="submit" aria-label="add" className="rounded p-1 text-brand">
              <Plus size={14} />
            </button>
          )}
        </form>
      </div>
    </div>
  );
}

export function RulesPanel({
  settings,
  onChange,
  schedule,
  onSchedule,
}: {
  settings: Settings;
  onChange: (p: Partial<Settings>) => void;
  schedule: Record<string, FinishEntry>;
  onSchedule: (s: Record<string, FinishEntry>) => void;
}) {
  const { t } = useI18n();
  const s = settings;
  return (
    <div className="space-y-3">
      <Section title={t.heights}>
        <Field label={t.ceilingHeight} hint={s.ceiling_height_m === null ? <Badge tone="err">{t.required}</Badge> : undefined}>
          <NumberInput value={s.ceiling_height_m} onCommit={(v) => onChange({ ceiling_height_m: v })} placeholder="3.00" />
        </Field>
        <Field label={t.wetTileHeight}>
          <NumberInput value={s.wet_wall_tile_height_m} onCommit={(v) => onChange({ wet_wall_tile_height_m: v })} placeholder={t.fullHeight} />
        </Field>
      </Section>

      <Section title={t.schedule}>
        <ScheduleEditor schedule={schedule} onChange={onSchedule} />
      </Section>

      <Section title={t.kitchenOptions}>
        <Switch checked={s.kitchen_floor_as_wet} onChange={(v) => onChange({ kitchen_floor_as_wet: v })} label={t.kitchenFloorWet} />
        <Field label={t.kitchenWall}>
          <Select value={s.kitchen_wall_finish} onChange={(e) => onChange({ kitchen_wall_finish: e.target.value as Settings["kitchen_wall_finish"] })}>
            {Object.entries(t.kitchenWallOpts).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t.counterBand}>
          <NumberInput value={s.counter_tile_band_m} onCommit={(v) => onChange({ counter_tile_band_m: v ?? 0 })} />
        </Field>
        {s.kitchen_wall_finish === "tile" && (
          <Field label={t.kitchenTileHeight}>
            <NumberInput value={s.kitchen_wall_tile_height_m} onCommit={(v) => onChange({ kitchen_wall_tile_height_m: v })} placeholder={t.fullHeight} />
          </Field>
        )}
      </Section>

      <Section title={t.openings}>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t.doorWidth}>
            <NumberInput value={s.door_width_m} onCommit={(v) => onChange({ door_width_m: v ?? 0 })} />
          </Field>
          <Field label={t.doorHeight}>
            <NumberInput value={s.door_height_m} onCommit={(v) => onChange({ door_height_m: v ?? 0 })} />
          </Field>
          <Field label={t.doorsPerRoom}>
            <NumberInput value={s.default_doors_per_room} step="1" onCommit={(v) => onChange({ default_doors_per_room: v ?? 0 })} />
          </Field>
          <Field label={t.skirtingHeight}>
            <NumberInput value={s.skirting_height_mm} step="1" onCommit={(v) => onChange({ skirting_height_mm: v ?? 100 })} />
          </Field>
          <Field label={t.upturn}>
            <NumberInput value={s.waterproof_upturn_m} onCommit={(v) => onChange({ waterproof_upturn_m: v ?? 0 })} />
          </Field>
          <Field label={t.minVoid}>
            <NumberInput value={s.min_void_deduction_m2} onCommit={(v) => onChange({ min_void_deduction_m2: v ?? 0 })} />
          </Field>
        </div>
        <Field label={t.dryFloor}>
          <Select value={s.dry_floor_finish} onChange={(e) => onChange({ dry_floor_finish: e.target.value })}>
            {Object.entries(t.floorOpts).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </Select>
        </Field>
        <Switch checked={s.include_external} onChange={(v) => onChange({ include_external: v })} label={t.includeExternal} />
        <Switch checked={!!s.include_mechanical} onChange={(v) => onChange({ include_mechanical: v })} label={t.includeMechanical} />
        <Switch checked={!!s.strict_validation} onChange={(v) => onChange({ strict_validation: v })} label={t.strictValidation} />
      </Section>

      <Section title={t.wetRules}>
        <p className="text-[12.5px] text-ink-3">{t.wetRulesHint}</p>
        {(["wet", "kitchen", "external", "dry"] as (keyof Rules)[]).map((c) => (
          <KeywordEditor key={c} cat={c} words={s.rules[c]} onChange={(w) => onChange({ rules: { ...s.rules, [c]: w } })} />
        ))}
      </Section>
    </div>
  );
}
