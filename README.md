# quant-gold — ប្រព័ន្ធ AI Trading Scalping មាស (Capital.com)

> ⚠️ **Demo-first ដាច់ខាត។ គ្មានការធានាចំណេញ។** Capital.com ផ្ទាល់បញ្ជាក់ថា **79.75% នៃគណនី CFD លក់រាយខាតលុយ**។ SL ដាក់ឆ្ងាយផុតបណ្តុំ liquidity កាត់បន្ថយឱកាសត្រូវ stop-hunt ប៉ុន្តែ **កន្ទុយ (wick) នៅតែអាចលូកដល់បាន** ជាពិសេសពេលព័ត៌មានធំ/gap — ដូច្នេះ size ត្រូវតូចតាមចម្ងាយ SL ជានិច្ច។

## ស្ថាបត្យកម្ម

```
Local E:\Gold-Quant (Windows)          GitHub                    VPS Google 1GB RAM/30GB + Swap 4GB
 DEV / PAPER / MONITOR  ──git push──▶ hemsoknitha-sketch/quant-gold ──git pull──▶ EXECUTOR តែមួយគត់
 (មិនបញ្ជាទិញលក់)                                                    systemd MemoryMax=400M, 24/5
        ▲                                                                    │
        └── report DB copy (read-only)                    Capital.com API (demo→live) + Telegram BOT
```

- **Executor តែមួយគត់គឺ VPS** (`EXECUTOR_ROLE=executor`)។ Local ជា monitor/paper។ បើទាំងពីរបញ្ជា នឹង duplicate positions និងខាតទ្វេ។
- **Local & VPS ដូចគ្នា 100% លើ CODE + CONFIG** តាម Git SHA + `python verify_version.py` (code_hash/config_hash ត្រូវគ្នា)។ ទិន្នន័យ state (DB) ជារបស់ executor; Local ទាញ copy read-only សម្រាប់ report — បើ sync DB ពីរទិស ទាំងពីរនឹងវាយគ្នា មិនសុវត្ថិភាព។
- **Pending in RAM**: trigger armed ក្នុង memory (លឿនបំផុត ពិនិត្យគ្រប់ tick) + save ចូល SQLite។ បើ process ស្លាប់ RAM pending បាត់ ប៉ុន្តែ **SL/TP នៅលើ server Capital ជានិច្ច** ដូច្នេះ position មានការពារទោះ VPS ស្លាប់។ systemd restart + reconcile ពិនិត្យ positions/orders មុន re-arm, idempotency key ការពារ duplicate។
- **AI ស្រាលសម្រាប់ 1GB**: គ្មាន LLM/ML ធ្ងន់។ Feature scoring (logistic) + online learning ទម្ងន់ពីលទ្ធផល trade បិទហើយ (SQLite)។ គោលដៅ RAM < 250MB (វាស់បាន ~20MB ក្នុង paper)។ Swap 4GB គ្រាន់តែការពារ OOM មិនធ្វើឱ្យលឿនទេ។

## យុទ្ធសាស្ត្រ ICT/SMC តាម Timeframe

| TF | តួនាទី |
|---|---|
| D1/H4/H1 | ទិសដៅ HTF: EMA20/50 + structure (HH/HL vs LH/LL) ត្រូវយល់ស្រប ≥2 និងគ្មានទិសផ្ទុយ |
| M15 | ផ្លូវ (path): មិនប្រឆាំង HTF; រង់ចាំ pullback មក POI/FVG |
| M5 | ច្រកចូល Scalping ច្បាស់: Liquidity Sweep / BOS / CHoCH + តម្លៃនៅ FVG/Order Block (POI) + Displacement; **មិនដេញតាម displacement ដោយគ្មាន retrace** |

- **SL**: ផុតបណ្តុំ equal highs/lows (liquidity cluster) ដែលជិតបំផុត + buffer 0.35×ATR។
- **TP/Trailing**: TP ដំបូង 2R; Partial TP1 នៅ 1R (បើ broker មិនអនុញ្ញាត partial close ប្រើ breakeven lock + trailing ជំនួស); ATR/Chandelier trailing; profit-lock នៅ ≥2R; time-stop 90 នាទីសម្រាប់ scalp ដែលមិនដើរ។
- **Pyramid (ជាន់ position)**: តែបើ position មុនចំណេញ **> $2 និង ≥ 0.5R និង SL ឡើង breakeven+ ហើយ** (risk-free) + setup M5 ថ្មីឯករាជ្យតាម HTF + មិនលើស total risk cap។ $2 តែមួយមិនគ្រប់ទេ។
- **Filters**: spread cap, session London/NY (UTC 07–11, 12–21), market-open check, news/fundamental blackout, ATR regime, cooldown ក្រោយខាត 3 ដងជាប់, daily loss kill-switch។

## គណិតវិទ្យា Risk (សំខាន់បំផុត)

