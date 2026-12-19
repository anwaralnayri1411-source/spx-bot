#!/bin/bash
# مشغّل مهام البوت على الخادم (بديل GitHub Actions). كل مهمة تطابق سير العمل الذي يحمل اسمها في .github/workflows:
# نفس الشرط ونفس الأوامر ونفس المتغيرات ونفس الملفات المحفوظة. الاستدعاء: run_job.sh <job>  (يشغّله spxbot@<job>.service)
#
# الوضع من SPXBOT_MODE في /etc/spxbot/runner.env:
#   shadow (الافتراضي): نسخة منفصلة تبدأ من آخر حالة في GitHub، بلا مفاتيح تيليجرام، ولا رفع (الدفع محجوب بثلاث طرق).
#                       ما كان سيُرسل يُطبع في /var/log/spxbot/<job>.log للمقارنة مع GitHub.
#   live: إرسال حقيقي وحفظ السجلات في المستودع (git push بمفتاح النشر).
# كل الجسم داخل main حتى يقرأ bash الملف كاملاً قبل التنفيذ (git pull قد يغيّره أثناء تشغيل مهمة طويلة).
set -uo pipefail

main() {
  local job="${1:?job name}"
  local mode="${SPXBOT_MODE:-shadow}"
  local base=/opt/spxbot py=/opt/spxbot/venv/bin/python
  local logdir=/var/log/spxbot
  mkdir -p "$logdir"

  # ---- تعريف المهام (من ملفات سير العمل) ----
  local group="" files="" msg="" envs="" long=0 gate="" extra_env="" keepgoing=0
  local -a cmds=() after=()
  case "$job" in
    bot)
      group=spx-bot; envs="TG ALPACA LQ TASTY"; extra_env="FORCE=0 LIVE_BARS_SPX=1"   # القرار من الشموع اللحظية (31/10/2026)؛ بقية المهام تبقى shadow (best_shadow يحتاجها)
      cmds=("$py options_bot.py")
      files="zero_dte_log.csv messages_options_bot.jsonl bot_state.json spx_positions.json spx_track.csv live_quotes_log.csv signals_extra_log.csv levels_log.csv mgt_compare_log.csv news_shadow_log.csv edge7_shadow_state.json edge7_shadow_log.csv data_gaps_spx_log.csv blocked_inbox_spx.csv live_bars_log.csv spy_rule_compare_log.csv"
      msg="update bot state" ;;
    spx_monitor)
      group=spx-bot; envs="TG ALPACA LQ TASTY"; gate=gate_open_positions
      cmds=("$py spx_monitor.py")
      files="spx_positions.json spx_track.csv spx_thesis_log.csv messages_options_bot.jsonl live_quotes_log.csv"
      msg="update spx monitor" ;;
    stocks)
      group=stocks-bot; envs="TG ALPACA LQS TASTY ANTHROPIC"; extra_env="FORCE=0 BOT_MODE=scan"   # ANTHROPIC: وكيل الشركات H-STOCKAGENT
      cmds=("$py stocks_bot.py")
      files="stocks_log.csv stocks_track.csv messages_stocks_bot.jsonl stocks_state.json stocks_positions.json stocks_shadow_log.csv stocks_flow_log.csv live_quotes_stocks_log.csv stocks_sector_live_log.csv data_gaps_stocks_log.csv blocked_inbox_stocks.csv pro_inbox_stocks.csv stocks_rule_compare_log.csv stocks_live_px_log.csv stocks_news_compare_log.csv"
      msg="update stocks state" ;;
    commands)
      group=commands-bot; envs="TG ALPACA LQ LQS TASTY ANTHROPIC"; extra_env="LIVE_BARS_SPX=1"   # ANTHROPIC/LQ: مساعد المحادثة؛ فحصه لـSPX بشموع البوت نفسها
      cmds=("$py commands_bot.py --loop")   # يرد خلال ثوانٍ: 14 دقيقة انتظار طويل ثم الحفظ، والمؤقت كل 15 دقيقة
      files="commands_state.json messages_commands_bot.jsonl stocks_mine.json assistant_history.json assistant_usage.csv"
      msg="update commands state" ;;
    preopen)
      group=spx-bot; envs="TG"; extra_env="FORCE=0 RESEND=0"   # مجموعة البوت نفسها: يحفظان levels_log وmgt_compare_log معاً فلا يتعارضان
      cmds=("$py preopen_bot.py")
      files="messages_preopen_bot.jsonl levels_log.csv mgt_compare_log.csv"
      msg="update preopen messages" ;;
    contract_shadow)
      group=contract-shadow; gate="gate_signal_today contract_shadow_state.json"
      cmds=("$py contract_shadow.py" "$py contract_shadow.py --report")
      files="contract_shadow_state.json contract_shadow_track.csv contract_shadow_log.csv research/contract_shadow_results.md"
      msg="contract shadow log" ;;
    live_shadow)
      group=live-shadow; envs="ALPACA"; gate="gate_signal_today live_shadow_state.json"
      cmds=("$py research/live_shadow.py" "$py research/live_shadow.py --report")
      files="live_shadow_state.json live_shadow_track.csv live_shadow_log.csv research/live_shadow_results.md"
      msg="live shadow log" ;;
    feed_compare)
      group=feed-compare; envs="ALPACA"; gate="gate_until 2026-10-23"
      cmds=("$py research/feed_compare.py" "$py research/feed_compare.py --report")
      files="research/feed_compare_obs.csv research/feed_compare_results.md"
      msg="feed compare log" ;;
    gex)
      group=gex
      if [ "$(date -u +%H)" = "13" ]; then cmds=("$py gex_shadow.py --snap"); else cmds=("$py gex_shadow.py --eval"); fi
      files="gex_snapshots.csv gex_outcomes.csv"
      msg="gex shadow log" ;;
    shadow)
      group=shadow; keepgoing=1
      cmds=("$py shadow_levels.py --daily" "$py ladder_shadow.py --daily" "$py shadow_ob_score.py --daily")
      files="shadow_grid_log.csv shadow_grid_placebo_log.csv shadow_ob_log.csv shadow_fvg_log.csv shadow_days.txt ladder_shadow_log.csv ladder_days.txt shadow_ob_score_log.csv shadow_ob_score_days.txt shadow_ob_plan_log.csv"
      msg="shadow levels log" ;;
    weekly)
      group=weekly; envs="TG"
      cmds=("$py weekly.py")
      files="messages_*.jsonl"
      msg="weekly report log" ;;
    news_shadow)
      group=news-shadow
      cmds=("$py research/news_shadow_eval.py")
      files="news_shadow_outcomes.csv research/news_shadow_results.md"
      msg="news shadow results" ;;
    ladder_exit)
      group=ladder-exit
      cmds=("$py research/ladder_exit_shadow.py")
      files="ladder_exit_log.csv research/ladder_exit_results.md"
      msg="ladder exit shadow results" ;;
    stocks_sector)
      group=stocks-sector
      cmds=("$py research/stocks_sector_study.py" "$py research/stocks_open_stop_study.py")
      files="stocks_sector_log.csv research/stocks_sector_results.md research/stocks_open_stop_results.md"
      msg="stocks sector study results" ;;
    spx_cache)
      group=spx-cache
      cmds=("$py research/spx_cache_update.py")
      files="research/spx_5m_cache.csv"
      msg="spx 5m cache update" ;;
    tail_log)
      group=tail-log; envs="ALPACA"
      cmds=("$py research/tail_log.py")
      files="tail_log_days.csv tail_log_events.csv"
      msg="tail log" ;;
    camarilla_shadow)
      group=camarilla-shadow
      cmds=("$py research/camarilla_shadow.py" "$py research/camarilla_shadow.py --report")
      files="camarilla_shadow_log.csv research/camarilla_shadow_results.md"
      msg="camarilla shadow log" ;;
    exit_shadow)
      group=exit-shadow; envs="ALPACA TASTY"; gate="gate_signal_today exit_shadow_state.json"
      cmds=("$py exit_shadow.py" "$py exit_shadow.py --report")
      files="exit_shadow_state.json exit_shadow_log.csv research/exit_shadow_results.md data_gaps_exit_shadow_log.csv"
      msg="exit shadow log" ;;
    blocked_shadow)
      group=blocked-shadow; envs="ALPACA TASTY"
      cmds=("$py blocked_shadow.py" "$py blocked_shadow.py --report")
      files="blocked_shadow_state.json blocked_shadow_log.csv research/blocked_shadow_results.md data_gaps_blocked_shadow_log.csv"
      msg="blocked shadow log" ;;
    structure_shadow)
      # H-BOXSHADOW 8/12/2026: الظل نفسه أُعيد تشغيله بإشارة الصندوق الصغير (ملفات smallbox_*؛ ملفات structure_* القديمة محفوظة كما هي)
      group=structure-shadow; envs="ALPACA TASTY"; extra_env="STRUCT_SIGNAL=smallbox"
      cmds=("$py structure_shadow.py" "$py structure_shadow.py --report")
      files="smallbox_shadow_state.json smallbox_shadow_log.csv research/smallbox_shadow_results.md data_gaps_structure_shadow_log.csv"
      msg="structure shadow log" ;;
    candidates_shadow)
      group=candidates-shadow; envs="ALPACA TASTY"
      cmds=("$py candidates_shadow.py" "$py candidates_shadow.py --report")
      files="candidates_shadow_state.json candidates_shadow_log.csv research/candidates_shadow_results.md data_gaps_candidates_shadow_log.csv"
      msg="candidates shadow log" ;;
    best_shadow)
      group=best-shadow; envs="ALPACA TASTY"; keepgoing=1
      cmds=("$py best_shadow.py" "$py best_shadow.py --report")
      files="best_shadow_state.json best_shadow_log.csv research/best_shadow_results.md"
      msg="best shadow log" ;;
    flow_shadow)
      group=flow-shadow; envs="TASTY ALPACA"
      cmds=("$py flow_shadow.py" "$py flow_shadow.py --report")
      files="flow_shadow_log.csv research/flow_shadow_results.md data_gaps_flow_shadow_log.csv"
      msg="flow shadow log" ;;
    replication)
      group=replication; envs="ALPACA"; keepgoing=1
      cmds=("$py research/bars_history.py" "$py research/replication_study.py" "$py research/fibo_entry_study.py" "$py research/preopen_routine_study.py")   # تنزيل شموع الرموز ثم تكرار الفرضيات
      files="research/replication_study_results.md research/fibo_entry_study_results.md research/preopen_routine_study_results.md"
      msg="replication study refresh" ;;
    news_score)
      group=news-score
      cmds=("$py research/news_score_compare.py")
      files="news_score_compare.csv research/news_score_compare_results.md"
      msg="news score compare" ;;
    stocks_contract_replay)
      group=stocks-contract-replay; envs="ALPACA"
      cmds=("$py research/stocks_contract_replay.py")
      files="research/stocks_contract_replay_results.md research/stocks_contract_replay_trades.csv"
      msg="stocks contract replay" ;;
    pro_rules_shadow)
      group=pro-rules-shadow; envs="ALPACA TASTY"
      cmds=("$py pro_rules_shadow.py" "$py pro_rules_shadow.py --report")
      files="pro_rules_shadow_state.json pro_rules_shadow_log.csv research/pro_rules_shadow_results.md data_gaps_pro_rules_shadow_log.csv"
      msg="pro rules shadow log" ;;
    levels_study)
      group=levels-study; envs="ALPACA"
      cmds=("$py research/spy_history.py" "$py research/levels_study.py")   # تحديث البيانات خارج الشجرة ثم الدراسة
      files="research/levels_study_results.md"
      msg="levels study refresh" ;;
    signals_batch)
      group=signals-batch; keepgoing=1
      cmds=("$py research/intraday_signals_study.py" "$py research/option_buyer_cost.py" "$py research/fomc_study.py" "$py research/vix_shock_study.py" "$py research/stocks_daily_signals.py" "$py research/pead_study.py" "$py research/regime_study.py" "$py research/sweep_fvg_study.py" "$py research/study_registry.py")
      files="research/intraday_signals_study_results.md research/option_buyer_cost_results.md research/fomc_study_results.md research/vix_shock_study_results.md research/stocks_daily_signals_results.md research/pead_study_results.md research/regime_study_results.md research/sweep_fvg_study_results.md research/study_registry_results.md"
      msg="signals batch refresh" ;;
    long_price_calibration)
      group=long-price; envs="ALPACA"
      cmds=("$py research/long_price_calibration.py" "$py research/account_erosion_sim.py" "$py research/strategy_sim.py" "$py research/strategy_walkforward.py" "$py research/premium_sell_study.py")   # المعايرة تغذي المحاكيين بـW/L والكلفة الحقيقية
      keepgoing=1
      files="research/long_price_calibration_results.md research/long_price_calibration_wl.json research/account_erosion_sim_results.md research/strategy_sim_results.md research/strategy_walkforward_results.md research/premium_sell_study_results.md"
      msg="long price calibration" ;;
    strategy_lab)
      group=strategy-lab
      cmds=("$py research/strategy_lab.py")
      files="research/strategy_lab_results.md"
      msg="strategy lab refresh" ;;
    stocks_exit_study)
      group=stocks-exit-study
      cmds=("$py research/stocks_exit_study.py" "$py research/exit_grid_study.py" "$py research/post_close_study.py")
      keepgoing=1
      files="research/stocks_exit_study_results.md research/exit_grid_study_results.md research/post_close_study_results.md"
      msg="stocks exit study refresh" ;;
    real_price_check)
      group=real-price-check; envs="ALPACA"
      cmds=("$py research/real_price_check.py")
      files="research/real_price_check_results.md research/real_price_check_trades.csv"
      msg="real price check refresh" ;;
    shadow_manager)
      group=shadow-manager; envs="TG ALPACA"
      cmds=("$py shadow_manager.py")
      files="shadow_manager_council.csv shadow_manager_direction.csv shadow_manager_state.json research/shadow_manager_results.md"
      msg="shadow manager daily" ;;
    analyst)
      group=analyst; envs="TG ANTHROPIC"   # المحلل الذكي (H-ANALYST): قراءة وتقرير فقط، لـ TELEGRAM_CHAT_ID وحده
      cmds=("$py analyst.py")
      files="analyst_cards.csv analyst_state.json analyst_usage.csv messages_analyst.jsonl research/analyst_journal.md"
      msg="analyst daily" ;;
    news_watch)
      group=news-watch; envs="TG ANTHROPIC TASTY"   # مراقب الأخبار خارج الجلسة (H-NEWSWATCH): تنبيه فقط، لـ TELEGRAM_CHAT_ID وحده
      cmds=("$py news_watch.py")
      files="news_watch_log.csv news_watch_state.json news_watch_nights.csv news_watch_usage.csv messages_news_watch.jsonl"
      msg="news watch" ;;
    level_signals)
      group=level-signals; envs="TG ALPACA LQ TASTY"; extra_env="LIVE_BARS_SPX=1"   # توصيات المستويات التجريبية (H-LEVELSIG): لـ TELEGRAM_CHAT_ID وحده
      cmds=("$py level_signals.py")
      files="level_signals_log.csv level_signals_state.json messages_level_signals.jsonl"
      msg="level signals" ;;
    news_decay)
      group=news-decay; envs="ALPACA"   # منحنى أثر الخبر (H-NEWSDECAY، N2/N3): تحديث شموع 5د ثم الدراسة، أسبوعياً
      cmds=("$py research/bars_history.py --from $(date -u -d '-14 days' +%Y-%m-%d) --only AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,AVGO,AMD,NFLX,PLTR,UBER,MA,V,JPM,BAC,DIS,WMT,INTC,SOFI,F,PFE,SNAP,MU,RIVN,T,BA,XOM,CVX,COIN,MSTR,HOOD,LMT,SPY" "$py research/news_decay_study.py")
      files="research/news_decay_results.md"
      msg="news decay weekly" ;;
    confirm_shadow)
      group=confirm-shadow; envs=""   # تأكيد حركة السوق (H-CONFIRM): قراءة 10:30 نيويورك، تسجيل فقط (ياهو)
      cmds=("$py confirm_shadow.py")
      files="confirm_log.csv"
      msg="confirm shadow" ;;
    confirm_eval)
      group=confirm-shadow; envs=""
      cmds=("$py confirm_shadow.py --eval")
      files="confirm_log.csv research/confirm_results.md"
      msg="confirm eval" ;;
    grid_bot)
      group=crypto-grid; envs="OKX"   # بلا TG: صامت على تيليجرام بطلب المستخدم 6/11 (السجلات باقية). بوت شبكة BTC على OKX للتدريب (حساب تجريبي فقط ما لم يُضبط GRID_LIVE=yes)، لـTELEGRAM_CHAT_ID وحده
      cmds=("$py crypto/grid_bot.py")
      files="crypto/grid_bot_state.json crypto/grid_bot_log.csv crypto/messages_grid_bot.jsonl"
      msg="grid bot" ;;
    grid_eth)
      group=crypto-grid-eth; envs="OKX"; extra_env="GRID_INST=ETH-USDT"   # شبكة ETH للتدريب بدل SOL (6/11؛ مفتاح OKX رفض SOL بخطأ 50123)، إعداداتها GRID_ETH_*، صامتة
      cmds=("$py crypto/grid_bot.py")
      files="crypto/grid_bot_state_ETH.json crypto/grid_bot_log_ETH.csv crypto/messages_grid_bot_ETH.jsonl"
      msg="grid eth" ;;
    crypto_bot)
      group=crypto-bot; envs="OKX"   # بلا TG: صامت على تيليجرام بطلب المستخدم 6/11. بوت BTC على OKX (قاعدة متوسط 50، سبوت): حساب تجريبي افتراضياً، لـTELEGRAM_CHAT_ID وحده
      cmds=("$py crypto/okx_trend_bot.py")
      files="crypto/okx_trend_state.json crypto/okx_trend_log.csv crypto/messages_crypto_bot.jsonl"
      msg="crypto bot" ;;
    earnings_runup)
      group=earnings-runup; envs="TG ALPACA LQS TASTY"   # ما قبل الأرباح (H-PAPER R3): توصيات تجريبية لـ TELEGRAM_CHAT_ID وحده
      cmds=("$py earnings_runup.py")
      files="earnings_runup_log.csv earnings_runup_state.json messages_earnings_runup.jsonl"
      msg="earnings runup" ;;
    screens_night)
      group=screens-night; envs="TG ALPACA LQ TASTY"   # الشاشات الليلية (H-NIGHT): كل 15 دقيقة ليلاً، وبطاقة 09:00، ملفاته خارج git
      cmds=("$py screens.py --night")
      files=""
      msg="screens night" ;;
    screens)
      group=screens; envs="TG ALPACA LQ TASTY"; extra_env="LIVE_BARS_SPX=1"   # سجل دقة الشاشات (H-SCREENS): قياس فقط كل 5 دقائق، ملفاته خارج git
      cmds=("$py screens.py")
      files=""
      msg="screens" ;;
    falcon)
      group=falcon; envs="TG ANTHROPIC ALPACA LQ TASTY"; extra_env="LIVE_BARS_SPX=1"   # الصقر الورقي (H-FALCON): كل دقيقة في الجلسة، تقرير لـTELEGRAM_CHAT_ID وحده، ملفاته خارج git
      cmds=("$py falcon.py")
      files=""
      msg="falcon" ;;
    mgt_lab)
      group=mgt-lab; envs="TG ALPACA LQ TASTY"   # مختبر التطوّر (H-MGTLAB): 12 نسخة ورقية تتطور يومياً، بعد ظل MGT كل دقيقة، لا git، تقرير لـTELEGRAM_CHAT_ID وحده
      cmds=("$py mgt_lab.py" "$py v9_live.py"); keepgoing=1   # H-V9LIVE: توصيات s0 حياً لقناة SPX بعد المختبر
      files=""
      msg="mgt lab" ;;
    stocks_lab)
      group=stocks-lab; envs="TG ALPACA LQ TASTY"   # مختبر تطوّر الشركات (H-STOCKLAB): 12 نسخة ورقية على 6 أسهم كل 5 دقائق، لا git، تقرير لـTELEGRAM_CHAT_ID وحده
      cmds=("$py stocks_lab.py")
      files=""
      msg="stocks lab" ;;
    mgt_shadow)
      group=mgt-shadow; envs="TG ALPACA LQ TASTY ANTHROPIC"   # ظل MGT (H-MGTCLONE، والوكيل H-MGTAGENT): كل دقيقة في الجلستين، البيانات في SPXBOT_DATA/mgt_shadow (لا git)، تقرير الجلسة لـTELEGRAM_CHAT_ID وحده
      cmds=("$py mgt_shadow.py")
      files=""
      msg="mgt shadow" ;;
    ai_trader)
      group=ai-trader; envs="TG ANTHROPIC ALPACA LQ TASTY DESKALPACA"; extra_env="LIVE_BARS_SPX=1"   # المتداول الذكي الورقي (H-AITRADER): لـTELEGRAM_CHAT_ID وحده، لا أوامر حقيقية
      cmds=("$py ai_trader.py" "$py b_mirror.py" "$py platform_export.py" "$py stocks_export.py")   # stocks_export: لقطة «الشركات الآن» (H-STOCKSDESK)؛ b_mirror: مرآة B على Alpaca الورقي (H-BMIRROR)؛ platform_export: لقطة «SPX الآن» لمكتب التداول (H-PLATFORM1)، يخرج دائماً بـ0
      files="ai_trader_state.json ai_trader_log.csv ai_trader_usage.csv research/ai_trader_journal.md messages_ai_trader.jsonl ai_trader_b_state.json ai_trader_b_log.csv ai_trader_b_usage.csv ai_trader_b_memory.json research/ai_trader_b_journal.md ai_trader_b_flow.json ai_trader_b_playbook.json ai_trader_b_backtests.jsonl ai_trader_plans.jsonl ai_trader_b_plans.jsonl ai_trader_b_shadow8.json"
      msg="ai trader" ;;
    b_eyes)
      group=ai-trader; envs="TG ANTHROPIC ALPACA LQ TASTY"; extra_env="LIVE_BARS_SPX=1"   # عيون B (H-BEYES): فحص مجاني كل دقيقة؛ Claude فقط إن تحقق تنبيه رسمه B؛ نفس قفل ai_trader
      cmds=("$py ai_trader.py --b-eyes")
      files="ai_trader_state.json ai_trader_log.csv ai_trader_usage.csv research/ai_trader_journal.md messages_ai_trader.jsonl ai_trader_b_state.json ai_trader_b_log.csv ai_trader_b_usage.csv ai_trader_b_memory.json research/ai_trader_b_journal.md ai_trader_b_flow.json ai_trader_b_playbook.json ai_trader_b_backtests.jsonl ai_trader_plans.jsonl ai_trader_b_plans.jsonl ai_trader_b_shadow8.json"
      msg="b eyes" ;;
    trade_memory)
      group=trade-memory; envs="ALPACA LQ"   # ذاكرة الصفقات الحية لـB (H-TRADEMEM، 3/12/2026): بعد الإغلاق، البيانات في SPXBOT_DATA (لا git)
      cmds=("$py trade_memory.py")
      files=""
      msg="trade memory" ;;
    calendar_watch)
      group=calendar-watch; envs="TG"   # تنبيه «التقويم الصاعد» (H-SYS1FWD، 3/12/2026): 15:40 نيويورك، رسالة عند فتح/غلق النافذة فقط، بلا مال
      cmds=("$py calendar_watch.py")
      files="calendar_watch_log.csv"
      msg="calendar watch" ;;
    rule_c)
      group=rule-c; envs="ALPACA"   # مراقبة القاعدة C (H-NOCHASE للأمام): تسجيل فقط بعد الإغلاق، لا رسائل
      cmds=("$py rule_c_shadow.py" "$py orb_shadow.py" "$py pcs_shadow.py")   # orb_shadow: ظل كسر الافتتاح S2V1 (H-VEHICLE، 1/12/2026)؛ pcs_shadow: ظل سبريد PUT (H-PCSFWD، 3/12/2026)
      files="rule_c_log.csv orb_shadow_log.csv orb_shadow_log.csv.days pcs_shadow_log.csv"
      msg="rule c shadow" ;;
    paper_book)
      group=analyst; envs="TG"   # الدفتر الورقي بالدولار (H-PAPER): أسبوعياً بعد المحلل
      cmds=("$py paper_book.py")
      files="research/paper_book.md paper_book_state.json messages_paper_book.jsonl"
      msg="paper book" ;;
    spx_flow)
      group=spx-flow; envs="TASTY"   # مراقب سيولة SPX اللحظي (H-SPXFLOW): تسجيل فقط؛ الخام spx_flow_raw/ يبقى على الخادم
      cmds=("$py spx_flow_watch.py")
      files="spx_flow_log.csv"
      msg="spx flow snapshot" ;;
    spx_flow_eval)
      group=spx-flow; envs="TASTY"
      cmds=("$py spx_flow_watch.py --eval")
      files="spx_flow_log.csv research/spx_flow_results.md"
      msg="spx flow eval" ;;
    analyst_weekly)
      group=analyst; envs="TG ANTHROPIC"
      cmds=("$py analyst.py --weekly")
      files="analyst_cards.csv analyst_state.json analyst_usage.csv messages_analyst.jsonl research/analyst_journal.md research/analyst_results.md"
      msg="analyst weekly" ;;
    weekly_learning)
      group=weekly-learning; envs="TG"
      cmds=("$py research/combo_report.py" "$py research/weekly_learning.py")
      keepgoing=1
      files="research/combo_report_results.md research/weekly_learning.md"
      msg="weekly learning summary" ;;
    stocks_watcher)
      group=stocks-watcher; envs="TG ALPACA ANTHROPIC LQS TASTY"; long=1
      cmds=("$py stocks_watcher.py")
      files="stocks_watcher_state.json stocks_watcher_log.csv messages_stocks_watcher.jsonl stocks_watcher_health.json"
      msg="stocks watcher log" ;;
    momentum_shadow)
      group=momentum-shadow; envs="ALPACA"; long=1
      cmds=("$py research/momentum_shadow.py --loop"); after=("$py research/momentum_shadow.py --report")
      files="momentum_shadow_state.json momentum_shadow_log.csv research/momentum_shadow_results.md"
      msg="momentum shadow log" ;;
    preopen_shadow)
      group=preopen-shadow; envs="ALPACA TASTY"
      cmds=("$py research/preopen_shadow.py")
      files="preopen_shadow_state.json preopen_shadow_log.csv preopen_shadow_msgs.jsonl research/preopen_shadow_results.md"
      msg="preopen shadow log" ;;
    market_read)
      group=market-read; envs="TG"; gate="gate_ny_times 1005 1300"
      cmds=("$py market_read.py --all --session-only")
      msg="market read" ;;
    market_live)
      group=market-live; envs="TASTY"; long=1
      cmds=("$py market_live.py --loop")
      msg="market live" ;;
    of_rec)
      group=of-rec; envs="TASTY"; long=1   # H-CVDMATAR-FWD: تسجيل شريط صفقات ES من بث Tastytrade إلى SPXBOT_DATA/orderflow_live (لا git)
      cmds=("$py orderflow_live.py --record")
      msg="orderflow record" ;;
    gamma_map)
      group=gamma-map; envs="TG ALPACA LQ TASTY"   # GEXMAP v1: خريطة الجاما لقناة SPX (قبل الافتتاح وعند تغيّر مستوى مهم) و latest.json للوكلاء
      cmds=("$py gamma_map.py")
      msg="gamma map" ;;
    v9_tick)
      group=v9-tick; envs="TASTY"; long=1   # H-V9TICK: خروج V9 لحظياً من بث Tastytrade مقابل فحص الدقيقة (ظل، لا رسائل، لا git)
      cmds=("$py v9_tick.py --watch")
      msg="v9 tick" ;;
    v9_tick_report)
      group=v9-tick; envs=""
      cmds=("$py v9_tick.py --report")
      files="research/v9_tick_results.md"
      msg="v9 tick report" ;;
    b_exit_shadow)
      group=of-rec; envs="ALPACA"   # H-BEXITSHADOW: وقف 20% وهدف 150% على صفقات B الفعلية من 14/12 (قياس فقط)
      cmds=("$py b_tools.py --exit-shadow")
      files="research/b_exit_shadow_results.md"
      msg="B exit shadow" ;;
    spy_hist)
      group=of-rec; envs="ALPACA"   # تحديث تاريخ SPY 5د لأدوات B (backtest/similar/daytype) بعد الإغلاق
      cmds=("$py update_spy_hist.py")
      files=""
      msg="spy history" ;;
    of_eval)
      group=of-rec   # بعد الإغلاق: إشارات 15د الأمامية بتعريف cvd_matar_study حرفياً
      cmds=("$py orderflow_live.py --eval")
      files="research/cvd15_shadow_results.md"
      msg="orderflow 15m shadow" ;;
    tasty_health)
      group=tasty-health; envs="TG TASTY"
      cmds=("$py tasty_health.py")
      files="tasty_health.json"
      msg="tasty health" ;;
    news_memory)
      group=news-memory; envs="ANTHROPIC"
      cmds=("$py research/news_memory.py --collect")
      files="news_memory_log.csv news_memory_state.json"
      msg="news memory log" ;;
    news_memory_eval)
      group=news-memory
      cmds=("$py research/news_memory.py --eval")
      files="news_memory_outcomes.csv research/news_memory_results.md"
      msg="news memory outcomes" ;;
    live_watcher)
      group=live-watcher; envs="ALPACA"; long=1
      cmds=("$py research/live_watcher.py"); after=("$py research/live_watcher.py --report")
      files="live_watcher_state.json live_watcher_signals.csv live_watcher_edges.csv live_watcher_runs.csv live_watcher_health.json research/live_watcher_results.md"
      msg="live watcher log" ;;
    *) echo "unknown job: $job" >&2; return 2 ;;
  esac

  # بوت الأوامر يسحب ضغطات تيليجرام (getUpdates)؛ في الظل كان سيسرقها من نسخة GitHub، فلا يعمل.
  if [ "$mode" = shadow ] && [ "$job" = commands ]; then echo "shadow: commands skipped"; return 0; fi

  # المهام الطويلة: الكود ينتظر حتى 9:31 وينهي عند 16:00 نيويورك أو بعد 345 دقيقة، والمؤقت يعيد تشغيلها؛
  # بعد الإغلاق لا داعي لتشغيلها (كانت ستكتب نبضة فقط).
  if [ "$long" = 1 ]; then
    local hm; hm=$(TZ=America/New_York date +%H%M)
    if [ "$hm" -ge 1600 ] || [ "$hm" -lt 700 ]; then return 0; fi
  fi

  exec 9>"/run/lock/spxbot-$group.lock"
  flock -w 1800 9 || { echo "lock timeout ($group)"; return 1; }

  local log="$logdir/$job.log" t0; t0=$(date -u +%FT%TZ)
  {
    echo "=== $t0 start $job mode=$mode"
    prepare_tree "$mode" "$group" || { echo "=== git prepare failed"; return 1; }
    cd "$base/$mode/$group" || return 1

    if [ -n "$gate" ] && ! $gate; then echo "=== gate: skip"; echo "=== $(date -u +%FT%TZ) end rc=0 (gated)"; return 0; fi

    local rc=0 c
    for c in "${cmds[@]}"; do
      run_env "$mode" "$envs" "$extra_env" "$long" $c || { rc=$?; [ "$keepgoing" = 1 ] || break; }   # keepgoing=1: فشل أمر لا يوقف الباقي ولا الحفظ (rc يبقى غير صفر فيظهر في runs.csv والحارس)
    done
    if [ "$long" = 1 ]; then              # خطوة الحفظ في سير العمل: if: always()
      for c in "${after[@]}"; do run_env "$mode" "$envs" "$extra_env" "$long" $c || true; done
    fi
    if [ "$rc" = 0 ] || [ "$long" = 1 ] || [ "$keepgoing" = 1 ]; then save_files "$mode" "$msg" $files; fi
    git status --short | sed 's/^/    /'
    echo "=== $(date -u +%FT%TZ) end rc=$rc"
    echo "$t0,$(date -u +%FT%TZ),$job,$mode,$rc" >> "$logdir/runs.csv"
    return $rc
  } >> "$log" 2>&1
}

