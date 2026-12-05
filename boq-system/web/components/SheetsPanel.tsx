"use client";

import { FileText, Image as ImageIcon, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { pageImage, type DrawingInfo } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { Badge, cx, IconButton, Spinner } from "./ui";

export function UploadZone({ onFiles, busy, large }: { onFiles: (f: File[]) => void; busy: boolean; large?: boolean }) {
  const { t } = useI18n();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => !busy && input.current?.click()}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (!busy && e.dataTransfer.files.length) onFiles([...e.dataTransfer.files]);
      }}
      className={cx(
        "flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed text-center transition-colors",
        large ? "gap-3 px-6 py-14" : "gap-1.5 px-3 py-4",
        over ? "border-brand bg-brand-soft" : "border-line-strong bg-surface hover:border-brand/60",
      )}
    >
      {busy ? <Spinner size={large ? 28 : 18} /> : <Upload size={large ? 30 : 18} className="text-brand" />}
      <div className={cx("font-medium", large ? "text-base" : "text-[13px]")}>{busy ? t.uploading : t.upload}</div>
      {!busy && <div className="text-[12px] text-ink-3">{t.uploadHint}</div>}
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.webp,.bmp,application/pdf,image/*"
        onChange={(e) => {
          if (e.target.files?.length) onFiles([...e.target.files]);
          e.target.value = "";
        }}
      />
    </div>
  );
}

export function SheetsPanel({
  drawings,
  pageId,
  onPick,
  onUpload,
  uploading,
  onDeleteDrawing,
}: {
  drawings: DrawingInfo[];
  pageId: string | null;
  onPick: (id: string) => void;
  onUpload: (f: File[]) => void;
  uploading: boolean;
  onDeleteDrawing: (id: string) => void;
}) {
  const { t, fmt } = useI18n();
  return (
    <div className="flex h-full flex-col">
      <div className="p-3">
        <UploadZone onFiles={onUpload} busy={uploading} />
      </div>
      <div className="scroll-thin flex-1 space-y-4 overflow-y-auto px-3 pb-4">
        {drawings.map((d) => (
          <section key={d.id}>
            <div className="mb-1.5 flex items-center gap-1.5 px-1">
              {d.kind === "pdf" ? <FileText size={14} className="shrink-0 text-ink-3" /> : <ImageIcon size={14} className="shrink-0 text-ink-3" />}
              <span className="min-w-0 flex-1 truncate text-[12.5px] font-medium text-ink-2" title={d.filename}>
                {d.filename}
              </span>
              <span className="num text-[11.5px] text-ink-3">{d.page_count}</span>
              <IconButton
                label={t.delete}
                className="h-7 w-7 hover:text-err"
                onClick={() => confirm(`${t.delete}: ${d.filename}?`) && onDeleteDrawing(d.id)}
              >
                <Trash2 size={14} />
              </IconButton>
            </div>
            <ul className="grid grid-cols-2 gap-2">
              {d.pages.map((pg) => (
                <li key={pg.id}>
                  <button
                    onClick={() => onPick(pg.id)}
                    className={cx(
                      "group w-full overflow-hidden rounded-lg border bg-surface text-start transition",
                      pg.id === pageId ? "border-brand ring-2 ring-brand/25" : "border-line hover:border-line-strong",
                      !pg.include && "opacity-60",
                    )}
                  >
                    <div className="relative aspect-[4/3] bg-surface-2">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={pageImage(pg.id, "thumb")} alt="" loading="lazy" className="h-full w-full object-contain" />
                      <span className="num absolute start-1 top-1 rounded bg-ink/75 px-1 text-[10.5px] text-white">{pg.index + 1}</span>
                      {pg.room_count > 0 && (
                        <span className="absolute end-1 top-1 rounded bg-brand px-1 text-[10.5px] text-white">
                          {fmt(t.roomsOnSheet, { n: pg.room_count })}
                        </span>
                      )}
                    </div>
                    <div className="space-y-1 px-2 py-1.5">
                      <div className="truncate text-[12px] font-medium" title={pg.title || pg.level}>
                        {pg.level || pg.title || `${t.page} ${pg.index + 1}`}
                      </div>
                      <div className="flex flex-wrap gap-1">
                        <Badge tone={pg.has_text ? "brand" : "gold"}>{pg.has_text ? t.vector : t.scanned}</Badge>
                        {pg.sheet_type !== "unknown" && <Badge>{t.sheetType[pg.sheet_type] ?? pg.sheet_type}</Badge>}
                      </div>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