```
size = risk_amount / SL_distance        risk_amount = equity × risk%
ឧទាហរណ៍ equity $10,000, risk 0.5% = $50
  SL ឆ្ងាយ 5$  → size 10.0   (ខាតអតិបរមា $50)
  SL ឆ្ងាយ 20$ → size 2.5    (ខាតអតិបរមា $50 ដដែល)
បើ min size របស់ broker ធ្វើឱ្យ risk លើស cap → រំលង trade នោះ មិនបង្ខំចូល
```
Default (user rule 2026-12-25): size floor 0.5 oz/position, cap 1.0 oz/position (growth via pyramid adds), risk/trade 1.0%, daily loss kill-switch 2%, total open risk cap 2.0%, max 5 positions។ បើ SL ធំជាង risk_amount/0.5 (equity $795 → SL > $15.90) Bot រំលង trade មិនបង្ខំចូលលើស risk។

## មេរៀនពី Daily Market Report 26 Oct 2026 (Capital.com, GOLD ទំព័រ 16)

> 🔴 **Levels ខាងក្រោមផុតកំណត់ហើយ (ចាស់ ~60 ថ្ងៃ)** — 26 Oct 2026 តម្លៃ ~3995; 24 Dec 2026 មាស ~$3,634 ទាបជាង Weekly S2 SL 3672.19 ទៅទៀត។ ប្រើជា **case study** ប៉ុណ្ណោះ Bot បដិសេធ report ចាស់ជាង 24 ម៉ោងដោយស្វ័យប្រវត្តិ (`report_levels.py`)។

Daily Overview: **Bear Average**; Weekly: **Cautious Consolidation**; Starting Point 3995.27
MA-Short/Long Bearish, DMI Negative, ADX Trending, RSI Neutral, Bollinger **Lower Extreme**
Sentiment: Client **83% long** / Institutional 86% long — crowded long ចូលក្នុង daily trend ធ្លាក់ (តម្លៃធ្លាក់ពី ~4600 មក ~3995 ខណៈ client នៅ long 70–84% រហូត)

| Daily | Level | SL របស់ Report | | Weekly | Level | SL |
|---|---|---|---|---|---|---|
| R1 | 4039.83 | 4062.11 | | R1 | 4124.50 | 4189.12 |
| R2 | 4084.39 | 4106.67 | | R2 | 4253.74 | 4318.35 |
| S1 | 3950.71 | 3928.43 | | S1 | 3866.04 | 3801.42 |
| S2 | 3906.15 | 3883.87 | | S2 | 3736.80 | 3672.19 |

មេរៀន → ច្បាប់ Bot:
1. **SL របស់ Report ជារូបមន្ត** (~22.28 = ពាក់កណ្តាលចន្លោះ level 44.56) មិនមែន ICT structure ទេ → Bot មិនចម្លង offset ថេរ; ប្រើ structure invalidation + ATR buffer + liquidity cluster + size តាម risk។
2. **Crowded long + Bear HTF** = stop របស់អ្នកទិញក្រោម support គឺ liquidity target → sentiment ≥75% long **block long ធម្មតា** ទាល់តែមាន significant reversal (sweep + displacement + M5 BOS/CHoCH + FVG/POI retest)។ ទិញ support ដោយគ្មាន reversal នឹងត្រូវរត់កិនម្តងហើយម្តងទៀត ដូច Aug–Oct 2026។
3. **Conformist/Contrarian** (ភាសា Report): Sell resistance / Buy support តែ **ក្រោយ significant reversal**; breakout ចូលតែពេល **close ផុត level + retest hold** មិនដេញ wick-break។
4. **Bollinger Lower Extreme / oversold តែមួយ មិនមែនជាសញ្ញាទិញ** ក្នុង Bear HTF ទេ។
5. **ថ្ងៃ fundamental/ធនាគារកណ្តាលធំ** technical overview មិនសូវពាក់ព័ន្ធ (Guide ទំព័រ 30) → `fundamental_blackout_dates` + `news_blackout_utc` ក្នុង config; Daily levels សម្រាប់ intraday, Weekly សម្រាប់ interday។
6. Report ជាព័ត៌មានប៉ុណ្ណោះ មិនមែនដំបូន្មានវិនិយោគ; **79.75% នៃគណនី CFD លក់រាយខាតលុយ**។
7. Fresh report levels (បើបញ្ចូលដៃក្នុង `report_levels.json` រាល់ថ្ងៃ) ប្រើជា **POI confluence scoring ប៉ុណ្ណោះ** មិនដែលជា entry តែឯង។ Client sentiment ទាញពី `GET /clientsentiment/GOLD` បើមាន; institutional/CoT យឺតមួយសប្តាហ៍ មិនមែន intraday trigger ទេ។

## ដំឡើង Local → GitHub → VPS

