type ReadingEntry = { id: number; title: string; progress: number; at: number };

export function recentReading(): ReadingEntry[] {
  try {
    const records: unknown = JSON.parse(localStorage.getItem("iw-recent-reading") || "[]");
    if (!Array.isArray(records)) return [];
    return records.filter((r): r is ReadingEntry =>
      r && Number.isInteger(r.id) && r.id > 0 && typeof r.title === "string" &&
      Number.isFinite(r.progress) && r.progress >= 0 && r.progress <= 100 && Number.isFinite(r.at)
    ).sort((a,b) => b.at - a.at);
  } catch { return []; }
}
