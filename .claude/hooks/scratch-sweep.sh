#!/bin/sh
# Runs when a Claude session starts. Once a week, lists working Markdown files untouched for 7 days, so that session
# moves their decisions into ADRs and retires them. Prints nothing otherwise. Reads names and dates only; changes no file but its stamp.
cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null || exit 0
[ -d .scratch ] || exit 0
stamp=.scratch/.last-sweep
[ -n "$(find "$stamp" -mtime -7 2>/dev/null)" ] && exit 0
old=$({ find .scratch -name '*.md' -mtime +6
        find docs -maxdepth 1 \( -name '*-grill.md' -o -name '*-plan.md' -o -name '*-review.md' \) -mtime +6
      } 2>/dev/null | sort)
[ -n "$old" ] || exit 0
# Ask again tomorrow unless the sweep is finished, and don't ask every session that starts today.
touch -t "$(date -v-6d +%Y%m%d%H%M)" "$stamp"
echo "A sweep of old working files is due. Follow ~/.claude/docs/scratch-sweep.md, after the user's own request."
echo "Files untouched for 7 days or more:"
echo "$old"
echo "When every file is retired or deliberately kept, run: touch $PWD/$stamp"