**Local (E:\Gold-Quant):** unzip `quant-gold.zip` ទៅ `E:\Gold-Quant` → ដំឡើង Python 3.11+ + Git → `setup_local.bat` → `run_local.bat` (paper)។
```bat
cd /d E:\Gold-Quant
git init && git add . && git commit -m "quant-gold v1"
git branch -M main
git remote add origin https://github.com/hemsoknitha-sketch/quant-gold.git
git push -u origin main
```
**VPS:** `git clone https://github.com/hemsoknitha-sketch/quant-gold.git && cd quant-gold && bash deploy/setup_vps.sh` (បង្កើត swap 4GB, venv, systemd, logrotate) → កែ `.env` → `sudo systemctl start quant-gold`។
**Update:** Local push → VPS `EXPECTED_SHA=<sha> ./deploy/update.sh` (pull + verify SHA + tests + restart + healthcheck)។

## Capital API Key + Telegram BOT

1. Capital.com: បើក **2FA** → Settings → **API integrations** → Generate key (កំណត់ API password ដាច់ដោយឡែក)។ ចាប់ផ្តើមដោយ **Demo account**។ ដាក់ key/identifier/API password ក្នុង `.env` **លើ VPS តែប៉ុណ្ណោះ** — មិនផ្ញើតាម chat, មិន commit ចូល Git ដាច់ខាត។
2. Telegram: chat ជាមួយ **@BotFather** → `/newbot` → ទទួល token → ដាក់ក្នុង `.env` + `TELEGRAM_ALLOWED_CHAT_ID` (id របស់អ្នក)។ ពាក្យបញ្ជា: `/status /positions /report /pause /resume /closeall CONFIRM /mode` — មានតែ chat id ដែលអនុញ្ញាតប៉ុណ្ណោះបញ្ជាបាន។

## Checklist Demo → Live (កុំរំលង)

1. ✅ `python -m unittest discover -s tests -v` បៃតងទាំងអស់
2. ✅ Backtest CSV មាសពិត (M5) ជាមួយ spread+slippage+swap, walk-forward — មើល expectancy/max DD មិនមែនតែ winrate
3. ✅ Demo forward យ៉ាងតិច **4 សប្តាហ៍ / 50 trades**: expectancy វិជ្ជមានក្រោយ costs, max DD ក្នុង cap, គ្មាន duplicate/order error
4. ✅ ពិនិត្យ spread ពិតរបស់ GOLD លើ Capital (កែ `max_spread`), min deal size, swap rate
5. Live ទាល់តែ: `CAPITAL_ENV=live` + `LIVE_CONFIRM=I_UNDERSTAND_REAL_MONEY_RISK` + risk caps ត្រឹមត្រូវ + ចាប់ផ្តើម risk តូចបំផុត។ បើខ្វះមួយ Bot **បដិសេធមិនដំណើរការ**។

## ពាក្យបញ្ជា

```bash
python -m quant_gold.main --mode paper      # គ្មាន credential ក៏រត់បាន (synthetic)
python -m quant_gold.main --mode backtest [--csv m5.csv]
python -m quant_gold.main --mode check      # ពិនិត្យ config/gates/RAM
python -m quant_gold.main --mode report --days 7
python -m quant_gold.main --mode demo       # VPS executor ប៉ុណ្ណោះ
```

## ដែនកំណត់ដោយស្មោះត្រង់

- Spread/slippage/swap/news gap **មិនអាច "ឈ្នះល្បិច" បានទេ** — គ្រាន់តែ filter/manage។ ពេលព័ត៌មានធំ spread រីក, fill អាចលោតផុត SL (gap) ហើយខាតលើស risk ដែលគ្រោង។
- RAM pending លឿន ប៉ុន្តែស្លាប់ជាមួយ process; ការពារពិតប្រាកដគឺ server-side SL/TP។
- Backtest synthetic ក្នុង repo នេះគ្រាន់តែ smoke test កម្មវិធី មិនមែនភស្តុតាងចំណេញ។ ត្រូវ backtest ទិន្នន័យពិត + demo forward មុន live។
- API rate limit ~10 req/s; Bot pace + backoff ហើយ **ឈប់** ពេល 429 (មិនគេចវេស)។

## Troubleshooting

| បញ្ហា | ដំណោះស្រាយ |
|---|---|
| `REFUSED: EXECUTOR_ROLE...` | Local ត្រូវ `monitor`; VPS តែមួយ `executor` |
| `Missing CAPITAL_...` | បំពេញ `.env` លើ VPS (demo key) |
| Session 401 | Bot login ឡើងវិញស្វ័យប្រវត្តិ; ping រៀងរាល់ 4 នាទី (session ផុត ~10 នាទីគ្មានសកម្មភាព) |
| GOLD not tradeable | ក្រៅម៉ោងទីផ្សារ (~24/5, បិទចុងសប្តាហ៍) — Bot រង់ចាំ |
| STALE report warning | `report_levels.json` ចាស់ជាង 24h — បញ្ចូល levels ថ្មី ឬលុបចោល |
