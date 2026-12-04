"use client";

import { FolderOpen, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Brand, LangToggle, VisionSettings } from "@/components/TopBar";
import { Button, Dialog, Field, IconButton, Input, Select, Spinner, useToast } from "@/components/ui";
import { api, type ProjectSummary } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const CURRENCIES = ["AED", "SAR", "QAR", "KWD", "BHD", "OMR", "USD", "EUR"];

export default function Home() {
  const { t, lang } = useI18n();
  const toast = useToast();
  const router = useRouter();
  const [list, setList] = useState<ProjectSummary[] | null>(null);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ name: "", client: "", location: "", currency: "AED" });
  const [busy, setBusy] = useState(false);

  const load = () => api.projects().then(setList).catch((e) => toast(e.message, "err"));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.name.trim()) return;
    setBusy(true);
    try {
      const p = await api.createProject(form);
      router.push(`/projects/${p.id}`);
    } catch (err) {
      toast((err as Error).message, "err");
      setBusy(false);
    }
  };

  const remove = async (p: ProjectSummary) => {
    if (!confirm(t.confirmDeleteProject)) return;
    await api.deleteProject(p.id);
    load();
  };

  return (
    <div className="min-h-full">
      <header className="sticky top-0 z-20 border-b border-line bg-surface/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4">
          <Brand />
          <div className="flex items-center gap-1">
            <VisionSettings />
            <LangToggle />
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8">
        <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight">{t.projects}</h1>
            <p className="mt-1 text-sm text-ink-3">{t.company}</p>
          </div>
          <Button variant="primary" icon={<Plus size={17} />} onClick={() => setOpen(true)}>
            {t.newProject}
          </Button>
        </div>

        {list === null ? (
          <div className="flex justify-center py-20 text-ink-3">
            <Spinner size={22} />
          </div>
        ) : list.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-line-strong bg-surface px-6 py-16 text-center">
            <FolderOpen className="mx-auto mb-3 text-gold" size={36} />
            <h2 className="text-base font-semibold">{t.noProjects}</h2>
            <p className="mx-auto mt-1 max-w-md text-sm text-ink-3">{t.noProjectsHint}</p>
            <Button variant="primary" className="mt-5" icon={<Plus size={17} />} onClick={() => setOpen(true)}>
              {t.newProject}
            </Button>
          </div>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {list.map((p) => (
              <li key={p.id} className="group relative rounded-xl border border-line bg-surface shadow-[var(--shadow)] transition hover:border-brand/40">
                <Link href={`/projects/${p.id}`} className="block p-4 pe-12">
                  <div className="truncate text-[15px] font-semibold">{p.name}</div>
                  <div className="mt-0.5 truncate text-[13px] text-ink-3">{[p.client, p.location].filter(Boolean).join(" · ") || "—"}</div>
                  <div className="mt-4 flex gap-4 text-[12.5px] text-ink-2">
                    <span>
                      <b className="num font-semibold text-ink">{p.drawing_count}</b> {t.drawings}
                    </span>
                    <span>
                      <b className="num font-semibold text-ink">{p.room_count}</b> {t.rooms}
                    </span>
                    <span className="ms-auto text-ink-3">
                      {p.updated_at ? new Date(p.updated_at).toLocaleDateString(lang === "ar" ? "ar-AE" : "en-GB") : ""}
                    </span>
                  </div>
                </Link>
                <IconButton
                  label={t.delete}
                  onClick={() => remove(p)}
                  className="absolute end-2 top-2 h-9 w-9 opacity-60 hover:text-err group-hover:opacity-100"
                >
                  <Trash2 size={16} />
                </IconButton>
              </li>
            ))}
          </ul>
        )}
      </main>

      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title={t.newProject}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)}>
              {t.cancel}
            </Button>
            <Button variant="primary" type="submit" form="new-project" disabled={busy || !form.name.trim()}>
              {busy && <Spinner />}
              {t.create}
            </Button>
          </>
        }
      >
        <form id="new-project" onSubmit={create} className="space-y-3">
          <Field label={t.projectName}>
            <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label={t.client}>
              <Input value={form.client} onChange={(e) => setForm({ ...form, client: e.target.value })} />
            </Field>
            <Field label={t.location}>
              <Input value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} />
            </Field>
          </div>
          <Field label={t.currency}>
            <Select value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })}>
              {CURRENCIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </Field>
        </form>
      </Dialog>
    </div>
  );
}
