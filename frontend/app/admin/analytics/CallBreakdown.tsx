"use client";

import { Fragment, useEffect, useState } from "react";
import Link from "next/link";
import { getCalls } from "@/lib/api/client";
import type { PeriodQueryFilter } from "@/lib/api/client";
import type { CallListItem } from "@/lib/api/types";
import { SentimentBadge } from "@/components/SentimentBadge";
import { Badge, Card, CardHeader, Select } from "@/components/ui";
import {
  CALL_TYPE_LABELS,
  EMPTY_LABEL,
  labelOf,
  LOSS_REASON_LABELS,
  REQUEST_CATEGORY_LABELS,
  SENTIMENT_LABELS,
  URGENCY_LABELS,
} from "@/lib/types";

const SALES_LABELS = { satisa_donustu: "Satışa dönüştü", kaybedildi: "Kaybedildi", beklemede: "Beklemede" };
const UNKNOWN = "Belirtilmemiş";
const MAX_CALLS = 1000;

type GroupBy =
  | "duygu"
  | "sikayet"
  | "kategori"
  | "aciliyet"
  | "tip"
  | "satis"
  | "kayip"
  | "marina";

const GROUP_OPTIONS: { value: GroupBy; label: string }[] = [
  { value: "duygu", label: "Müşteri duygusu" },
  { value: "sikayet", label: "Şikâyet durumu" },
  { value: "kategori", label: "Talep kategorisi" },
  { value: "aciliyet", label: "Aciliyet" },
  { value: "tip", label: "Çağrı tipi" },
  { value: "satis", label: "Satış sonucu" },
  { value: "kayip", label: "Satış kaçırma sebebi" },
  { value: "marina", label: "Marina" },
];

/** Grafiklerle aynı sayım kuralı: her çağrı seçilen gruplamada tek bir gruba girer. */
function groupOf(call: CallListItem, by: GroupBy): string | null {
  switch (by) {
    case "duygu":
      return call.sentiment ? SENTIMENT_LABELS[call.sentiment] : UNKNOWN;
    case "sikayet":
      return call.complaint == null ? UNKNOWN : call.complaint ? "Şikâyetli" : "Şikâyet yok";
    case "kategori":
      return call.request_category ? labelOf(REQUEST_CATEGORY_LABELS, call.request_category) : UNKNOWN;
    case "aciliyet":
      return call.urgency ? labelOf(URGENCY_LABELS, call.urgency) : UNKNOWN;
    case "tip":
      return call.call_type ? labelOf(CALL_TYPE_LABELS, call.call_type) : UNKNOWN;
    case "satis":
      return call.sales_outcome ? SALES_LABELS[call.sales_outcome] : UNKNOWN;
    case "kayip":
      if (call.sales_outcome !== "kaybedildi" || !call.loss_reason) return null;
      return labelOf(LOSS_REASON_LABELS, call.loss_reason);
    case "marina":
      return call.marina || UNKNOWN;
  }
}

async function fetchAllCalls(filter: PeriodQueryFilter): Promise<CallListItem[]> {
  const all: CallListItem[] = [];
  for (let page = 1; all.length < MAX_CALLS; page++) {
    const data = await getCalls({ ...filter, page, page_size: 100 });
    all.push(...data.items);
    if (data.items.length === 0 || all.length >= data.total) break;
  }
  return all;
}

const dateTime = new Intl.DateTimeFormat("tr-TR", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Istanbul",
});

