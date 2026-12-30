#!/usr/bin/env bash
# Nahraje změny do krovak1/onedrive-pcloud-klient, do větve, ve které zrovna jste.
#   ./"nahraj na git.sh"  nebo  ./"nahraj na git.sh" "popis změn"
set -e
cd "$(dirname "$0")/.."
REPO="krovak1/onedrive-pcloud-klient"
if [ ! -d .git ]; then
  # složka rozbalená ze zipu: napojit na historii na GitHubu a nic přitom nepřepsat
  command -v gh >/dev/null && { gh auth status >/dev/null 2>&1 || gh auth login -w -p https; gh auth setup-git >/dev/null 2>&1 || true; }
  git init -q; git remote add origin "https://github.com/$REPO.git"
  git fetch -q origin; B=main; git ls-tree -r --name-only origin/main | grep -q '^android/app/build.gradle.kts$' || { git rev-parse -q --verify origin/android >/dev/null && B=android; }
  git symbolic-ref HEAD "refs/heads/$B"; git reset -q "origin/$B"
fi
VER=$(grep -m1 versionName android/app/build.gradle.kts | sed -E 's/.*"(.+)".*/\1/')
git add android .github/workflows/android.yml
git commit -qm "${1:-Android $VER, $(date '+%Y-%m-%d %H:%M')}" && echo "✓ Změny uložené" || echo "(žádné nové změny)"
B=$(git rev-parse --abbrev-ref HEAD)
git push -u origin "$B" || { echo "→ Na GitHubu je něco nového, stahuji…"; git pull --rebase origin "$B"; git push -u origin "$B"; }
echo "✓ Nahráno: https://github.com/$REPO/tree/$B"
