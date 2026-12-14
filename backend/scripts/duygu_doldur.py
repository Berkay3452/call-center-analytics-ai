"""Duygu analizi eksik çağrıları Duygu Agent'ıyla doldurur ve sentetik etiketle ölçer.

Her çağrının en son analiz sürümünde `sentiment` boşsa yalnızca Duygu Agent'ı çalıştırılır
(diğer agent'lara dokunulmaz, çağrı yeniden analiz edilmez) ve sonuç o satıra yazılır.
Kullanım (backend/ klasöründe, .env'de LLM ayarları dolu olmalı):

    uv run python -m scripts.duygu_doldur --limit 2     # önce 2 çağrıyla dene
    uv run python -m scripts.duygu_doldur               # eksik tümü
    uv run python -m scripts.duygu_doldur --kuru        # yazmadan yalnız ölç

Sentetik çağrının metni `data/synthetic` altındaki bir çağrıyla eşleşirse `duygu_etiketleri.json`
etiketiyle doğruluk da raporlanır. Yalnız sentetik ve maskeli metin kullanılır.
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select, update

from app.agents.base import AnalysisContext, Segment
from app.agents.names import SENTIMENT_ANALYZER
from app.agents.orchestrator import Orchestrator
from app.agents.sentiment_analyzer import SentimentAnalyzerAgent
from app.core.config import get_settings
from app.db.models.ai import AnalysisResult, Transcript, TranscriptSegment
from app.db.session import create_engine, create_session_factory
from scripts.duygu_olcum import load_labels

DATA = Path(__file__).parents[2] / "data" / "synthetic"


def _norm(text: str) -> str:
    return " ".join(text.lower().split())[:120]


def synthetic_index() -> dict[str, str]:
    """İlk cümle → sentetik çağrı kimliği (etiket eşleştirmesi için)."""
    out: dict[str, str] = {}
    for folder in ("calls", "duygu_ek"):
        for path in sorted((DATA / folder).glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            if doc.get("turns"):
                out[_norm(doc["turns"][0]["text"])] = path.stem
    return out


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--kuru", action="store_true", help="veritabanına yazma")
    args = ap.parse_args()

    settings = get_settings()
    engine = create_engine(settings, null_pool=True)
    factory = create_session_factory(engine)
    labels, index = load_labels(), synthetic_index()
    orchestrator = Orchestrator(
        [[SentimentAnalyzerAgent(settings=settings)]], agent_timeout_s=settings.llm_agent_timeout_s
    )
    sem = asyncio.Semaphore(max(1, settings.llm_max_concurrency))

    async with factory() as session:
        latest = (
            select(AnalysisResult.call_id, AnalysisResult.id, AnalysisResult.version)
            .distinct(AnalysisResult.call_id)
            .order_by(AnalysisResult.call_id, AnalysisResult.version.desc())
            .subquery()
        )
        rows = (
            await session.execute(
                select(AnalysisResult.id, AnalysisResult.call_id)
                .join(latest, latest.c.id == AnalysisResult.id)
                .where(AnalysisResult.sentiment.is_(None))
            )
        ).all()
        todo: list[tuple[UUID, UUID, AnalysisContext]] = []
        for analysis_id, call_id in rows:
            segs = (
                (
                    await session.execute(
                        select(TranscriptSegment)
                        .join(Transcript, Transcript.id == TranscriptSegment.transcript_id)
                        .where(Transcript.call_id == call_id)
                        .order_by(TranscriptSegment.segment_index)
                    )
                )
                .scalars()
                .all()
            )
            if not segs:
                continue
            ctx = AnalysisContext(
                call_id=call_id,
                segments=[
                    Segment(
                        idx=s.segment_index,
                        speaker=s.speaker,
                        start_ms=s.start_ms or 0,
                        end_ms=s.end_ms or s.start_ms or 0,
                        text_masked=s.masked_text or s.text,
                    )
                    for s in segs
                ],
            )
            todo.append((analysis_id, call_id, ctx))
    if args.limit:
        todo = todo[: args.limit]
    print(f"Duygusu eksik çağrı: {len(rows)} · işlenecek: {len(todo)}", file=sys.stderr)

    async def one(item: tuple[UUID, UUID, AnalysisContext]) -> dict[str, Any]:
        analysis_id, call_id, ctx = item
        async with sem:
            outcome = await orchestrator.run(ctx)
        run, pred = outcome.runs[0], outcome.outputs.get(SENTIMENT_ANALYZER)
        if pred is not None and not args.kuru:
            async with factory() as s, s.begin():
                await s.execute(
                    update(AnalysisResult)
                    .where(AnalysisResult.id == analysis_id)
                    .values(
                        sentiment=pred["sentiment"],
                        sentiment_complaint=pred["complaint"],
                        sentiment_reason=pred["reason"],
                        sentiment_evidence=pred.get("evidence"),
                        sentiment_confidence=pred.get("confidence"),
                    )
                )
        first = _norm(ctx.segments[0].text_masked)
        truth = labels.get(index.get(first, ""), {}).get("sentiment")
        print(f"  {call_id}: {run.status} -> {pred['sentiment'] if pred else '-'}", file=sys.stderr)
        return {
            "status": run.status,
            "pred": pred["sentiment"] if pred else None,
            "complaint": bool(pred and pred["complaint"]),
            "truth": truth,
        }

    results = await asyncio.gather(*(one(i) for i in todo))
    await engine.dispose()

    done = [r for r in results if r["pred"]]
    print(f"\nBaşarılı: {len(done)}/{len(results)} · yazıldı: {not args.kuru}")
    print("Dağılım:", dict(Counter(r["pred"] for r in done)))
    print("Şikâyetli:", sum(r["complaint"] for r in done))
    known = [r for r in done if r["truth"]]
    if known:
        ok = sum(r["pred"] == r["truth"] for r in known)
        print(f"Etiketli eşleşen: {len(known)} · doğruluk: %{round(100 * ok / len(known))} ({ok})")
    return 0 if len(done) == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
