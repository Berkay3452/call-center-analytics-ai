"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getKpiSummary } from "@/lib/api/client";
import { isApiError } from "@/lib/api/errors";
import type { KpiSummary } from "@/lib/api/types";
import {
  Button,
  buttonClasses,
  Card,
  CardHeader,
  PageHeader,
  Select,
  StatCard,
} from "@/components/ui";
import { DistributionDonut, type DistributionRow } from "@/components/ui/DistributionDonut";
import { AnalyticsDashboardSkeleton } from "@/components/skeletons";
import {
  EMPTY_LABEL,
  labelOf,
  LOSS_REASON_LABELS,
  LossReason,
  MARINA_OPTIONS,
  REQUEST_CATEGORY_LABELS,
  RequestCategory,
  SENTIMENT_LABELS,
  URGENCY_LABELS,
  type Sentiment,
  type Urgency,
} from "@/lib/types";
import { DATE_RANGE_OPTIONS, dateRangeFor } from "@/lib/date-range";
import { CallBreakdown } from "./CallBreakdown";

const REFRESH_MS = 15_000;

/** Uzun dönemlerde günlük sütunlar okunmaz olur: haftalık ya da aylık topla. */
function bucketCalls(daily: { day: string; count: number }[]) {
  const unit = daily.length > 90 ? "ay" : daily.length > 45 ? "hafta" : "gün";
  if (unit === "gün") return { unit, buckets: daily.map((d) => ({ ...d, label: formatDayLabel(d.day) })) };
  const buckets: { day: string; count: number; label: string }[] = [];
  daily.forEach((d, i) => {
    const startsNew = unit === "hafta" ? i % 7 === 0 : i === 0 || d.day.slice(0, 7) !== daily[i - 1].day.slice(0, 7);
    if (startsNew) {
      const label =
        unit === "hafta"
          ? formatDayLabel(d.day)
          : new Date(d.day).toLocaleDateString("tr-TR", { month: "short", year: "2-digit" });
      buckets.push({ day: d.day, count: 0, label });
    }
    buckets[buckets.length - 1].count += d.count;
  });
  return { unit, buckets };
}

/** Tarih dizesini Türkçe gün ve ay formatına dönüştürür (örn: "06 Eki"). */
function formatDayLabel(dateStr: string): string {
  const d = new Date(dateStr);
  if (isNaN(d.getTime())) return dateStr;
  return d.toLocaleDateString("tr-TR", { day: "2-digit", month: "short" });
}

