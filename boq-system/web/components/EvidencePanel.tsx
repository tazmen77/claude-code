"use client";

import { Download, FileCheck2, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  api,
  evidenceFile,
  independentTemplate,
  type EvidenceRow,
  type EvidenceState,
  type Settings,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { Badge, Button, Field, IconButton, Input, Select } from "./ui";

const STATUS_TONE: Record<string, string> = {
  none: "neutral",
  mismatch: "err",
  stale: "warn",
  reconciled: "brand",
  signed: "ok",
};

function Section({ title, children, aside }: { title: string; children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <section className="space-y-3 rounded-xl border border-line bg-surface p-3.5">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-[13px] font-semibold text-ink">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

function Textarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      rows={3}
      dir="ltr"
      {...props}
      className="num w-full resize-y rounded-lg border border-line-strong bg-surface px-3 py-2 text-[13px] focus:border-brand focus:outline-none"
    />
  );
}

/** PDF + page + reference + reviewer + declaration: the common part of every evidence submission. */
function EvidenceFields({ reviewer, onReviewer }: { reviewer?: string; onReviewer?: (v: string) => void }) {
  const { t } = useI18n();
  return (
    <>
      <Field label={t.ev.pdf}>
        <input name="file" type="file" accept="application/pdf,.pdf" required className="block w-full text-[12.5px]" />
      </Field>
      <div className="grid grid-cols-[6rem_1fr] gap-2">
        <Field label={t.ev.page}>
          <Input name="page" type="number" min={1} defaultValue={1} required className="num" />
        </Field>
        <Field label={t.ev.reviewer}>
          <Input name="reviewer" required value={reviewer} onChange={onReviewer && ((e) => onReviewer(e.target.value))} />
        </Field>
      </div>
      <Field label={t.ev.reference}>
        <Input name="reference" required />
      </Field>
      <label className="flex items-start gap-2 text-[12.5px] text-ink-2">
        <input name="declaration" type="checkbox" value="true" required className="mt-0.5" />
        {t.ev.declaration}
      </label>
    </>
  );
}

function resultText(e: EvidenceRow, t: ReturnType<typeof useI18n>["t"], n: ReturnType<typeof useI18n>["n"]) {
  const r = e.result as Record<string, number>;
  if (e.kind === "steel") return `${n(r.kg, 3)} kg`;
  if (e.kind === "route")
    return `${t.ev.net} ${n(r.submitted_net_m, 3)} m · ${n(r.provisional_net_m, 3)} m · Δ ${n(r.delta_m, 3)} m`;
  return "";
}

export function EvidencePanel({
  projectId,
  settings,
  version,
  onError,
  onDone,
}: {
  projectId: string;
  settings: Settings;
  version: unknown;
  onError: (e: unknown) => void;
  onDone: (msg: string) => void;
}) {
  const { t, n } = useI18n();
  const [state, setState] = useState<EvidenceState | null>(null);
  const [kind, setKind] = useState<"document" | "steel" | "route">("document");
  const [busy, setBusy] = useState(false);
  const [qsReviewer, setQsReviewer] = useState("");

  const load = useCallback(async () => {
    try {
      setState(await api.evidence(projectId));
    } catch (e) {
      onError(e);
    }
  }, [projectId, onError]);
  useEffect(() => {
    load();
  }, [load, version]);
  useEffect(() => {
    setQsReviewer(state?.signoff.reconciliation?.reviewer ?? "");
  }, [state?.signoff.reconciliation?.reviewer]);

  const submit = (fn: (fd: FormData) => Promise<unknown>, after?: () => void) => async (ev: React.FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    const form = ev.currentTarget;
    setBusy(true);
    try {
      await fn(new FormData(form));
      form.reset();
      after?.();
      await load();
      onDone("ok");
    } catch (e) {
      onError(e);
    } finally {
      setBusy(false);
    }
  };

  if (!state) return null;
  const so = state.signoff;
  const rec = so.reconciliation;
  const counts = rec
    ? ["match", "mismatch", "missing", "extra"].map((s) => rec.rows.filter((r) => r.status === s).length)
    : null;
  const services = ["electrical", "plumbing", ...(settings.include_mechanical ? ["mechanical"] : [])];
  const subs = [...state.submissions].reverse();

  return (
    <div className="space-y-3">
      <p className="rounded-lg bg-surface-2 px-3 py-2 text-[12px] leading-relaxed text-ink-3">{t.ev.disclaimer}</p>

      <Section
        title={t.ev.statusTitle}
        aside={<Badge tone={STATUS_TONE[so.status]}>{t.ev.status[so.status]}</Badge>}
      >
        <p className="text-[12.5px] text-ink-2">{t.ev.statusHint[so.status]}</p>
        {rec && counts && (
          <div className="space-y-2">
            <div className="text-[12px] text-ink-3">
              {rec.reviewer} · {rec.document_id} · {rec.created_at.slice(0, 10)} · {t.ev.rowsSummary(counts[0], counts[1], counts[2], counts[3])}
            </div>
            {rec.rows.some((r) => r.status !== "match") && (
              <ul className="divide-y divide-line rounded-lg border border-line text-[12px]">
                {rec.rows
                  .filter((r) => r.status !== "match")
                  .map((r) => (
                    <li key={r.code + r.unit} className="flex items-center justify-between gap-2 px-2.5 py-1.5">
                      <span className="num truncate font-medium">{r.code}</span>
                      <span className="num shrink-0 text-ink-2">
                        {t.ev.app} {r.app_qty ?? "—"} · {t.ev.independent} {r.independent_qty ?? "—"}
                        {r.delta_pct != null && ` (${r.delta_pct > 0 ? "+" : ""}${r.delta_pct}%)`}
                      </span>
                      <Badge tone={r.status === "mismatch" ? "err" : "warn"}>{r.status}</Badge>
                    </li>
                  ))}
              </ul>
            )}
          </div>
        )}
        <a href={independentTemplate(projectId)} className="inline-flex items-center gap-1.5 text-[13px] font-medium text-brand hover:underline">
          <Download size={14} /> {t.ev.blankCsv}
        </a>
        <form className="space-y-2" onSubmit={submit((fd) => api.reconcile(projectId, fd))}>
          <Field label={t.ev.csvFile}>
            <input name="file" type="file" accept=".csv,text/csv" required className="block w-full text-[12.5px]" />
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label={t.ev.reviewer}>
              <Input name="reviewer" required />
            </Field>
            <Field label={t.ev.documentId}>
              <Input name="document_id" required />
            </Field>
          </div>
          <Field label={t.ev.scope}>
            <Input name="scope" required />
          </Field>
          <Button type="submit" size="sm" icon={<Upload size={14} />} disabled={busy}>
            {t.ev.upload}
          </Button>
        </form>
        {(so.status === "reconciled" || so.status === "signed") && (
          <form
            className="space-y-2 border-t border-line pt-3"
            onSubmit={submit((fd) => {
              fd.set("kind", "qs_signoff");
              return api.addEvidence(projectId, fd);
            })}
          >
            <div className="text-[12.5px] font-medium text-ink-2">{t.ev.signoff}</div>
            <EvidenceFields reviewer={qsReviewer} onReviewer={setQsReviewer} />
            <Button type="submit" size="sm" variant="primary" icon={<FileCheck2 size={14} />} disabled={busy}>
              {t.ev.submit}
            </Button>
          </form>
        )}
      </Section>

      <Section title={t.ev.addTitle}>
        <form
          className="space-y-2"
          onSubmit={submit((fd) => {
            fd.set("kind", kind);
            return api.addEvidence(projectId, fd);
          })}
        >
          <Field label={t.ev.kind}>
            <Select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
              {Object.entries(t.ev.kinds).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          {kind === "document" && (
            <Field label={t.ev.subject} hint={t.ev.subjectHint}>
              <Input name="subject" />
            </Field>
          )}
          {kind === "steel" && (
            <>
              <Field label={t.ev.member} hint={t.ev.memberHint}>
                <Input name="subject" required />
              </Field>
              <Field label={t.ev.steelInput} hint={t.ev.steelHint}>
                <Textarea name="inputs" required placeholder="12,16,6.8" />
              </Field>
            </>
          )}
          {kind === "route" && (
            <>
              <Field label={t.ev.lineId}>
                <Select name="subject" required>
                  {state.routes.map((r) => (
                    <option key={r.id} value={r.line_id}>
                      {r.line_id} · {t.ev.services[r.service]} {r.size}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label={t.ev.routeInput} hint={t.ev.routeHint}>
                <Textarea name="inputs" required placeholder={"3,0\n0,-4"} />
              </Field>
            </>
          )}
          <EvidenceFields />
          <Button type="submit" size="sm" variant="primary" disabled={busy || (kind === "route" && !state.routes.length)}>
            {t.ev.submit}
          </Button>
        </form>
      </Section>

      <Section title={t.ev.routes}>
        <p className="text-[12px] text-ink-3">{t.ev.routesHint}</p>
        {state.routes.length > 0 && (
          <ul className="divide-y divide-line rounded-lg border border-line text-[12.5px]">
            {state.routes.map((r) => (
              <li key={r.id} className="flex items-center gap-2 px-2.5 py-1.5">
                <span className="min-w-0 flex-1 truncate">
                  <span className="num font-medium">{r.line_id}</span> · {t.ev.services[r.service]} {r.size}
                </span>
                <span className="num shrink-0 text-ink-2">
                  {t.ev.net} {n(r.net_m, 3)} m
                </span>
                <IconButton
                  label={`${t.delete} ${r.line_id}`}
                  className="h-7 w-7 hover:text-err"
                  onClick={async () => {
                    await api.deleteRoute(r.id).catch(onError);
                    load();
                  }}
                >
                  <Trash2 size={13} />
                </IconButton>
              </li>
            ))}
          </ul>
        )}
        <form
          className="space-y-2"
          onSubmit={submit((fd) =>
            api.saveRoute(projectId, {
              line_id: String(fd.get("line_id") ?? ""),
              service: String(fd.get("service") ?? "electrical"),
              size: String(fd.get("size") ?? ""),
              location: String(fd.get("location") ?? ""),
              legs: String(fd.get("legs") ?? ""),
            }),
          )}
        >
          <div className="grid grid-cols-2 gap-2">
            <Field label={t.ev.lineId}>
              <Input name="line_id" required />
            </Field>
            <Field label={t.ev.service}>
              <Select name="service">
                {services.map((s) => (
                  <option key={s} value={s}>
                    {t.ev.services[s]}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t.ev.size}>
              <Input name="size" />
            </Field>
            <Field label={t.ev.location}>
              <Input name="location" />
            </Field>
          </div>
          <Field label={t.ev.routeInput} hint={t.ev.routeHint}>
            <Textarea name="legs" required placeholder={"3,0\n0,-4"} />
          </Field>
          <Button type="submit" size="sm" disabled={busy}>
            {t.ev.saveRoute}
          </Button>
        </form>
      </Section>

      <Section title={t.ev.history}>
        {subs.length === 0 ? (
          <p className="text-[12.5px] text-ink-3">{t.ev.none}</p>
        ) : (
          <ul className="space-y-2">
            {subs.map((e) => (
              <li key={e.id} className="rounded-lg border border-line p-2.5 text-[12.5px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate font-medium">{e.subject}</span>
                  <Badge tone={e.current ? "ok" : "neutral"}>{e.current ? t.ev.current : t.ev.superseded}</Badge>
                </div>
                <div className="mt-1 text-ink-2">
                  {e.kind === "qs_signoff" ? t.ev.signoff : t.ev.kinds[e.kind]} · {e.reviewer} · {e.created_at.slice(0, 16).replace("T", " ")}
                </div>
                <div className="text-ink-3">
                  {e.reference} · p.{e.page} · <span className="num">{e.sha256.slice(0, 12)}…</span>
                </div>
                {resultText(e, t, n) && <div className="num mt-1 font-medium text-ink">{resultText(e, t, n)}</div>}
                {e.comparison_valid === false && <div className="mt-1 text-warn">{t.ev.invalid}</div>}
                <a href={evidenceFile(e.id)} className="mt-1 inline-flex items-center gap-1 text-brand hover:underline">
                  <Download size={13} /> {t.ev.download} · {e.filename}
                </a>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
