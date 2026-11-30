#!/bin/bash
# ضغط مستودعات git في مجلدات المهام كل ليلة (27–30/11/2026: الكائنات الحرة تراكمت ~0.6 جيجا لكل مجلد في 3 أيام).
# يأخذ قفل مجموعة المهمة نفسه (spxbot-<المجموعة>.lock) فلا يضغط مجلداً تعمل فيه مهمة الآن. يُشغَّل بصلاحية spxbot.
set -uo pipefail
before=$(df --output=pcent / | tail -1 | tr -d ' %')
n=0 skipped=""
for dir in /opt/spxbot/repo/ /opt/spxbot/live/*/ /opt/spxbot/shadow/*/; do
  [ -d "$dir/.git" ] || continue
  name=$(basename "$dir")
  [ "$dir" = /opt/spxbot/repo/ ] && name=code   # المستودع الرئيسي: قفل الكود الذي يأخذه كل git pull (30/11/2026)
  (
    exec 9>"/run/lock/spxbot-$name.lock"
    flock -w 600 9 || exit 3
    git -C "$dir" gc -q --prune=now
  )
  case $? in 0) n=$((n + 1)) ;; *) skipped="$skipped $name" ;; esac
done
after=$(df --output=pcent / | tail -1 | tr -d ' %')
echo "$(date -u +%FT%TZ) git gc: $n مجلد، القرص ${before}% ← ${after}%${skipped:+، تُرك:$skipped}"
