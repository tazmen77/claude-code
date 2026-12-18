"use client";

import { Check, Layers, PanelRight, ScanSearch, Sparkles, X } from "lucide-react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BoqPanel } from "@/components/BoqPanel";
import { RoomDetail, RoomsList } from "@/components/RoomsPanel";
import { RulesPanel } from "@/components/RulesPanel";
import { SheetsPanel, UploadZone } from "@/components/SheetsPanel";
import { Brand, LangToggle, VisionSettings } from "@/components/TopBar";
import { EvidencePanel } from "@/components/EvidencePanel";
import { Badge, Button, cx, Dialog, Field, IconButton, Input, NumberInput, Select, Spinner, Tabs, useToast } from "@/components/ui";
import { type Tool, Viewer } from "@/components/Viewer";
import { api, type Boq, type Category, type PageInfo, type Project, type Room, type Settings } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Tab = "rooms" | "rules" | "boq" | "evidence";

export default function Workspace() {
  const { id } = useParams<{ id: string }>();
  const { t, fmt, lang } = useI18n();
  const toast = useToast();
  const [project, setProject] = useState<Project | null>(null);
  const [pageId, setPageId] = useState<string | null>(null);
  const [page, setPage] = useState<PageInfo | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>("select");
  const [tab, setTab] = useState<Tab>("rooms");
  const [boq, setBoq] = useState<Boq | null>(null);
  const [uploading, setUploading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [leftOpen, setLeftOpen] = useState(false);
  const [rightOpen, setRightOpen] = useState(false);
  const [calib, setCalib] = useState<{ p1: number[]; p2: number[] } | null>(null);
  const [calibMm, setCalibMm] = useState<number | null>(null);
  const [pending, setPending] = useState<{ polygon: number[][]; area_units?: number; perimeter_units?: number } | null>(null);
  const [pendingName, setPendingName] = useState("");
  const [pendingCat, setPendingCat] = useState<Category | "">("");
  const [ratio, setRatio] = useState<number | null>(null);
  const [visionOn, setVisionOn] = useState(false);

  const err = useCallback((e: unknown) => toast((e as Error).message || t.error, "err"), [toast, t.error]);

  const loadProject = useCallback(async () => {
    const p = await api.project(id);
    setProject(p);
    return p;
  }, [id]);

  const loadBoq = useCallback(() => api.boq(id, lang).then(setBoq).catch(() => {}), [id, lang]);

  useEffect(() => {
    loadProject()
      .then((p) => {
        const pages = p.drawings.flatMap((d) => d.pages);
        const first = pages.find((pg) => pg.include && pg.room_count > 0) || pages.find((pg) => pg.include) || pages[0];
        if (first) setPageId(first.id);
      })
      .catch(err);
    api.health().then((h) => setVisionOn(h.vision_configured)).catch(() => {});
  }, [loadProject, err]);

  useEffect(() => {
    loadBoq();
  }, [loadBoq]);

  useEffect(() => {
    if (!pageId) return setPage(null);
    setSelectedId(null);
    api.page(pageId).then(setPage).catch(err);
  }, [pageId, err]);

  // refresh BOQ shortly after edits
  const boqTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const touch = useCallback(() => {
    clearTimeout(boqTimer.current);
    boqTimer.current = setTimeout(loadBoq, 400);
  }, [loadBoq]);

  const rooms = page?.rooms ?? [];
  const selected = rooms.find((r) => r.id === selectedId) || null;

  const replaceRoom = (r: Room) => setPage((pg) => (pg ? { ...pg, rooms: pg.rooms!.map((x) => (x.id === r.id ? r : x)) } : pg));
  const refreshPage = async () => {
    if (!pageId) return;
    const pg = await api.page(pageId);
    setPage(pg);
    syncPageSummary(pg);
    touch();
  };
  const syncPageSummary = (pg: PageInfo) =>
    setProject((p) =>
      p
        ? {
            ...p,
            drawings: p.drawings.map((d) => ({
              ...d,
              pages: d.pages.map((x) => (x.id === pg.id ? { ...x, ...pg, rooms: undefined, labels: undefined, room_count: pg.rooms?.length ?? x.room_count } : x)),
            })),
          }
        : p,
    );

  const upload = async (files: File[]) => {
    setUploading(true);
    try {
      const res = await api.upload(id, files);
      const failed = res.filter((d) => d.error);
      if (failed.length) err(new Error(failed.map((d) => d.error).join("; ")));
      const p = await loadProject();
      const firstNew = res.flatMap((d) => d.pages).find((pg) => pg.include) || res[0]?.pages[0];
      if (firstNew) setPageId(firstNew.id);
      else if (!pageId && p.drawings[0]?.pages[0]) setPageId(p.drawings[0].pages[0].id);
      setLeftOpen(false);
    } catch (e) {
      err(e);
    } finally {
      setUploading(false);
    }
  };

  const detect = async (useVision = false) => {
    if (!page) return;
    if (rooms.some((r) => r.source !== "manual" && !r.reviewed) && !confirm(t.confirmDetect)) return;
    setBusy(true);
    try {
      const res = await api.detect(page.id, useVision);
      setPage(res.page);
      syncPageSummary(res.page);
      touch();
      if (res.info.needs_vision_key) toast(t.needsVision, "info");
      else toast(fmt(t.detected, { n: res.page.rooms?.length ?? 0 }), "ok");
      setTab("rooms");
    } catch (e) {
      err(e);
    } finally {
      setBusy(false);
    }
  };

  const detectAll = async () => {
    if (!confirm(t.confirmDetect)) return;
    setBusy(true);
    try {
      const res = await api.detectAll(id, false);
      setProject(res.project);
      if (pageId) setPage(await api.page(pageId));
      touch();
      toast(fmt(t.detectedAll, { n: res.rooms, m: res.pages }), "ok");
    } catch (e) {
      err(e);
    } finally {
      setBusy(false);
    }
  };

  const patchPage = async (b: Parameters<typeof api.patchPage>[1]) => {
    if (!page) return;
    try {
      const pg = await api.patchPage(page.id, b);
      setPage(pg);
      syncPageSummary(pg);
      touch();
    } catch (e) {
      err(e);
    }
  };

  const patchRoom = async (rid: string, b: Record<string, unknown>) => {
    try {
      replaceRoom(await api.patchRoom(rid, b));
      touch();
      return true;
    } catch (e) {
      err(e);
      return false;
    }
  };

  const deleteRoom = async (rid: string) => {
    await api.deleteRoom(rid).catch(err);
    setSelectedId(null);
    refreshPage();
  };

  const onFill = async (x: number, y: number) => {
    if (!page) return;
    setBusy(true);
    try {
      const r = await api.fill(page.id, x, y);
      setPending(r);
      setPendingName("");
      setPendingCat("");
    } catch (e) {
      err(e);
    } finally {
      setBusy(false);
    }
  };

  const savePending = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!page || !pending) return;
    try {
      const r = await api.addRoom(page.id, { name: pendingName, ...pending, ...(pendingCat ? { category: pendingCat } : {}) });
      setPending(null);
      await refreshPage();
      setSelectedId(r.id);
      setTool("select");
      setTab("rooms");
    } catch (er) {
      err(er);
    }
  };

  const applyCalibration = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!page || !calib || !calibMm) return;
    try {
      const pg = await api.calibrate(page.id, calib.p1, calib.p2, calibMm);
      setPage(pg);
      syncPageSummary(pg);
      setCalib(null);
      setTool("select");
      touch();
    } catch (er) {
      err(er);
    }
  };

  const changeSettings = async (s: Partial<Settings>) => {
    if (!project) return;
    setProject({ ...project, settings: { ...project.settings, ...s } });
    try {
      const p = await api.patchProject(id, { settings: s });
      setProject(p);
      if (s.rules) await refreshPage();
      else if (pageId) api.page(pageId).then(setPage);
      touch();
    } catch (e) {
      err(e);
    }
  };

  const onItem = async (code: string, patch: { rate?: number | null; wastage?: number | null }) => {
    try {
      await api.patchItems(id, { [code]: patch });
      loadBoq();
    } catch (e) {
      err(e);
    }
  };

  const allPages = useMemo(() => project?.drawings.flatMap((d) => d.pages) ?? [], [project]);
  const scaleLabel = (pg: PageInfo) =>
    ({ none: t.scaleNone, text: t.scaleFromText, labels: t.scaleFromLabels, calibrated: t.scaleCalibrated, set: t.scaleFromSet })[pg.scale_source];
  const ratioOf = (pg: PageInfo) => (pg.mm_per_unit && pg.units === "pt" ? Math.round(pg.mm_per_unit / (25.4 / 72)) : null);

  if (!project)
    return (
      <div className="flex h-full items-center justify-center text-ink-3">
        <Spinner size={24} />
      </div>
    );

  const hasDrawings = project.drawings.length > 0;
  const errorsCount = boq?.issues.filter((i) => i.severity === "error").length ?? 0;

  const inspector = (
    <div className="flex h-full flex-col">
      <div className="border-b border-line p-3">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          items={[
            { value: "rooms", label: t.tabs.rooms, badge: rooms.length ? <span className="num text-[11px] text-ink-3">{rooms.length}</span> : undefined },
            { value: "rules", label: t.tabs.rules, badge: project.settings.ceiling_height_m === null ? <span className="h-1.5 w-1.5 rounded-full bg-err" /> : undefined },
            { value: "boq", label: t.tabs.boq, badge: errorsCount ? <span className="h-1.5 w-1.5 rounded-full bg-warn" /> : undefined },
            { value: "evidence", label: t.tabs.evidence },
          ]}
        />
      </div>
      <div className="scroll-thin flex-1 overflow-y-auto p-3">
        {tab === "rooms" &&
          page &&
          (selected ? (
            <RoomDetail
              key={selected.id}
              room={selected}
              settings={project.settings}
              schedule={project.finishes ?? {}}
              onPatch={(b) => patchRoom(selected.id, b)}
              onDelete={() => deleteRoom(selected.id)}
              onBack={() => setSelectedId(null)}
            />
          ) : (
            <RoomsList page={page} rooms={rooms} selectedId={selectedId} onSelect={setSelectedId} />
          ))}
        {tab === "rules" && (
          <RulesPanel
            settings={project.settings}
            onChange={changeSettings}
            schedule={project.finishes ?? {}}
            onSchedule={async (fin) => {
              setProject({ ...project, finishes: fin });
              try {
                setProject(await api.patchProject(id, { finishes: fin }));
                if (pageId) setPage(await api.page(pageId));
                touch();
              } catch (e) {
                err(e);
              }
            }}
          />
        )}
        {tab === "evidence" && (
          <EvidencePanel
            projectId={id}
            settings={project.settings}
            version={boq}
            onError={err}
            onDone={() => toast(t.saved, "ok")}
          />
        )}
        {tab === "boq" && (
          <BoqPanel
            projectId={id}
            boq={boq}
            onItem={onItem}
            onIssue={(pid) => {
              if (pid) setPageId(pid);
              else setTab("rules");
              setRightOpen(false);
            }}
          />
        )}
      </div>
    </div>
  );

  return (
    <div className="flex h-dvh flex-col">
      <header className="z-30 flex h-14 shrink-0 items-center gap-2 border-b border-line bg-surface px-3">
        {hasDrawings && (
          <IconButton label={t.sheetsPanel} className="lg:hidden" onClick={() => setLeftOpen(true)}>
            <Layers size={19} />
          </IconButton>
        )}
        <Brand sub={project.name} />
        <div className="ms-auto flex items-center gap-1">
          <VisionSettings />
          <LangToggle />
          {hasDrawings && (
            <IconButton label={t.inspector} className="xl:hidden" onClick={() => setRightOpen(true)}>
              <PanelRight size={19} />
            </IconButton>
          )}
        </div>
      </header>

      {!hasDrawings ? (
        <main className="flex flex-1 items-center justify-center p-6">
          <div className="w-full max-w-xl text-center">
            <h1 className="mb-1 text-lg font-semibold">{t.pickSheet}</h1>
            <p className="mb-5 text-sm text-ink-3">{t.pickSheetHint}</p>
            <UploadZone onFiles={upload} busy={uploading} large />
          </div>
        </main>
      ) : (
        <div className="relative flex min-h-0 flex-1">
          {/* sheets: docked on desktop, drawer on tablet */}
          <aside
            className={cx(
              "z-40 w-72 shrink-0 border-e border-line bg-surface",
              "max-lg:fixed max-lg:inset-y-0 max-lg:start-0 max-lg:shadow-[var(--shadow-lg)] max-lg:transition-transform",
              leftOpen ? "max-lg:translate-x-0" : "max-lg:ltr:-translate-x-full max-lg:rtl:translate-x-full",
            )}
          >
            <div className="flex h-12 items-center justify-between border-b border-line px-3 lg:hidden">
              <span className="text-sm font-semibold">{t.sheets}</span>
              <IconButton label={t.close} onClick={() => setLeftOpen(false)} className="h-9 w-9">
                <X size={18} />
              </IconButton>
            </div>
            <SheetsPanel
              drawings={project.drawings}
              pageId={pageId}
              onPick={(pid) => {
                setPageId(pid);
                setLeftOpen(false);
              }}
              onUpload={upload}
              uploading={uploading}
              onDeleteDrawing={async (did) => {
                await api.deleteDrawing(did).catch(err);
                const p = await loadProject();
                if (!p.drawings.some((d) => d.pages.some((pg) => pg.id === pageId))) setPageId(p.drawings[0]?.pages[0]?.id ?? null);
                touch();
              }}
            />
          </aside>

          <main className="flex min-w-0 flex-1 flex-col">
            {page && (
              <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-surface px-3 py-2">
                <div className="min-w-0">
                  <div className="truncate text-[13.5px] font-semibold">{page.level || page.title || `${t.page} ${page.index + 1}`}</div>
                  <div className="truncate text-[12px] text-ink-3">{allPages.length > 1 && `${t.page} ${page.index + 1} · `}{page.title}</div>
                </div>
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line px-2 py-1">
                  <span className="text-[12px] text-ink-3">{t.scale}</span>
                  <span className="num text-[13px] font-semibold">{ratioOf(page) ? `1:${ratioOf(page)}` : page.mm_per_unit ? `${page.mm_per_unit.toFixed(3)} mm/px` : "—"}</span>
                  <Badge tone={page.scale_source === "none" ? "err" : page.scale_confirmed ? "ok" : "gold"}>
                    {page.scale_confirmed ? t.scaleConfirmed : scaleLabel(page)}
                  </Badge>
                  {page.mm_per_unit && !page.scale_confirmed && (
                    <Button size="sm" variant="gold" className="h-7 px-2" icon={<Check size={14} />} onClick={() => patchPage({ scale_confirmed: true })}>
                      {t.confirmScale}
                    </Button>
                  )}
                  {page.units === "pt" && (
                    <form
                      className="flex items-center gap-1"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (ratio) patchPage({ scale_ratio: ratio });
                      }}
                    >
                      <span className="text-[12px] text-ink-3">1:</span>
                      <NumberInput value={ratio} onCommit={setRatio} step="1" className="h-7 w-16 px-1.5 text-[12.5px]" ariaLabel={t.setRatio} placeholder={String(ratioOf(page) ?? 100)} />
                      <Button size="sm" className="h-7 px-2" type="submit" disabled={!ratio}>
                        {t.save}
                      </Button>
                    </form>
                  )}
                </div>
                {page.scale_note && <span className="hidden text-[12px] text-ink-3 2xl:inline">{page.scale_note}</span>}
                <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
                  <input type="checkbox" className="h-4 w-4 accent-[var(--brand)]" checked={page.include} onChange={(e) => patchPage({ include: e.target.checked })} />
                  {t.included}
                </label>
                <div className="ms-auto flex gap-2">
                  <Button size="sm" icon={<Layers size={15} />} onClick={detectAll} disabled={busy}>
                    <span className="max-lg:hidden">{t.detectAll}</span>
                  </Button>
                  {visionOn && (
                    <Button size="sm" icon={<Sparkles size={15} />} onClick={() => detect(true)} disabled={busy}>
                      <span className="max-md:hidden">{t.detectVision}</span>
                    </Button>
                  )}
                  <Button size="sm" variant="primary" icon={busy ? <Spinner /> : <ScanSearch size={15} />} onClick={() => detect(false)} disabled={busy}>
                    {busy ? t.detecting : t.detect}
                  </Button>
                </div>
              </div>
            )}
            <div className="relative min-h-0 flex-1">
              {page ? (
                <Viewer
                  page={page}
                  rooms={rooms}
                  selectedId={selectedId}
                  onSelect={(rid) => {
                    setSelectedId(rid);
                    if (rid) setTab("rooms");
                  }}
                  tool={tool}
                  setTool={setTool}
                  busy={busy}
                  preview={pending?.polygon ?? null}
                  onCalibrate={(p1, p2) => {
                    setCalib({ p1, p2 });
                    setCalibMm(null);
                  }}
                  onFill={onFill}
                  onDraw={(poly) => {
                    setPending({ polygon: poly });
                    setPendingName("");
                    setPendingCat("");
                  }}
                  onEditPolygon={(rid, poly) => patchRoom(rid, { polygon: poly })}
                />
              ) : (
                <div className="flex h-full items-center justify-center text-ink-3">
                  <Spinner size={22} />
                </div>
              )}
            </div>
          </main>

          <aside
            className={cx(
              "z-40 w-[390px] shrink-0 border-s border-line bg-surface",
              "max-xl:fixed max-xl:inset-y-0 max-xl:end-0 max-xl:w-[min(420px,92vw)] max-xl:shadow-[var(--shadow-lg)] max-xl:transition-transform",
              rightOpen ? "max-xl:translate-x-0" : "max-xl:ltr:translate-x-full max-xl:rtl:-translate-x-full",
            )}
          >
            <div className="flex h-12 items-center justify-between border-b border-line px-3 xl:hidden">
              <span className="text-sm font-semibold">{t.inspector}</span>
              <IconButton label={t.close} onClick={() => setRightOpen(false)} className="h-9 w-9">
                <X size={18} />
              </IconButton>
            </div>
            <div className="h-full max-xl:h-[calc(100%-3rem)]">{inspector}</div>
          </aside>
          {(leftOpen || rightOpen) && (
            <div className="fixed inset-0 z-30 bg-black/30 xl:hidden" onClick={() => (setLeftOpen(false), setRightOpen(false))} />
          )}
        </div>
      )}

      <Dialog
        open={!!calib}
        onClose={() => setCalib(null)}
        title={t.calibrateTitle}
        footer={
          <>
            <Button variant="ghost" onClick={() => setCalib(null)}>
              {t.cancel}
            </Button>
            <Button variant="primary" type="submit" form="calib" disabled={!calibMm}>
              {t.calibrateApply}
            </Button>
          </>
        }
      >
        <form id="calib" onSubmit={applyCalibration}>
          <Field label={t.calibrateDistance}>
            <NumberInput value={calibMm} onCommit={setCalibMm} placeholder="1000" />
          </Field>
        </form>
      </Dialog>

      <Dialog
        open={!!pending}
        onClose={() => setPending(null)}
        title={t.newRoom}
        footer={
          <>
            <Button variant="ghost" onClick={() => setPending(null)}>
              {t.cancel}
            </Button>
            <Button variant="primary" type="submit" form="newroom">
              {t.save}
            </Button>
          </>
        }
      >
        <form id="newroom" onSubmit={savePending} className="space-y-3">
          <Field label={t.roomName}>
            <Input value={pendingName} onChange={(e) => setPendingName(e.target.value)} placeholder="BEDROOM 1" />
          </Field>
          <Field label={t.category}>
            <Select value={pendingCat} onChange={(e) => setPendingCat(e.target.value as Category | "")}>
              <option value="">Auto</option>
              {(["wet", "kitchen", "dry", "external", "excluded"] as Category[]).map((c) => (
                <option key={c} value={c}>
                  {t.cat[c]}
                </option>
              ))}
            </Select>
          </Field>
        </form>
      </Dialog>
    </div>
  );
}
