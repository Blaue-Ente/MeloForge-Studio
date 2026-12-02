import { useEffect, useState } from "react";

// Novita's video models (short AI scene and Settings). Atelier clips use Atelier's own list instead.
export type VideoModel = { id: string; name: string; resolutions: string[]; min_seconds: number; max_seconds: number };
export type VideoCatalog = { models: VideoModel[]; default: string; max_seconds: number; configured: boolean };
export const FALLBACK_VIDEO: VideoCatalog = { models: [{ id: "MiniMax-H3", name: "MiniMax H3", resolutions: ["768P", "2K"], min_seconds: 4, max_seconds: 15 }], default: "MiniMax-H3", max_seconds: 8, configured: false };

export function useVideoModels(): VideoCatalog {
  const [catalog, setCatalog] = useState<VideoCatalog>(FALLBACK_VIDEO);
  useEffect(() => { void fetch("/api/v1/providers/novita/video-models").then((r) => r.ok ? r.json() : FALLBACK_VIDEO).then((d: VideoCatalog) => setCatalog(d.models?.length ? d : FALLBACK_VIDEO)).catch(() => undefined); }, []);
  return catalog;
}
