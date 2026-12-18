"use client";

import { Eye, KeyRound, Languages } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { Badge, Button, Dialog, Field, IconButton, Input, useToast } from "./ui";

export function LangToggle() {
  const { lang, setLang, t } = useI18n();
  return (
    <button
      onClick={() => setLang(lang === "en" ? "ar" : "en")}
      className="inline-flex h-10 items-center gap-1.5 rounded-lg px-3 text-[13px] font-medium text-ink-2 hover:bg-surface-2 hover:text-ink"
      aria-label={t.language}
    >
      <Languages size={17} />
      {lang === "en" ? t.arabic : t.english}
    </button>
  );
}

export function VisionSettings() {
  const { t } = useI18n();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<{ configured: boolean; from_env: boolean; stored: boolean; model: string } | null>(null);
  const [key, setKey] = useState("");
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (open) api.visionStatus().then(setStatus).catch(() => {});
  }, [open]);
  const save = async (k: string | null) => {
    try {
      await api.setVisionKey(k);
      setKey("");
      setStatus(await api.visionStatus());
      toast(t.saved, "ok");
    } catch (e) {
      toast(String((e as Error).message), "err");
    }
  };
  return (
    <>
      <IconButton label={t.vision} onClick={() => setOpen(true)}>
        <KeyRound size={18} />
      </IconButton>
      <Dialog open={open} onClose={() => setOpen(false)} title={t.vision}>
        <div className="space-y-4">
          <p className="text-sm text-ink-2">{t.visionHint}</p>
          <div className="flex items-center gap-2 text-sm">
            <Badge tone={status?.configured ? "ok" : "neutral"}>{status?.configured ? t.visionOn : t.visionOff}</Badge>
            {status && <span className="text-ink-3 num">{status.model}</span>}
          </div>
          {!status?.from_env && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (key.trim()) save(key.trim());
              }}
              className="space-y-3"
            >
              <Field label={t.apiKey}>
                <div className="relative">
                  <Input
                    type={show ? "text" : "password"}
                    autoComplete="off"
                    spellCheck={false}
                    value={key}
                    onChange={(e) => setKey(e.target.value)}
                    placeholder="sk-ant-…"
                    className="pe-10 num"
                  />
                  <button
                    type="button"
                    onClick={() => setShow((s) => !s)}
                    className="absolute inset-y-0 end-0 flex w-10 items-center justify-center text-ink-3"
                    aria-label="show"
                  >
                    <Eye size={16} />
                  </button>
                </div>
              </Field>
              <div className="flex justify-between gap-2">
                {status?.stored ? (
                  <Button type="button" variant="danger" size="sm" onClick={() => save(null)}>
                    {t.removeKey}
                  </Button>
                ) : (
                  <span />
                )}
                <Button type="submit" variant="primary" size="sm" disabled={!key.trim()}>
                  {t.save}
                </Button>
              </div>
            </form>
          )}
        </div>
      </Dialog>
    </>
  );
}

export function Brand({ sub }: { sub?: React.ReactNode }) {
  const { t } = useI18n();
  return (
    <Link href="/" className="flex min-w-0 items-center gap-2.5">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/logo.jpg" alt="" width={32} height={32} className="h-8 w-8 shrink-0 rounded-full" />
      <span className="min-w-0 leading-tight">
        <span className="block truncate text-[14px] font-semibold text-ink">{t.app}</span>
        <span className="block truncate text-[11.5px] text-ink-3">{sub ?? t.company}</span>
      </span>
    </Link>
  );
}
