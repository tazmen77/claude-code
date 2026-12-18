export type Category = "wet" | "kitchen" | "dry" | "external" | "excluded";

export interface RoomQty {
  area_m2: number | null;
  perimeter_m: number | null;
  source: string;
  wall_tile_m2: number | null;
  wall_paint_m2: number | null;
  skirting_m: number | null;
  ceiling_m2: number | null;
  waterproof_m2: number | null;
  doors: number;
  counter_band: boolean;
  counter_assumed: boolean;
  counter_source: "" | "manual" | "drawing" | "assumed";
  counter_m: number | null;
  shares: ShareQty[];
  split_error: string;
  wall_transition: { name: string; finishes: RoomFinishes }[];
  height_m: number | null;
}

export type FinishKind = "floor" | "wall" | "ceiling" | "skirting" | "ext_floor" | "ext_wall" | "roof" | "other";

export interface FinishEntry {
  kind: FinishKind;
  description: string;
  treatment?: "tile" | "paint" | "mixed" | "other";
  source?: string;
}

export type RoomFinishes = Partial<Record<"floor" | "wall" | "ceiling" | "skirting", string>>;

export interface ShareQty {
  name: string;
  category: Category;
  finishes: RoomFinishes;
  area_m2: number | null;
  wall_length_m: number | null;
  wall_tile_m2: number | null;
  wall_paint_m2: number | null;
  skirting_m: number | null;
  ceiling_m2: number | null;
  counter: boolean;
}

export interface RoomSplit {
  line: number[];
  markers: number[][];
  shares: { name: string; category: Category; finishes: RoomFinishes }[];
  source: string;
  estimated: boolean;
}

export interface CounterRun {
  from: number[];
  to: number[];
  length_m: number;
  depth_mm: number;
}

export interface Room {
  id: string;
  page_id: string;
  name: string;
  category: Category;
  category_locked: boolean;
  polygon: number[][];
  label_pos: number[] | null;
  label_dims_mm: number[] | null;
  area_source: string;
  manual_area_m2: number | null;
  manual_perimeter_m: number | null;
  height_m: number | null;
  doors: number | null;
  deduction_m2: number;
  finishes: RoomFinishes;
  finishes_source: "tag" | "manual" | "";
  counter_length_m: number | null;
  counter_auto_m: number | null;
  counter_runs: CounterRun[];
  split: RoomSplit | null;
  split_line: number[][] | null;
  source: "auto" | "vision" | "manual";
  confidence: number;
  reviewed: boolean;
  notes: string;
  qty: RoomQty;
}

export interface Label {
  name: string;
  dims_mm: number[] | null;
  area_m2: number | null;
  pos: number[];
  bbox: number[];
}

export interface PageInfo {
  id: string;
  drawing_id: string;
  index: number;
  width: number;
  height: number;
  has_text: boolean;
  title: string;
  level: string;
  sheet_type: string;
  include: boolean;
  mm_per_unit: number | null;
  scale_source: "none" | "text" | "labels" | "calibrated" | "set";
  scale_confirmed: boolean;
  scale_note: string;
  units: "pt" | "px";
  scale_text: number | null;
  label_count: number;
  room_count: number;
  img_w: number;
  img_h: number;
  rooms?: Room[];
  labels?: Label[];
}

export interface DrawingInfo {
  id: string;
  filename: string;
  kind: "pdf" | "image";
  page_count: number;
  pages: PageInfo[];
  error?: string;
}

export interface Rules {
  wet: string[];
  kitchen: string[];
  external: string[];
  dry: string[];
}

export interface Settings {
  ceiling_height_m: number | null;
  wet_wall_tile_height_m: number | null;
  kitchen_floor_as_wet: boolean;
  kitchen_wall_finish: "tile" | "paint" | "other";
  kitchen_wall_tile_height_m: number | null;
  counter_tile_band_m: number;
  skirting_height_mm: number;
  waterproof_upturn_m: number;
  door_width_m: number;
  door_height_m: number;
  default_doors_per_room: number;
  include_external: boolean;
  min_void_deduction_m2: number;
  dry_floor_finish: string;
  dry_ceiling_finish: string;
  include_mechanical: boolean;
  strict_validation: boolean;
  rules: Rules;
}

export interface ProjectSummary {
  id: string;
  name: string;
  client: string;
  location: string;
  currency: string;
  created_at: string;
  updated_at: string | null;
  drawing_count: number;
  room_count: number;
}

export interface Project extends ProjectSummary {
  settings: Settings;
  finishes: Record<string, FinishEntry>;
  items: Record<string, { rate?: number; wastage?: number }>;
  drawings: DrawingInfo[];
}

export interface BoqItem {
  key: string;
  finish_code: string | null;
  code: string;
  section: string;
  section_name: string;
  description: string;
  unit: string;
  unit_label: string;
  qty: number;
  wastage: number | null;
  qty_total: number;
  rate: number | null;
  amount: number | null;
  rooms: { id: string; name: string; qty: number }[];
}

export interface Issue {
  code: string;
  severity: "error" | "warning";
  text: string;
  page_id?: string;
}

export interface Boq {
  lang: string;
  currency: string;
  items: BoqItem[];
  issues: Issue[];
  assumptions: string[];
  ready: boolean;
  total: number | null;
}

export interface EvidenceRow {
  id: string;
  subject: string;
  kind: "document" | "steel" | "route" | "qs_signoff";
  filename: string;
  sha256: string;
  size: number;
  page: number;
  reference: string;
  reviewer: string;
  declaration: boolean;
  inputs: Record<string, unknown>;
  result: Record<string, unknown>;
  created_at: string;
  current: boolean;
  comparison_valid?: boolean;
}

