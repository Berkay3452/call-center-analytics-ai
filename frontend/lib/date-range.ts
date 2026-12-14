/** Panel ve çağrı listesinde ortak tarih aralığı seçenekleri (anahtar = gün sayısı). */
export const DATE_RANGE_OPTIONS = [
  { value: "7", label: "Son 1 hafta" },
  { value: "30", label: "Son 1 ay" },
  { value: "180", label: "Son 6 ay" },
  { value: "365", label: "Son 1 sene" },
];

const istanbulDay = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul" });

/** Gün sayısından bugün dahil ISO tarih aralığı (Europe/Istanbul) üretir. */
export function dateRangeFor(rangeKey: string): { date_from?: string; date_to?: string } {
  const days = parseInt(rangeKey, 10);
  if (Number.isNaN(days) || days <= 0) return {};
  const now = Date.now();
  return {
    date_from: istanbulDay.format(new Date(now - (days - 1) * 86_400_000)),
    date_to: istanbulDay.format(new Date(now)),
  };
}