# نسخة لكل مجموعة concurrency (مثل checkout مستقل في GitHub)، مُعادة إلى origin/main قبل كل تشغيل.
prepare_tree() {
  local mode=$1 group=$2 dir=/opt/spxbot/$1/$2
  if [ ! -d "$dir/.git" ]; then
    mkdir -p "$(dirname "$dir")"
    if [ "$mode" = live ]; then
      git clone -q git@github.com:anwaralnayri1411-source/spx-bot.git "$dir" || return 1
    else
      git clone -q https://github.com/anwaralnayri1411-source/spx-bot.git "$dir" || return 1
      printf '#!/bin/sh\necho "shadow: push blocked" >&2\nexit 1\n' > "$dir/.git/hooks/pre-push"
      chmod +x "$dir/.git/hooks/pre-push"
    fi
  fi
  # GitHub يرفض اتصال SSH أحياناً لحظياً (publickey)؛ ثلاث محاولات، ثم جلب للقراءة عبر HTTPS (4/11/2026: فشل commands مرتين بذلك)
  local try
  for try in 1 2 3; do
    git -C "$dir" fetch -q origin main && break
    if [ "$try" = 3 ]; then
      echo "=== ssh fetch failed; trying https"
      git -C "$dir" fetch -q https://github.com/anwaralnayri1411-source/spx-bot.git main:refs/remotes/origin/main || return 1
      break
    fi
    sleep $((try * 5))
  done
  git -C "$dir" rebase --abort 2>/dev/null
  git -C "$dir" stash clear 2>/dev/null
  git -C "$dir" reset -q --hard && git -C "$dir" clean -fdq &&
    git -C "$dir" checkout -q -B main origin/main && git -C "$dir" reset -q --hard origin/main
}

