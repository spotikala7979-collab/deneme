# Railway VWAP Futures Bot

Binance USDⓈ-M Futures üzerindeki USDT perpetual altcoinleri takip eder. Türkiye saatiyle her gün 03:00'te günlük VWAP periyodunu sıfırlar. Bir coin VWAP üstünde kesintisiz 60 dakika kalırsa panelde alarm üretir ve panel açıkken ses çalar.

## Özellikler

- Binance Futures public market data kullanır; API key gerekmez.
- Aktif `USDT` + `PERPETUAL` + `TRADING` sembolleri otomatik çeker.
- Varsayılan olarak `BTCUSDT` hariçtir; ETH ve diğer altcoinler dahildir.
- VWAP reseti: `Europe/Istanbul` saat diliminde 03:00.
- Alarm mantığı:
  - VWAP üstüne çıkınca sayaç başlar.
  - 60 dakika kesintisiz üstte kalırsa alarm üretir.
  - VWAP altına inerse sayaç ve alarm durumu sıfırlanır.
  - Tekrar üstüne çıkarsa yeniden 60 dakika sayar ve tekrar alarm verir.
- Panelde aktif VWAP üstü coinler, en yüksek VWAP farkları ve alarm geçmişi görünür.
- SQLite ile alarm geçmişi tutar.
- Railway için hazır `railway.json`, `Procfile` ve `run.py` içerir.

## Railway kurulum

1. Bu klasörü GitHub reposuna yükle.
2. Railway → New Project → Deploy from GitHub repo.
3. Deploy bitince service → Settings → Networking → Generate Domain.
4. Panel adresine Mac tarayıcısından gir.
5. Panelde ses için ilk girişte **Sesi Aktif Et** butonuna bas.

## Önemli: alarm geçmişi kalıcı olsun

SQLite dosyası varsayılan olarak `data/alerts.sqlite3` içine yazılır. Railway üzerinde geçmişin deploy/restart sonrası kaybolmaması için Volume ekleyip mount path olarak şunu kullan:

```txt
/app/data
```

Railway volume bağladığında app dosyayı otomatik olarak volume içindeki `data` klasöründe kullanır. İstersen ayrıca `DB_PATH` değişkeniyle farklı yol verebilirsin.

## Railway ortam değişkenleri

Zorunlu değişken yoktur. İsteğe bağlılar:

```txt
PANEL_USER=admin
PANEL_PASSWORD=buraya_güçlü_şifre_yaz
EXCLUDE_SYMBOLS=BTCUSDT
ALERT_AFTER_MINUTES=60
VWAP_RESET_HOUR=3
VWAP_RESET_MINUTE=0
TIMEZONE=Europe/Istanbul
STREAM_CHUNK_SIZE=180
BOOTSTRAP_CONCURRENCY=8
```

### BTC dahil olsun mu?

Varsayılan:

```txt
EXCLUDE_SYMBOLS=BTCUSDT
```

BTC de takip edilsin istersen Railway Variables içinde şunu yap:

```txt
EXCLUDE_SYMBOLS=
```

### Sadece belli coinleri takip etmek

Tüm coinler yerine sadece seçili liste istersen:

```txt
INCLUDE_SYMBOLS=SOLUSDT,INJUSDT,AVAXUSDT,ETHUSDT
```

## Lokal çalıştırma

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

Panel:

```txt
http://localhost:8000
```

## Notlar

- Bu bot trade açmaz/kapatmaz; sadece izleme ve alarm sistemidir.
- Panel kapalıyken tarayıcı sesi duyulmaz, ama alarm oluşursa veritabanına yazılır.
- Binance bağlantısı koparsa bot otomatik yeniden bağlanmayı dener.
