# GOLD តែមួយគត់ — Daily Market Report 26-10-2026 (Capital.com, ទំព័រ 16)

> ឯកសារ `DailyMarketReport_26-10-2026.pdf` ដែលផ្ញើបន្ថែម គឺដូចគ្នា 100% នឹង
> `DailyMarketReport.pdf` មុន (SHA-256 ដូចគ្នា)។ Level ទាំងអស់ផុតកំណត់ហើយ
> (ពិនិត្យថ្ងៃ 25-12-2026, មាស ~$3,634 នៅ 24-12) — ប្រើជា Case Study ប៉ុណ្ណោះ
> ហាមដាក់ចូល Bot សម្រាប់ Trade។ Bot មាន Staleness Guard 24 ម៉ោងបដិសេធស្វ័យប្រវត្តិ។

## 1. ស្ថានភាព GOLD នៅថ្ងៃ Report

| ផ្នែក | Daily | Weekly |
|---|---|---|
| Technical Overview | Bear Average | Cautious Consolidation |
| 2nd Resistance (SL) | 4084.39 (4106.67) | 4253.74 (4318.35) |
| 1st Resistance (SL) | 4039.83 (4062.11) | 4124.50 (4189.12) |
| Relative Starting Point | 3995.27 | 3995.27 |
| 1st Support (SL) | 3950.71 (3928.43) | 3866.04 (3801.42) |
| 2nd Support (SL) | 3906.15 (3883.87) | 3736.80 (3672.19) |

- Indicators: MA-Short Bearish, MA-Long Bearish, DMI Negative, ADX Trending,
  RSI Neutral, Bollinger Lower Extreme។
- Sentiment: Client 83% Long / 17% Short (ថ្ងៃមុន 84/16, សមាមាត្រ 4.9:1),
  Institutional 86% Long / 14% Short (សប្តាហ៍មុន 87/13, សមាមាត្រ 6.1:1)។
- អត្ថន័យរួម: Daily trend ចុះមានកម្លាំង (ADX Trending + DMI Negative + MA ទាំងពីរ
  Bearish), RSI មិនទាន់ Oversold ទោះ Bollinger នៅ Lower Extreme — គ្មានសញ្ញា
  បាតនៅឡើយ, ហើយអ្នកទិញកកកុញខ្លាំងទាំង Retail ទាំង Institutional។
  Weekly នៅ Cautious Consolidation មិនទាន់ Bear ពេញលេញ ដូច្នេះ Short ជា
  Intraday/Swing ខ្លី មិនមែន Short ងងឹតងងុលនៅគ្រប់ Support ទេ។

## 2. គណិតវិទ្យា Level (រូបមន្ត មិនមែន ICT)

- Daily គម្លាត Level = $44.56, SL ឆ្ងាយពី Level = $22.28 (ពាក់កណ្តាលគម្លាត)។
- Weekly គម្លាត Level = $129.23, SL ឆ្ងាយ = $64.62 (ពាក់កណ្តាលគម្លាត)។
- ដូច្នេះ RR តាមក្រដាសស្អាតណាស់: ចូលនៅ R1/S1, TP នៅ Starting Point = 2R,
  TP នៅ Level ឆ្លងខាង = 4R (Daily Sell 4039.83 SL 4062.11 → 3995.27 = 2R,
  → 3950.71 = 4R)។
- ប៉ុន្តែ RR ពិតទាបជាងនេះ: Entry បន្ទាប់ពី Significant Reversal តែងតែយឺតជាង
  Level, បូក Spread/Slippage។ Bot ត្រូវគណនា RR ពី Entry ពិត ហើយបដិសេធ
  បើ < 1.5R ទោះ Level មើលទៅស្អាតក៏ដោយ។
- SL $22.28 (Daily) ធំជាង Scalping SL ធម្មតាច្រើន — បើ Risk 0.5% នៃ $10,000
  = $50, Size = 50/22.28 ≈ 2.24 units ប៉ុណ្ណោះ។ SL ឆ្ងាយត្រូវ Size តូចជានិច្ច។