run_env() {
  local mode=$1 envs=$2 extra=$3 long=$4; shift 4
  local -a e=(HOME="$HOME" PATH=/opt/spxbot/venv/bin:/usr/bin:/bin LANG=C.UTF-8 PYTHONUNBUFFERED=1)
  local k
  for k in $envs; do
    case $k in
      TG) [ "$mode" = live ] && e+=(TELEGRAM_TOKEN="${TELEGRAM_TOKEN:-}" TELEGRAM_CHAT_ID="${TELEGRAM_CHAT_ID:-}" TELEGRAM_EXTRA_CHAT_IDS="${TELEGRAM_EXTRA_CHAT_IDS:-}") ;;
      ALPACA) e+=(ALPACA_KEY="${ALPACA_KEY:-}" ALPACA_SECRET="${ALPACA_SECRET:-}") ;;
      ANTHROPIC) e+=(ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:-}") ;;
      TASTY) e+=(TASTY_CLIENT_SECRET="${TASTY_CLIENT_SECRET:-}" TASTY_REFRESH_TOKEN="${TASTY_REFRESH_TOKEN:-}") ;;
      DESKALPACA) [ "$mode" = live ] && e+=(DESK_ALPACA_KEY="${DESK_ALPACA_KEY:-}" DESK_ALPACA_SECRET="${DESK_ALPACA_SECRET:-}") ;;   # حساب المكتب الورقي (H-BMIRROR)
      LQ) e+=(LIVE_QUOTES_SPX="${LIVE_QUOTES_SPX:-shadow}" LIVE_BARS_SPX="${LIVE_BARS_SPX:-shadow}") ;;
      LQS) e+=(LIVE_QUOTES_STOCKS="${LIVE_QUOTES_STOCKS:-shadow}") ;;
      OKX) [ "$mode" = live ] && e+=(OKX_API_KEY="${OKX_API_KEY:-}" OKX_API_SECRET="${OKX_API_SECRET:-}" OKX_API_PASSPHRASE="${OKX_API_PASSPHRASE:-}" OKX_MODE="${OKX_MODE:-demo}" OKX_LIVE_CONFIRM="${OKX_LIVE_CONFIRM:-}" OKX_MAX_USD="${OKX_MAX_USD:-1000}" OKX_MAX_LOSS_USD="${OKX_MAX_LOSS_USD:-300}" GRID_MAX_USD="${GRID_MAX_USD:-1000}" GRID_RANGE="${GRID_RANGE:-0.10}" GRID_CELLS="${GRID_CELLS:-20}" GRID_ENABLED="${GRID_ENABLED:-1}" GRID_LIVE="${GRID_LIVE:-}" GRID_SOL_MAX_USD="${GRID_SOL_MAX_USD:-}" GRID_SOL_RANGE="${GRID_SOL_RANGE:-}" GRID_SOL_CELLS="${GRID_SOL_CELLS:-}" GRID_SOL_ENABLED="${GRID_SOL_ENABLED:-}" GRID_ETH_MAX_USD="${GRID_ETH_MAX_USD:-}" GRID_ETH_RANGE="${GRID_ETH_RANGE:-}" GRID_ETH_CELLS="${GRID_ETH_CELLS:-}" GRID_ETH_ENABLED="${GRID_ETH_ENABLED:-}") ;;   # وضع الظل بلا مفاتيح: إشارة فقط
    esac
  done
  [ -n "$extra" ] && e+=($extra)
  # المهام الطويلة تقرأ ملفات البوت من origin وتحفظ منتصف الجلسة حين GITHUB_ACTIONS=true؛ في الظل الدفع محجوب.
  [ "$long" = 1 ] && e+=(GITHUB_ACTIONS=true)
  [ "$mode" = shadow ] && e+=(GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND=false)
  echo "--- $(date -u +%T) $*"
  env -i "${e[@]}" "$@"
}