/** Paneldeki sayıların hangi çağrılardan geldiğini gösteren gruplu döküm. */
export function CallBreakdown({
  dateFrom,
  dateTo,
  marina,
  refreshKey,
}: {
  dateFrom?: string;
  dateTo?: string;
  marina?: string;
  refreshKey: number;
}) {
  const [calls, setCalls] = useState<CallListItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [groupBy, setGroupBy] = useState<GroupBy>("duygu");
  const [only, setOnly] = useState<string | null>(null);

  useEffect(() => {
    let ignore = false;
    fetchAllCalls({ date_from: dateFrom, date_to: dateTo, marina })
      .then((items) => {
        if (!ignore) {
          setCalls(items);
          setFailed(false);
        }
      })
      .catch(() => {
        if (!ignore) setFailed(true);
      });
    return () => {
      ignore = true;
    };
  }, [dateFrom, dateTo, marina, refreshKey]);

  const groups = new Map<string, CallListItem[]>();
  for (const call of calls ?? []) {
    const key = groupOf(call, groupBy);
    if (key === null) continue;
    groups.set(key, [...(groups.get(key) ?? []), call]);
  }
  // Küçük ve dikkat isteyen gruplar (ör. Olumsuz) aşağıda kaybolmasın.
  const rank = (label: string) => (label === "Olumsuz" || label === "Şikâyetli" ? 0 : label === UNKNOWN ? 2 : 1);
  const sorted = [...groups.entries()].sort(
    (a, b) => rank(a[0]) - rank(b[0]) || b[1].length - a[1].length,
  );
  const active = only && groups.has(only) ? only : null;
  const visible = active ? sorted.filter(([label]) => label === active) : sorted;
  const newest = calls?.[0];

  const chip = (selected: boolean) =>
    `rounded-full border px-3 py-1 text-xs font-medium ${selected ? "border-brand-800 bg-brand-800 text-white" : "border-slate-200 bg-white text-slate-700 hover:border-brand-600"}`;

  return (
    <Card className="min-w-0" data-testid="call-breakdown">
      <CardHeader
        title="Rakamların Dökümü"
        description="Yukarıdaki sayılar hangi çağrılardan geliyor? Liste 15 saniyede bir kendiliğinden güncellenir."
      />
      {failed && calls === null && (
        <p role="alert" className="text-sm text-red-700">Çağrı listesi alınamadı.</p>
      )}
      {newest && (
        <p className="mb-3 rounded-lg bg-brand-50 px-3 py-2 text-xs text-slate-700">
          <span className="font-semibold text-brand-800">Son çağrı:</span> {newest.customer_name ?? "İsimsiz Arayan"} ·{" "}
          {dateTime.format(new Date(newest.started_at))} · Kategori: {groupOf(newest, "kategori")} · Aciliyet:{" "}
          {groupOf(newest, "aciliyet")} · Duygu: {groupOf(newest, "duygu")} · Satış: {groupOf(newest, "satis")}
        </p>
      )}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <label htmlFor="breakdown-group" className="text-xs font-medium text-slate-700">
          Grupla:
        </label>
        <div className="w-56">
        <Select
          id="breakdown-group"
          value={groupBy}
          onChange={(e) => {
            setGroupBy(e.target.value as GroupBy);
            setOnly(null);
          }}
          className="w-auto"
        >
          {GROUP_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
        </div>
        <button type="button" aria-pressed={active === null} className={chip(active === null)} onClick={() => setOnly(null)}>
          Tümü ({sorted.reduce((sum, [, list]) => sum + list.length, 0)})
        </button>
        {sorted.map(([label, list]) => (
          <button key={label} type="button" aria-pressed={active === label} className={chip(active === label)} onClick={() => setOnly(label)}>
            {label} ({list.length})
          </button>
        ))}
      </div>
      {calls === null ? (
        !failed && <p className="py-6 text-center text-sm text-slate-500">Çağrılar yükleniyor…</p>
      ) : visible.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">Bu seçimde çağrı yok.</p>
      ) : (
        <div className="max-h-[28rem] overflow-auto rounded-lg border border-slate-200" tabIndex={0} role="region" aria-label="Çağrı dökümü">
          <table className="w-full min-w-[48rem] text-left text-xs">
            <thead className="sticky top-0 bg-slate-50 text-slate-600">
              <tr>
                {["Müşteri / Tekne", "Tarih", "Talep", "Aciliyet", "Duygu", "Satış", "Marina", ""].map((h) => (
                  <th key={h} className="px-3 py-2 font-semibold">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map(([label, list]) => (
                <Fragment key={label}>
                  <tr className="bg-slate-100">
                    <th colSpan={8} scope="rowgroup" className="px-3 py-1.5 text-brand-800">
                      {label} — {list.length} çağrı
                    </th>
                  </tr>
                  {list.map((call) => (
                    <tr key={call.id} className="border-t border-slate-100">
                      <td className="px-3 py-2">
                        <span className="font-semibold text-brand-800">{call.customer_name ?? "İsimsiz Arayan"}</span>
                        <span className="text-slate-500"> · {call.boat_name || "Tekne belirtilmedi"}</span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">{dateTime.format(new Date(call.started_at))}</td>
                      <td className="px-3 py-2">{call.request_category ? labelOf(REQUEST_CATEGORY_LABELS, call.request_category) : EMPTY_LABEL}</td>
                      <td className="px-3 py-2">{call.urgency ? labelOf(URGENCY_LABELS, call.urgency) : EMPTY_LABEL}</td>
                      <td className="whitespace-nowrap px-3 py-2">
                        <SentimentBadge sentiment={call.sentiment ?? null} complaint={call.complaint ?? null} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">
                        {call.sales_outcome ? (
                          <Badge tone={call.sales_outcome === "satisa_donustu" ? "success" : call.sales_outcome === "kaybedildi" ? "danger" : "warning"}>
                            {SALES_LABELS[call.sales_outcome]}
                          </Badge>
                        ) : EMPTY_LABEL}
                      </td>
                      <td className="px-3 py-2">{call.marina ?? EMPTY_LABEL}</td>
                      <td className="px-3 py-2 text-right">
                        <Link href={`/admin/calls/${call.id}`} className="font-semibold text-brand-600 underline">
                          Detay
                        </Link>
                      </td>
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