## 3. កល្បិចដែលកើតឡើងពិត (26-10 → 24-12-2026)

1. Crowded Long 83–86% + Daily Bear = SL របស់អ្នកទិញនៅក្រោម 3950.71 / 3928.43 /
   3906.15 / 3866.04 / 3801.42 / 3736.80 / 3672.19 គឺជា Liquidity បន្តបន្ទាប់។
   តម្លៃធ្លាក់ទម្លុះគ្រប់ Level ទាំងនោះដល់ ~$3,634 (-9.0% ពី 3995.27)។
2. អ្នក Buy Support នីមួយៗដោយគ្មាន Significant Reversal ត្រូវបោស SL គ្រប់ជាន់។
   Bollinger Lower Extreme មិនមែនជាសញ្ញាទិញ — ក្នុង Trend ខ្លាំង វាគ្រាន់តែ
   បញ្ជាក់ថាតម្លៃកំពុងជិះ Band ចុះ។
3. Sentiment ថយ Long តែ 1% (84→83, 87→86) — មិនទាន់មាន Capitulation/
   Washout ទេ ដូច្នេះគ្មានហេតុផលរំពឹងបាតនៅថ្ងៃនោះទេ។

## 4. Bot នឹងធ្វើអ្វីនៅថ្ងៃនោះ (តាមច្បាប់ quant-gold)

- HTF Bias: Daily Bear + Weekly Cautious → Bias Sell តែ Intraday, ទំហំ Risk ធម្មតា
  មិន Pyramid ខ្លាំងនៅជិត Weekly Support។
- Sell បានតែ: (ក) តម្លៃឡើងទៅ POI/R1 4039.83–4062.11 បោស Buy-side Liquidity
  រួច M15/M5 Displacement + BOS/CHoCH ចុះ + FVG Retest, ឬ (ខ) បិទទម្លុះ S1
  3950.71 ហើយ Retest ទប់មិនជាប់ (Breakout + Retest Hold)។ ហាម Sell ដេញ
  តាម Wick ទម្លុះតែមួយ។
- Buy ហាមដាច់ខាតនៅ Support ធម្មតា ព្រោះ Crowded Long ≥75% + HTF Bear។
  Buy បានតែ Significant Reversal ពេញលេញ: Sweep ក្រោម Support + Displacement
  ឡើង + M5 BOS ឡើង + FVG/POI Retest ហើយ RR ពិត ≥1.5R។
- Trailing TP: TP1 នៅ 2R (Starting Point សម្រាប់ Daily Sell), រើ SL ទៅ
  Breakeven+, ATR Trailing បន្តទៅ S1/S2។ Pyramid តែពេល Position មុនចំណេញ
  >$2 និង ≥0.5R និង SL Breakeven+ រួច។
- ថ្ងៃព័ត៌មានធំ (CPI/NFP/FOMC): Blackout មិនបើកថ្មី តាម Guide ទំព័រ 30 ដែលថា
  Technical Overview មិនសូវមានន័យនៅថ្ងៃ Fundamental។

## 5. មេរៀនចាក់សោក្នុង Bot

1. Report Level = POI Confluence ប៉ុណ្ណោះ មិនមែន Entry Signal; ផុត 24 ម៉ោង = បដិសេធ។
2. Sentiment ≥75% ខាងណា ហាម Trade តាមខាងនោះដោយគ្មាន Sweep+Reversal+BOS។
3. SL របស់ Report ជារូបមន្ត — Bot ប្រើ Structure Invalidation + Liquidity
   Cluster + ATR Buffer ហើយ Size = Risk / SL Distance ជានិច្ច។
4. RSI Neutral + Lower Extreme + ADX Trending = Trend នៅបន្ត មិនមែនបាត។
5. 79.75% Retail CFD ខាតលុយ (ទំព័រ 32) — Demo-first, Daily Loss Kill-Switch,
   និង Report វាយតម្លៃមុន Live ជាច្បាប់មិនអាចរំលង។