gate_open_positions() {
  python3 -c "import json;d=json.load(open('spx_positions.json'));print('true' if any(p.get('status') in ('open','tp') for p in d.get('positions',[])) else 'false')" 2>/dev/null | grep -q true
}

gate_signal_today() {
  python3 - "$1" <<'EOF' 2>/dev/null | grep -q true
import json, sys, datetime, zoneinfo
today = datetime.datetime.now(zoneinfo.ZoneInfo("America/New_York")).date().isoformat()
try:
    pos = json.load(open("spx_positions.json")).get("positions", [])
except Exception:
    pos = []
try:
    st = json.load(open(sys.argv[1]))
except Exception:
    st = {}
sig = any(p.get("sym") in ("SPX", "SPY") and p.get("exp") == today for p in pos)
print("true" if sig or st.get("items") else "false")
EOF
}

# يمر فقط إن كان وقت نيويورك ضمن 10 دقائق بعد أحد الأوقات (HHMM)؛ المؤقت يضع موعدين لكل وقت (صيفي/شتوي).
gate_ny_times() {
  local hm t; hm=$((10#$(TZ=America/New_York date +%H%M)))
  for t in "$@"; do t=$((10#$t)); [ "$hm" -ge "$t" ] && [ "$hm" -lt $((t + 10)) ] && return 0; done
  return 1
}

gate_until() { [[ ! "$(TZ=America/New_York date +%F)" > "$1" ]]; }

save_files() {
  local mode=$1 msg=$2 f; shift 2
  for f in $@; do git add "$f" 2>/dev/null || true; done
  git diff --cached --quiet && return 0
  if [ "$mode" != live ]; then echo "=== shadow: would commit \"$msg\": $(git diff --cached --name-only | tr '\n' ' ')"; return 0; fi
  git -c user.name=spx-bot-server -c user.email=bot@users.noreply.github.com commit -q -m "$msg" || return 0
  local i
  for i in 1 2 3 4 5; do
    # --autostash: ملف متتبَّع عدّله الكود ولا تحفظه هذه المهمة (مثل data_gaps_stocks_log.csv في مراقب الشركات)
    # كان يمنع pull --rebase فيضيع حفظ التشغيل كله؛ يبقى ذلك الملف خارج الالتزام والتشغيل التالي يبدأ نظيفاً
    if git pull -q --rebase --autostash origin main; then git push -q origin HEAD:main && return 0; else git rebase --abort 2>/dev/null; fi
    sleep 5
  done
  echo "=== push failed"
  return 1
}

main "$@"
exit $?
