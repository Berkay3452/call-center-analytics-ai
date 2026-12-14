# Sistemi yerelde çalıştırma rehberi

Bu rehber, projeyi sıfırdan bilgisayarında ayağa kaldırmak isteyen herkes (Berkay, Ahmet, Melih) içindir. Sonunda şunlar çalışır durumda olur: PostgreSQL, Redis, backend API, analiz işçisi (Celery) ve frontend.

> Durum: **14 Ekim 2026'da temiz bir klonda (`git clone`, boş veritabanı, `.env.example`'dan) baştan sona doğrulandı.** Bir adım çalışmazsa "Sık hatalar" bölümüne bak, orada yoksa #58'e yorum yaz.

## 1. Gerekenler

| Araç | Sürüm | Neden |
|---|---|---|
| Docker Desktop | güncel (WSL2 destekli) | PostgreSQL (pgvector) ve Redis |
| [uv](https://docs.astral.sh/uv/) | güncel | Python 3.12 ve backend bağımlılıkları (sistem Python'u gerekmez) |
| Node.js | 20+ | Frontend |
| Git | herhangi | Repo |

## 2. Hızlı başlangıç (2 terminal)

Tüm komutlar Windows PowerShell için yazıldı.

**İlk kurulum (bir kez):**

```
cd backend
uv sync --extra ai --extra stt
Copy-Item .env.example .env
cd ../frontend
npm install
Copy-Item .env.example .env.local
```

`backend/.env` içinde bölüm 3'teki zorunlu değerleri doldur (özellikle `SERVICE_API_KEY` ve `LLM_API_KEY`); `frontend/.env.local` içindeki `SERVICE_KEY`, backend'deki `SERVICE_API_KEY` ile aynı olmalı.

**Terminal 1: backend** (`backend/` klasöründe)

```
uv run python -m scripts.dev
```

Bu komut sırayla, zaten hazır olanı atlayarak şunları yapar: Docker Desktop kapalıysa açar; PostgreSQL ve Redis'i başlatır (embedding yalnızca `--rag` ile); migration'ı çalıştırır; seed ses dosyalarını üretir (Piper, ilk seferde ~90 sn ve ~60 MB model); veritabanı boşsa seed'ler; arama indeksini doldurur; Celery işçisini arka planda açar (günlük: `backend/storage/logs/celery.log`) ve en sonda API'yi açar. Ctrl+C API'yi ve Celery'yi birlikte kapatır. İlk çalıştırma birkaç dakika sürebilir (embedding modeli ~2,3 GB iner); sonraki açılışlar birkaç saniyedir.

Embedding servisi (Miço AI araması) varsayılan olarak açılmaz. Seçenekler: `--rag` (embedding servisini aç ve bekle), `--no-rag` (arama indeksini atla), `--no-audio` (seed seslerini üretme), `--no-celery`, `--skip-docker` (altyapı zaten hazır), `--reset-db` (veritabanını sıfırdan seed'le).

**Terminal 2: frontend** (`frontend/` klasöründe)

```
npm run dev
```

Frontend `http://localhost:3000` adresinde açılır. Gerçek backend'e bağlı çalışması için `.env.local` içinde `NEXT_PUBLIC_USE_MOCKS=false` olmalı (varsayılan).

> Başlatıcı yalnızca geliştirme içindir; üretimde API Docker, migration veya seed ile ilgilenmez.

### Docker ile tek komutla tüm sistemi çalıştırma (Demo & Sunum #120)

Makinede Node.js veya Python kurulu olmadan, tek bir komutla tüm yığını (PostgreSQL, Redis, Init/Migration, FastAPI Backend, Celery İşçisi ve Next.js Frontend) konteynerler üzerinde ayağa kaldırmak için:

```bash
# Repo kök dizininde:
docker compose -f infra/docker-compose.yml --profile app up -d
```

*(İsteğe bağlı: Miço AI RAG embedding servisini de dahil etmek için `--profile app --profile rag` bayrakları birlikte verilebilir.)*

Bu komut sırasıyla:
1. PostgreSQL (pgvector) ve Redis altyapısını başlatır ve sağlık kontrollerini (`healthy`) bekler.
2. `init` servisini çalıştırarak Alembic migration'larını uygular (`alembic upgrade head`) ve veritabanı boşsa 100 çağrılık sentetik seed verisini yükler.
3. FastAPI Backend API (`:8000`) ve Celery Worker'ı ayağa kaldırır; API'nin `/health/ready` uç noktasından sağlıklı olduğunu doğrular.
4. Next.js Frontend (`:3000`) konteynerini başlatır.

**İmaj Boyutları ve Başlangıç Süresi (Ölçümler):**
- **Backend İmajı (`call-center-backend`):** ~627 MB (Python 3.12, multi-stage, `uv.lock`, faster-whisper, ffmpeg, kök olmayan `appuser`).
- **Frontend İmajı (`call-center-frontend`):** ~65 MB (Next.js 16 standalone çıktı, Node.js 20 Alpine, kök olmayan `nextjs`).
- **İlk Açılış Süresi:** Sıfır veritabanında migration + seed dahil toplam ~20-25 saniyede tüm servisler `healthy` duruma gelir.

Açılış tamamlandığında:
- Web Arayüzü: `http://localhost:3000` (gerçek seed verileriyle `/admin/analytics` ve `/admin/calls`)
- API Sağlık Kontrolü: `http://localhost:8000/health/ready`
- Swagger API Belgeleri: `http://localhost:8000/docs`

Durdurmak için:
```bash
docker compose -f infra/docker-compose.yml --profile app down        # durdurur, veriler kalır
docker compose -f infra/docker-compose.yml --profile app down -v     # veritabanı ve birimleri sıfırlar
```

### Elle (adım adım) başlatma

Başlatıcıyı kullanmak istemezsen aynı adımlar elle de yapılabilir (repo kökünde ve `backend/` içinde):

```
docker compose -f infra/docker-compose.yml --profile rag up -d
uv run alembic upgrade head
uv run python -m scripts.seed
uv run python -m scripts.rag_index
uv run uvicorn app.main:app --reload
uv run celery -A app.workers.celery_app worker -Q default,stt,analysis,index --pool=solo -l info
uv run celery -A app.workers.celery_app beat -l info
```

**Not:** `scripts.seed` RAG parçalarını yazar ama gömme vektörlerini yüklemez; seed (özellikle `--reset`) sonrasında `scripts.rag_index` çalıştırılmalıdır, aksi halde Miço AI geçmiş sorularında kaynak bulamaz (146 parça gömülür).

(Son üç komut ayrı terminallerde çalışır. `beat` zamanlayıcısı dakikada bir takılı kalan çağrıları tarayıp kurtarır [#107]; işçi de açılışında bir kez tarar. Windows'ta `worker -B` çalışmaz, bu yüzden `beat` ayrı süreçtir.)

### Giriş hesapları ve kaydol

Paneller oturum ister. Sentetik müşteri ve yönetici hesaplarını üret (Docker/Postgres açık, migration uygulanmış olmalı):

```powershell
cd backend
uv run python -m scripts.seed_accounts
```

Giriş e-posta ile yapılır: yöneticiler `yonetici1@micousta.test` ve `yonetici2@micousta.test`, tekne sahipleri müşterinin e-postası. Rastgele parolalar yalnızca git dışı `backend/.local/seed_credentials.csv` dosyasında durur. `frontend/.env.local` içinde en az 32 karakterlik `SESSION_SECRET` tanımlı olmalıdır (yoksa giriş çalışmaz). Yeni müşteri `http://localhost:3000/register` sayfasından kaydolur (parola en az 12 karakter, büyük/küçük harf ve özel sembol) ve `Teknelerim` sayfasından kendi teknesini ekler; bu kayıtlar `customers`, `owner_accounts` ve `boats` tablolarına yazılır.

## 3. Ortam değişkenleri (backend/.env)

`.env.example` dosyasındaki varsayılanlar yerel Docker ile uyumludur. Değiştirmen gerekenler:

| Değişken | Ne yapmalı |
|---|---|
| `SERVICE_API_KEY` | Herhangi bir değer yaz (ör. `yerel-gelistirme-anahtari`). Frontend'deki `SERVICE_KEY` ile birebir aynı olmalı |
| `AUTH_DEV_BYPASS` | İsteğe bağlı: `true` yaparsan servis anahtarı olmadan `/api/v1` uçlarını deneyebilirsin (yalnızca `APP_ENV=local`) |
| `LLM_API_KEY` | Yalnızca **yeni çağrı analizi** (Celery) ve Miço AI için gerekir. Seed verisini görmek için gerekmez. Anahtarı Berkay'dan değil, kendi hesabından al; `.env` asla commit edilmez |
| `DATABASE_URL`, `REDIS_URL` | Docker compose ile geliyor, değiştirme |
| `STT_PROVIDER` | Ses yüklemeyi denemeyeceksen dokunma. Hızlı deneme için `stub`; ayrıntı `backend/README.md` |
| `LLM_TIMEOUT_S`, `LLM_AGENT_TIMEOUT_S`, `LLM_FALLBACK_MODEL` | Dokunmana gerek yok (30 sn istek, 90 sn ajan bütçesi). Model geçici hatada (zaman aşımı, 429, 5xx) bir kez yedek modelle denenir; `LLM_FALLBACK_MODEL` boşsa öteki katmanın modeli yedek olur |
| `EMBEDDING_PROVIDER` | Miço AI aramasını denemeyeceksen `hash` yaz (model indirmeden). Gerçek arama için bölüm 5 |
| `RERANKER_PROVIDER` | Arama sonuçlarını yeniden sıralayan servis. Varsayılan `none` (kapalı): servis ~3-5 GB bellek tutar, sorgu başına ~2,4 sn ekler ve belleği dar makinede Docker'ı çökertebilir. Açmak için `tei` yaz ve `--profile rerank` ile başlat (bölüm 5). Açıkken servis kapalıysa arama hatasız, yeniden sıralamasız çalışır |
| `STUCK_CALL_TIMEOUT_MIN` | Takılı kalan çağrı zaman aşımı (dakika, varsayılan 10). Beklemede veya işlemdeki çağrılar bu süreyi aşınca otomatik kurtarılır (#107) |

## 4. Çalıştığını kontrol et

| Kontrol | Beklenen |
|---|---|
| `http://localhost:8000/health` | `{"status":"ok"...}` |
| `http://localhost:8000/health/ready` | Veritabanı ve Redis `ok`; değilse 503 |
| `http://localhost:8000/docs` | Swagger arayüzü; `Authorize` ile `X-Service-Key` gir |
| `GET /api/v1/me` (başlık: `X-Service-Key`) | 200 |
| `GET /api/v1/calls?page_size=5` | 5 çağrı, `total` 100 |
| `GET /api/v1/analytics/summary?date_from=2026-10-01&date_to=2026-10-31` | `total_calls` 100 |
| `http://localhost:3000` | `/admin/analytics` sayfasına yönlenir |

Komut satırından deneme örneği:

```
curl -H "X-Service-Key: <SERVICE_API_KEY>" "http://localhost:8000/api/v1/calls?page_size=5"
```

## 5. İsteğe bağlı parçalar

- **Miço AI araması (bge-m3 embedding):** `docker compose -f infra/docker-compose.yml --profile rag up -d` (ilk açılışta ~2,3 GB model iner), sonra `backend/` içinde `uv run python -m scripts.rag_index`. Ayrıntı: `backend/README.md`. İsteğe bağlı **reranker** (doğruluğu artırır, bellek ister; varsayılan kapalı): `.env`'de `RERANKER_PROVIDER=tei`, sonra `--profile rag --profile rerank` ile başlat.
- **Ses → yazı (STT):** `uv sync --extra ai --extra stt`; ilk kullanımda model (`large-v3-turbo`, ~1,6 GB) iner; bellek kısıtlıysa `.env`'de `WHISPER_MODEL=small` (~500 MB). Model varsayılan olarak `C:\Users\<sen>\.cache\huggingface` altına iner; C: diskin doluysa `.env` içinde `WHISPER_DOWNLOAD_ROOT=D:/models/whisper` yaz (klasörü önceden aç). Denemek için bir ses dosyası `POST /api/v1/calls/audio` ile yüklenir (`file` + `started_at` form alanları); durum `yaziya_cevriliyor` → `isleniyor` → `tamam` ilerler. Mono kayıtta konuşmacılar ayrılamaz (tek parça çıkar). Ayrıntı: `backend/README.md`.
- **Seed çağrıları için ses (çağrı detayında dinlemek için):** seed çağrılarının ses dosyası yoktur. Türkçe, çevrimdışı Piper ile üretilir (50 çağrı ~2,5 dk, ~150 MB, model ~60 MB ilk seferde iner): `uv run --with piper-tts python -m scripts.generate_audio`, ardından `uv run python -m scripts.seed` sesleri bağlar (seed çıktısında `calls_with_audio: 50`). Sesler `AUDIO_STORAGE_DIR/seed/` altına yazılır (git'e girmez); çağrının süresi ve segment zamanları sesin gerçek değerleri olur. Sesler varsayılan olarak **stereo** üretilir (temsilci sol, müşteri sağ kanal; müşteri sesinin perdesi yükseltilir) ve STT konuşmacıları kanaldan ayırır (`STT_CHANNEL_LAYOUT=stereo_rep_left`). Eski mono seslerin üzerine yazmak için `--force` ekle; tek kanal için `--mono`. Telefon hattı benzeri bozulmuş ses: `uv run python -m scripts.telephone_audio --src <klasör> --dst <klasör>`. Ölçümler ve karar: `docs/stt_karari.md`.
- **Miço AI sohbeti (gerçek veriyle):** `.env`'de `LLM_API_KEY` dolu olmalı ve arama için `EMBEDDING_PROVIDER=hash` (hızlı) ya da bge-m3 (ilk madde). Seed sahibi `606bd734-644f-5c21-af2f-dc734c4ecd67` (Ahmet Yılmaz, tekne Poyraz) ile: `curl -N -X POST -H "X-Service-Key: <anahtar>" -H "X-User-Id: 606bd734-644f-5c21-af2f-dc734c4ecd67" -H "Content-Type: application/json" -d '{"question":"Kaç bakım hakkım kaldı?"}' http://localhost:8000/api/v1/chat/messages/stream` (SSE: `status` → `delta` → `done`).
- **Testler:** `uv run pytest` (hızlı, DB gerekmez). Gerçek veritabanı testleri: Docker ayaktayken `$env:RUN_DB_TESTS="1"; uv run pytest`.
  * **Dikkat:** `tests/test_seed_integration.py` veritabanındaki tüm tabloları TRUNCATE eder; bu yüzden yalnızca CI'da (`CI=true`) ya da `ALLOW_DB_RESET=1` ile ve **tek kullanımlık bir veritabanında** çalışır. Ortak geliştirme veritabanına karşı koşmayın.
- **Konteynerde uçtan uca duman testi (#157):** `docker compose --profile app` yığınında seed sesleri ilk açılışta Piper ile otomatik üretilir (`init` servisi, `SEED_AUDIO=generate`; 50 çağrı birkaç dakika sürer, sesler `audio-storage` volume'unda kalır; hiç üretmemek için `SEED_AUDIO=skip`). Yığını sahibin geliştirme ortamından (15432/6379/8000) ayrı, sahte LLM ile denemek için:
    ```powershell
    # backend/ klasöründe, ayrı terminalde: sahte OpenAI-uyumlu LLM
    uv run python -m scripts.fake_llm --port 9101
    # repo kökünde: ayrı proje adı ve portlarla yığın
    $env:POSTGRES_PORT="25432"; $env:REDIS_PORT="26379"; $env:API_PORT="18000"
    docker compose -p smoke -f infra/docker-compose.yml -f infra/docker-compose.smoke.yml --profile app up -d --build postgres redis init api worker
    # backend/ klasöründe: seed sesi (Range), metin yükleme → analiz, ses yükleme → STT → analiz
    uv run python -m scripts.duman_testi --base-url http://localhost:18000 --key duman-test-anahtari
    docker compose -p smoke -f infra/docker-compose.yml -f infra/docker-compose.smoke.yml --profile app down -v
    ```
    Küçük (`tiny`) Whisper modeli ve hash embedding kullanılır; ilk koşuda model konteynere iner. CI'daki `smoke` işi aynı betikle (`--no-seed --skip-audio-upload`) yükleme → analiz adımını sahte LLM ile her PR'da dener.
- **E2E Duman Testleri (Playwright - #116):** `frontend/` dizininde `npm run e2e` komutuyla 7 kritik uçtan uca akış (Analitik KPI'ları, Çağrı listesi/filtreleme/sayfalama, Çağrı detayı & ses çalar, CRM onay/ret akışı, Miço AI asistanı ve Açık/Koyu tema geçişi) Chromium üzerinde otomatik koşturulur.
  * **İlk kurulum (bir kez):** `npx playwright install chromium` (tarayıcı ~150 MB iner).
  * **Senaryo 7** (Miço AI'a gerçek soru, kaynak kartlı cevap) yalnızca `NEXT_PUBLIC_USE_MOCKS=false` ile koşar; mock modunda atlanır. Gerçek koşu için önce seed ve sesler hazır olmalı (`generate_audio`, `seed`); çağrı detayı testi ses kaydı olan çağrı ister.
  * **Mock verilerle bağımsız koşu (backend veya Docker gerekmez):**
    ```powershell
    cd frontend
    npm run e2e
    ```
    (Varsayılan olarak `NEXT_PUBLIC_USE_MOCKS=true` ile Playwright dev sunucusunu otomatik ayağa kaldırıp duman testlerini tamamlar.)
  * **Canlı backend ile koşu:** Backend ve frontend (`npm run dev`) çalışırken:
    ```powershell
    cd frontend
    $env:BASE_URL="http://localhost:3000"
    $env:NEXT_PUBLIC_USE_MOCKS="false"
    npm run e2e
    ```
  * **Arayüzlü (UI Modu) test veya rapor:**
    ```powershell
    npx playwright test --ui
    npx playwright show-report
    ```

## 6. Durdurma ve sıfırlama

```
docker compose -f infra/docker-compose.yml down        # durdur, veri kalır
docker compose -f infra/docker-compose.yml down -v     # durdur ve veritabanını sil (sıfırdan başlamak için)
```

`down -v` sonrası bölüm 2'deki `alembic upgrade head` ve `seed` komutlarını tekrar çalıştır.

> Dikkat: `down -v`, bge-m3 model önbelleğini (`hf-cache`, ~2,3 GB) de siler. Yalnızca veritabanını sıfırlamak için: `docker compose -f infra/docker-compose.yml down` ve ardından `docker volume rm call-center-dev_pgdata`. Veritabanı doluyken aynı sonucu `uv run python -m scripts.seed --reset` verir.

## 7. Sık hatalar

| Belirti | Neden / çözüm |
|---|---|
| `docker compose` bulunamıyor / "daemon is not running" | Docker Desktop açık değil. Aç, "Engine running" olana kadar bekle |
| `connection refused` 15432 | Postgres henüz hazır değil veya compose çalışmıyor: `docker compose -f infra/docker-compose.yml ps` |
| `/health/ready` "degraded" (redis: error), yükleme yavaş | Windows'ta `localhost` önce IPv6'ya (::1) gider, Docker yalnızca 127.0.0.1'i yayınlar; her Redis bağlantısı ~2 sn bekler ve hazır olma kontrolü (2 sn) zaman aşımına düşer. `backend/.env` içinde `REDIS_URL=redis://127.0.0.1:6379/0` yazın ve backend'i yeniden başlatın |
| Port 15432 veya 6379 dolu | Başka bir Postgres/Redis çalışıyor. Onu durdur veya compose'daki portu ve `.env`'deki adresi birlikte değiştir |
| Docker: `ports are not available ... 6379 ... forbidden by its access permissions` (Windows) | Windows 6379'u sistem için ayırmış (`netsh interface ipv4 show excludedportrange protocol=tcp`). `backend/.env` içinde `REDIS_URL=redis://localhost:6400/0` yaz; `scripts.dev` Redis'i o portta açar. Elle başlatırken `REDIS_PORT=6400 docker compose ...` |
| API 401 `unauthorized` | `X-Service-Key` yok ya da `.env`'deki `SERVICE_API_KEY` ile aynı değil. Frontend için `SERVICE_KEY` da aynı olmalı |
| `alembic` "relation already exists" | Eski veritabanı kalmış: bölüm 6'daki `down -v` ile sıfırla |
| `/health/ready` 503 | Postgres veya Redis ayakta değil; yanıtın içinde hangisi olduğu yazar |
| Analiz günlüğünde `agent.fallback` / `kind=timeout` | Birincil LLM yavaş ya da kota doldu; yedek modele geçildi ya da ajan süre bütçesini aştı. Sürekliyse `LLM_FAST_MODEL`'i değiştir |
| Yeni çağrı "isleniyor"da takılı | Celery işçisi çalışmıyor (sekme 3) veya `LLM_API_KEY` boş / hatalı |
| Frontend hâlâ sahte veri gösteriyor | `.env.local` içinde `NEXT_PUBLIC_USE_MOCKS=false` yapıp `npm run dev`'i yeniden başlat |
| Frontend gerçek backend'e bağlıyken konsolda "uncached data during prerendering" hatası, `npm run build` kırılıyor | Bilinen sorun (Next 16 Suspense kuralı, çağrı sayfaları); `npm run dev` ile sayfalar çalışır. Düzeltme planlanıyor |
| `bge-m3` konteyneri hemen kapanıyor (çıkış kodu 137) | Bellek yetersizliği; `infra/docker-compose.yml`'deki `--max-batch-tokens 2048` ayarı bunu önler. Güncel `main`'i çektiğinden emin ol |
| STT modeli C: diskini dolduruyor | `.env` içinde `WHISPER_DOWNLOAD_ROOT` ayarla (bölüm 5) |
| Windows'ta Celery hata veriyor | `--pool=solo` bayrağını kullandığından emin ol |
