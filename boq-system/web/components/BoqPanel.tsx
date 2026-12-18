"use client";

import { CircleAlert, CircleCheck, Download, FileSpreadsheet, FileText, TriangleAlert } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { Boq } from "@/lib/api";
import { cx, NumberInput } from "./ui";

export function BoqPanel({
  projectId,
  boq,
  onItem,
  onIssue,
}: {
  projectId: string;
  boq: Boq | null;
  onItem: (code: string, patch: { rate?: number | null; wastage?: number | null }) => void;
  onIssue: (pageId?: string) => void;
}) {
  const { t, n } = useI18n();
  if (!boq) return null;
  const exp = (fmt: "xlsx" | "pdf", lang: "en" | "ar") => `/api/projects/${projectId}/export.${fmt}?lang=${lang}`;
  let lastSection = "";
  return (
    <div className="space-y-4">
      <div className={cx("rounded-xl border p-3", boq.ready ? "border-ok/30 bg-ok-soft" : "border-warn/30 bg-warn-soft")}>
        <div className={cx("flex items-center gap-2 text-[13.5px] font-semibold", boq.ready ? "text-ok" : "text-warn")}>
          {boq.ready ? <CircleCheck size={17} /> : <TriangleAlert size={17} />}
          {boq.ready ? t.ready : t.notReady}
        </div>
        {boq.issues.length > 0 && (
          <ul className="mt-2 space-y-1">
            {boq.issues.map((i, k) => (
              <li key={k}>
                <button
                  onClick={() => onIssue(i.page_id)}
                  className="flex w-full items-start gap-1.5 rounded px-1 py-0.5 text-start text-[12.5px] text-ink hover:bg-white/60"
                >
                  <CircleAlert size={14} className={cx("mt-0.5 shrink-0", i.severity === "error" ? "text-err" : "text-warn")} />
                  <span>{i.text}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {boq.items.length === 0 ? (
        <p className="py-6 text-center text-sm text-ink-3">{t.emptyBoq}</p>
      ) : (
        <div className="overflow-hidden rounded-xl border border-line bg-surface">
          <table className="w-full text-[12.5px]">
            <thead className="bg-brand text-white">
              <tr>
                <th className="px-2 py-2 text-start font-medium">{t.item}</th>
                <th className="px-2 py-2 text-end font-medium">{t.qty}</th>
                <th className="w-[68px] px-1 py-2 text-end font-medium">{t.wastage}</th>
                <th className="w-[84px] px-1 py-2 text-end font-medium">{t.rate}</th>
                <th className="px-2 py-2 text-end font-medium">{t.amount}</th>
              </tr>
            </thead>
            <tbody>
              {boq.items.map((it) => {
                const head = it.section !== lastSection;
                lastSection = it.section;
                return [
                  head && (
                    <tr key={`s-${it.section}`} className="bg-brand-soft">
                      <td colSpan={5} className="px-2 py-1.5 text-[12px] font-semibold text-brand">
                        {it.section} · {it.section_name}
                      </td>
                    </tr>
                  ),
                  <tr key={it.key} className="border-t border-line align-top">
                    <td className="px-2 py-2">
                      <div className="flex items-center gap-1.5">
                        <span className="num font-semibold text-ink-2">{it.code}</span>
                        {it.finish_code && <span className="num rounded bg-gold-soft px-1 text-[11px] font-semibold text-gold-ink">{it.finish_code}</span>}
                      </div>
                      <div className="mt-0.5 line-clamp-3 text-[12px] leading-snug text-ink-2" title={it.description}>
                        {it.description}
                      </div>
                    </td>
                    <td className="num whitespace-nowrap px-2 py-2 text-end font-medium">
                      {n(it.qty)}
                      <div className="text-[11px] font-normal text-ink-3">{it.unit_label}</div>
                    </td>
                    <td className="px-1 py-1.5">
                      <NumberInput ariaLabel={`${t.wastage} ${it.code}`} value={it.wastage} onCommit={(v) => onItem(it.key, { wastage: v })} className="h-8 px-1.5 text-[12.5px]" />
                    </td>
                    <td className="px-1 py-1.5">
                      <NumberInput ariaLabel={`${t.rate} ${it.code}`} value={it.rate} onCommit={(v) => onItem(it.key, { rate: v })} className="h-8 px-1.5 text-[12.5px]" />
                    </td>
                    <td className="num whitespace-nowrap px-2 py-2 text-end font-medium">{it.amount === null ? "—" : n(it.amount)}</td>
                  </tr>,
                ];
              })}
            </tbody>
            <tfoot>
              <tr className="border-t-2 border-brand">
                <td colSpan={4} className="px-2 py-2 font-semibold">
                  {t.total} ({boq.currency})
                </td>
                <td className="num px-2 py-2 text-end font-semibold">{boq.total === null ? "—" : n(boq.total)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}

      <div className="rounded-xl border border-line bg-surface p-3">
        <div className="mb-2 flex items-center gap-1.5 text-[13px] font-semibold">
          <Download size={15} /> {t.export}
        </div>
        <div className="grid grid-cols-2 gap-2">
          {(["en", "ar"] as const).map((l) => (
            <div key={l} className="space-y-1.5">
              <div className="text-[12px] text-ink-3">{l === "en" ? t.english : t.arabic}</div>
              <a href={exp("xlsx", l)} className="flex h-9 items-center justify-center gap-1.5 rounded-lg border border-line-strong text-[13px] font-medium hover:bg-surface-2">
                <FileSpreadsheet size={15} className="text-ok" /> {t.excel}
              </a>
              <a href={exp("pdf", l)} className="flex h-9 items-center justify-center gap-1.5 rounded-lg border border-line-strong text-[13px] font-medium hover:bg-surface-2">
                <FileText size={15} className="text-err" /> {t.pdf}
              </a>
            </div>
          ))}
        </div>
      </div>

      {boq.assumptions.length > 0 && (
        <details className="rounded-xl border border-line bg-surface p-3 text-[12.5px] text-ink-2">
          <summary className="cursor-pointer font-semibold text-ink">{t.assumptions}</summary>
          <ul className="mt-2 list-disc space-y-1 ps-5">
            {boq.assumptions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