export default function AnalyticsDashboard() {
  const [data, setData] = useState<KpiSummary | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<{ message: string; code?: string; requestId?: string | null } | null>(null);
  const [dateRange, setDateRange] = useState<string>("180");
  const [selectedMarina, setSelectedMarina] = useState<string>("all");
  const [reloadKey, setReloadKey] = useState<number>(0);

  const handleRefresh = () => {
    setIsLoading(true);
    setError(null);
    setReloadKey((k) => k + 1);
  };

  const handleDateRangeChange = (newRange: string) => {
    setIsLoading(true);
    setError(null);
    setDateRange(newRange);
  };

  const handleMarinaChange = (newMarina: string) => {
    setIsLoading(true);
    setError(null);
    setSelectedMarina(newMarina);
  };

  // Yeni analiz edilen çağrılar sayfayı yenilemeden görünsün (yükleniyor iskeleti gösterilmez).
  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") setReloadKey((k) => k + 1);
    }, REFRESH_MS);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    let ignore = false;
    const filter = {
      ...dateRangeFor(dateRange),
      ...(selectedMarina !== "all" ? { marina: selectedMarina } : {}),
    };

    getKpiSummary(filter)
      .then((res) => {
        if (!ignore) {
          setData(res);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!ignore) {
          if (isApiError(err)) {
            setError({
              message: err.message,
              code: err.code,
              requestId: err.requestId,
            });
          } else if (err instanceof Error) {
            setError({ message: err.message, code: "CLIENT_ERROR" });
          } else {
            setError({
              message: "Analitik verileri yüklenirken beklenmeyen bir hata oluştu.",
              code: "UNKNOWN",
            });
          }
        }
      })
      .finally(() => {
        if (!ignore) {
          setIsLoading(false);
        }
      });

    return () => {
      ignore = true;
    };
  }, [dateRange, selectedMarina, reloadKey]);

  const period = dateRangeFor(dateRange);
  const { unit: bucketUnit, buckets: dailyCalls } = bucketCalls(data?.daily_calls ?? []);
  const maxDailyCount = Math.max(...dailyCalls.map((d) => d.count), 1);

  const categoryRows: DistributionRow[] = (
    Object.entries(data?.by_category ?? {}) as [RequestCategory, number][]
  )
    .map(([key, count]) => ({ key, label: labelOf(REQUEST_CATEGORY_LABELS, key), count }))
    .sort((a, b) => b.count - a.count);

  const marinaRows: DistributionRow[] = (data?.busiest_marinas ?? []).map((m) => ({
    key: m.name,
    label: m.name || EMPTY_LABEL,
    count: m.count,
  }));

  const lossRows: DistributionRow[] = (
    Object.entries(data?.lost_by_reason ?? {}) as [LossReason, number][]
  )
    .filter(([, count]) => count > 0)
    .map(([key, count]) => ({ key, label: labelOf(LOSS_REASON_LABELS, key), count }))
    .sort((a, b) => b.count - a.count);
  const urgencyRows: DistributionRow[] = Object.entries(data?.by_urgency ?? {})
    .map(([key, count]) => ({ key, label: labelOf(URGENCY_LABELS, key as Urgency), count }));
  const sentimentRows: DistributionRow[] = (Object.keys(SENTIMENT_LABELS) as Sentiment[])
    .map((key) => ({ key, label: SENTIMENT_LABELS[key], count: data?.by_sentiment?.[key] ?? 0 }))
    .filter((row) => row.count > 0);
  const sentimentTotal = sentimentRows.reduce((acc, r) => acc + r.count, 0);
  const totalLost = lossRows.reduce((acc, r) => acc + r.count, 0);

  const fmt = (n: number) => n.toLocaleString("tr-TR");

  return (
    <div>
      <PageHeader
        title="Çağrı Analitiği"
        description="Sesli görüşme analizlerinden çıkan operasyonel göstergeler"
        actions={
          <>
            <label htmlFor="analytics-marina-select" className="sr-only">
              Marina filtresi
            </label>
            <Select
              id="analytics-marina-select"
              value={selectedMarina}
              onChange={(e) => handleMarinaChange(e.target.value)}
              disabled={isLoading}
              aria-label="Marina filtresi"
              className="w-auto"
            >
              <option value="all">Tüm marinalar</option>
              {MARINA_OPTIONS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </Select>
            <label htmlFor="analytics-date-range-select" className="sr-only">
              Tarih aralığı
            </label>
            <Select
              id="analytics-date-range-select"
              value={dateRange}
              onChange={(e) => handleDateRangeChange(e.target.value)}
              disabled={isLoading}
              aria-label="Tarih aralığı"
              className="w-auto"
            >
              {DATE_RANGE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </Select>
            <Button
              variant="secondary"
              onClick={handleRefresh}
              disabled={isLoading}
              aria-label="Verileri yenile"
            >
              Yenile
            </Button>
          </>
        }
      />

      {isLoading && <AnalyticsDashboardSkeleton />}

      {error && !isLoading && (
        <Card className="border-red-200 bg-red-50" role="alert">
          <h2 className="text-base font-semibold text-red-900">Veriler alınırken bir hata oluştu</h2>
          <p className="mt-1 text-sm text-red-700">{error.message}</p>
          {(error.code || error.requestId) && (
            <p className="mt-2 text-xs text-red-700">
              {error.code && (
                <>
                  Hata kodu: <code className="font-mono">{error.code}</code>
                </>
              )}
              {error.requestId && (
                <>
                  {" "}
                  · İstek ID: <code className="font-mono">{error.requestId}</code>
                </>
              )}
            </p>
          )}
          <Button variant="danger" className="mt-4" onClick={handleRefresh}>
            Yeniden dene
          </Button>
        </Card>
      )}

      {!isLoading && !error && data && data.total_calls === 0 && (
        <Card className="p-12 text-center">
          <h2 className="text-base font-semibold text-brand-800">Henüz çağrı verisi bulunmuyor</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-slate-500">
            Seçili tarih aralığında ({data.period_start} — {data.period_end}) kayıtlı veya analizi
            tamamlanmış çağrı yok.
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <Button variant="secondary" onClick={() => handleDateRangeChange("365")}>
              Son 1 yılı göster
            </Button>
            <Link href="/admin/calls/upload" className={buttonClasses("primary")}>
              Yeni çağrı yükle
            </Link>
          </div>
        </Card>
      )}

      {!isLoading && !error && data && data.total_calls > 0 && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatCard
              label="Gelen Çağrı"
              value={fmt(data.total_calls)}
              unit="adet"
              hint={`${data.analyzed_calls} analiz edildi`}
            />
            <StatCard
              label="Yeni Müşteri"
              value={fmt(data.new_customers)}
              unit="tekne"
              hint="İlk kez arayanlar"
              tone="brand"
            />
            <StatCard
              label="Servis Talebi"
              value={fmt(data.service_requests)}
              unit="adet"
              hint="Bakım ve onarım"
              tone="brand"
            />
            <StatCard
              label="Teklif Talebi"
              value={fmt(data.quote_requests)}
              unit="adet"
              hint="Fiyat ve proje"
              tone="brand"
            />
            <StatCard
              label="Acil Servis"
              value={fmt(data.urgent_requests)}
              unit="adet"
              hint="Acil müdahale"
              tone="danger"
            />
            <StatCard
              label="Satışa Dönüşen"
              value={
                data.conversion_rate != null
                  ? `%${Math.round(data.conversion_rate * 100)}`
                  : EMPTY_LABEL
              }
              hint={`${data.converted_sales} başarılı satış`}
              tone="success"
            />
            <StatCard
              label="Kaybedilen Satış"
              value={fmt(totalLost)}
              unit="adet"
              hint="Nedenleri aşağıda"
              tone="accent"
            />
            <StatCard
              label="Şikâyetli Çağrı"
              value={fmt(data.complaint_calls ?? 0)}
              unit="adet"
              hint={
                sentimentTotal > 0
                  ? `${fmt(sentimentTotal)} duygu analizli çağrı içinde`
                  : "Duygu analizi yok"
              }
              tone="danger"
            />
            <StatCard
              label="Ort. Yanıt Süresi"
              value={
                data.avg_answer_delay_s != null ? `${Math.round(data.avg_answer_delay_s)}` : EMPTY_LABEL
              }
              unit={data.avg_answer_delay_s != null ? "sn" : undefined}
              hint="Santral bekleme"
            />
          </div>

          <div data-testid="analytics-charts" className="grid grid-cols-1 items-start gap-4 md:grid-cols-2 xl:grid-cols-3">
            <DistributionDonut title="Talep Kategorisi" rows={categoryRows} emptyText="Kategori verisi bulunmuyor" />
            <DistributionDonut title="Aciliyet Dağılımı" rows={urgencyRows} emptyText="Aciliyet verisi bulunmuyor" />
            <DistributionDonut title="Müşteri Duygusu" rows={sentimentRows} emptyText="Duygu analizi yapılmış çağrı yok (analiz edilmedi)" />
            <DistributionDonut title="En Yoğun Marinalar" rows={marinaRows} emptyText="Marina verisi bulunmuyor" />
            <DistributionDonut title="Satış Kaçırma Sebepleri" rows={lossRows} emptyText="Kayıp satış kaydı bulunmuyor" />
            <Card className="min-w-0 self-stretch">
              <CardHeader
                title={`Çağrı Sayısı Trendi (${bucketUnit === "gün" ? "günlük" : bucketUnit === "hafta" ? "haftalık" : "aylık"})`}
                description={`Dönem: ${data.period_start} — ${data.period_end}`}
              />
              {dailyCalls.length === 0 ? (
                <p className="py-10 text-center text-sm text-slate-500">
                  Bu tarih aralığında günlük çağrı verisi bulunamadı.
                </p>
              ) : (
                <div
                  role="region"
                  aria-label="Günlük çağrı sayısı grafiği (yatay kaydırılabilir)"
                  tabIndex={0}
                  className="flex h-44 items-end gap-2 overflow-x-auto border-b border-slate-100 pb-2 pt-4"
                >
                  {dailyCalls.map((day) => {
                    const heightPct =
                      day.count === 0
                        ? 3
                        : Math.max(Math.round((day.count / maxDailyCount) * 100), 8);
                    return (
                      <div
                        key={day.day}
                        className="flex h-full min-w-[2.5rem] flex-1 flex-col items-center justify-end gap-1"
                      >
                        <span className="text-xs font-semibold text-brand-800">{day.count}</span>
                        <div className="flex w-full flex-1 items-end">
                          <div
                            style={{ height: `${heightPct}%` }}
                            className={`w-full rounded-t ${day.count === 0 ? "bg-slate-200" : "bg-brand-600"}`}
                            title={`${day.day}: ${day.count} çağrı`}
                          />
                        </div>
                        <span className="max-w-full truncate text-[11px] text-slate-500">
                          {day.label}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>
          </div>
          <CallBreakdown
            dateFrom={period.date_from}
            dateTo={period.date_to}
            marina={selectedMarina !== "all" ? selectedMarina : undefined}
            refreshKey={reloadKey}
          />
        </div>
      )}
    </div>
  );
}