export interface RecRow {
  code: string;
  unit: string;
  phase: string;
  app_qty: number | null;
  independent_qty: number | null;
  ref: string;
  status: "match" | "mismatch" | "missing" | "extra";
  note?: string;
  delta?: number;
  delta_pct?: number | null;
}

export interface Reconciliation {
  id: string;
  reviewer: string;
  document_id: string;
  scope: string;
  csv_sha256: string;
  fingerprint: string;
  complete: boolean;
  rows: RecRow[];
  created_at: string;
}

export interface ServiceRoute {
  id: string;
  line_id: string;
  service: "electrical" | "plumbing" | "mechanical";
  size: string;
  location: string;
  legs: number[][];
  net_m: number;
  updated_at: string;
}

export interface SignoffStatus {
  status: "none" | "mismatch" | "stale" | "reconciled" | "signed";
  fingerprint: string;
  reconciliation: Reconciliation | null;
  signoff: EvidenceRow | null;
}

export interface EvidenceState {
  submissions: EvidenceRow[];
  routes: ServiceRoute[];
  signoff: SignoffStatus;
  reconciliations: Reconciliation[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: init?.body instanceof FormData ? init?.headers : { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {}
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown) => JSON.stringify(body);

export const api = {
  health: () => req<{ ok: boolean; vision_configured: boolean }>("/health"),
  projects: () => req<ProjectSummary[]>("/projects"),
  createProject: (b: { name: string; client?: string; location?: string; currency?: string }) =>
    req<Project>("/projects", { method: "POST", body: json(b) }),
  project: (id: string) => req<Project>(`/projects/${id}`),
  patchProject: (
    id: string,
    b: Partial<Omit<Project, "settings" | "finishes">> & { settings?: Partial<Settings>; finishes?: Record<string, FinishEntry> },
  ) =>
    req<Project>(`/projects/${id}`, { method: "PATCH", body: json(b) }),
  deleteProject: (id: string) => req(`/projects/${id}`, { method: "DELETE" }),
  upload: (id: string, files: File[]) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    return req<DrawingInfo[]>(`/projects/${id}/drawings`, { method: "POST", body: fd });
  },
  deleteDrawing: (id: string) => req(`/drawings/${id}`, { method: "DELETE" }),
  page: (id: string) => req<PageInfo>(`/pages/${id}`),
  patchPage: (id: string, b: Partial<PageInfo> & { scale_ratio?: number }) =>
    req<PageInfo>(`/pages/${id}`, { method: "PATCH", body: json(b) }),
  calibrate: (id: string, p1: number[], p2: number[], distance_mm: number) =>
    req<PageInfo>(`/pages/${id}/calibrate`, { method: "POST", body: json({ p1, p2, distance_mm }) }),
  detect: (id: string, use_vision = false) =>
    req<{ info: Record<string, unknown>; page: PageInfo }>(`/pages/${id}/detect`, {
      method: "POST",
      body: json({ use_vision }),
    }),
  detectAll: (projectId: string, use_vision = false) =>
    req<{ pages: number; rooms: number; project: Project }>(`/projects/${projectId}/detect-all`, {
      method: "POST",
      body: json({ use_vision }),
    }),
  fill: (id: string, x: number, y: number) =>
    req<{ polygon: number[][]; area_units: number; perimeter_units: number }>(`/pages/${id}/fill`, {
      method: "POST",
      body: json({ x, y }),
    }),
  addRoom: (pageId: string, b: { name: string; polygon: number[][]; area_units?: number; perimeter_units?: number; category?: Category }) =>
    req<Room>(`/pages/${pageId}/rooms`, { method: "POST", body: json(b) }),
  patchRoom: (id: string, b: Record<string, unknown>) => req<Room>(`/rooms/${id}`, { method: "PATCH", body: json(b) }),
  deleteRoom: (id: string) => req(`/rooms/${id}`, { method: "DELETE" }),
  boq: (id: string, lang: string) => req<Boq>(`/projects/${id}/boq?lang=${lang}`),
  patchItems: (id: string, items: Record<string, { rate?: number | null; wastage?: number | null }>) =>
    req(`/projects/${id}/items`, { method: "PATCH", body: json({ items }) }),
  evidence: (pid: string) => req<EvidenceState>(`/projects/${pid}/evidence`),
  addEvidence: (pid: string, fd: FormData) => req<EvidenceRow>(`/projects/${pid}/evidence`, { method: "POST", body: fd }),
  reconcile: (pid: string, fd: FormData) =>
    req<{ reconciliation: Reconciliation; signoff: SignoffStatus }>(`/projects/${pid}/reconcile`, { method: "POST", body: fd }),
  saveRoute: (pid: string, b: { line_id: string; service: string; size: string; location: string; legs: string }) =>
    req<ServiceRoute>(`/projects/${pid}/routes`, { method: "POST", body: json(b) }),
  deleteRoute: (rid: string) => req(`/routes/${rid}`, { method: "DELETE" }),
  visionStatus: () => req<{ configured: boolean; from_env: boolean; stored: boolean; model: string }>("/settings/vision"),
  setVisionKey: (api_key: string | null) => req("/settings/vision", { method: "PUT", body: json({ api_key }) }),
};

export const evidenceFile = (id: string) => `/api/evidence/${id}/file`;
export const independentTemplate = (pid: string) => `/api/projects/${pid}/independent-template.csv`;

export const pageImage = (id: string, size: "full" | "thumb" = "full") => `/api/pages/${id}/image?size=${size}`;
