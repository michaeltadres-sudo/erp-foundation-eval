# shellcheck shell=bash
# TRIAL-HOST (review of f2c11d2, M1): sourced (bash) by set_owner_password.sh and set_cashier_password.sh, in the repository folder. Holds no secret.
# The one-time page runs as its own user (paris-fp), which reaches the two password tools only through its sudo rule (as ubuntu). The page's own
# folder (/var/lib/paris-trial/fp) belongs to paris-fp, so nothing in it can decide whose turn it is. What decides:
#   /var/lib/paris-trial/fp-turn/turn   written by fp_open.sh as ROOT in a root-only folder (paris-fp cannot change, remove or touch it):
#                                       line 1 owner|cashier, line 2 the opening id (sha256 of the link's random part), line 3 the opening time (epoch)
#   /var/lib/paris-trial/fp-used/       ubuntu's (paris-fp cannot write there): owner-<id> / cashier-<id> once that opening was used, owner once the
#                                       owner's password was set through the page (removed by a rebuild or a lab reset, so root may open it again)
#   /home/ubuntu/paris/lab_state/owner_locked   ubuntu's, written by trial_up.sh when the copy is locked (again after a --rebuild)
# When the caller is the page's user (SUDO_USER=paris-fp, set by sudo itself), a tool runs only when that turn names it, is younger than 24 hours,
# was made AFTER the copy was last locked (review 25 Dec, N2: a turn from before a --rebuild is no turn), names the opening the page's open file
# shows (read by the same rule as service.py), and was not used yet.
# Review 25 Dec, N1: the opening is CLAIMED (its used mark written, and for the owner also `owner`) after the password passed the tool's own checks
# and before the program is reached (fp_claim). The claim is taken back (fp_release) only when the run ends cleanly without a change: the program
# is not running, or the program itself answered FAILED. A run killed or cut off at any point after the claim leaves the opening used: a
# second save through the same link is refused, and root opens the page again on purpose if needed.
# Anyone else (the server's own admin path: paris-password over SSH as ubuntu; the Owner Lab) is not limited by it.

fp_guard_init() {
  FPD=/var/lib/paris-trial/fp; FPT=/var/lib/paris-trial/fp-turn; FPU=/var/lib/paris-trial/fp-used; FP_TURN_UID_WANT=0
  FPL=/home/ubuntu/paris/lab_state/owner_locked
  if [ "$(id -un)" != ubuntu ]; then        # other folders only for the tests: on the server the tools run as ubuntu, and sudo passes none of these on
    FPD=${FP_DIR:-$FPD}; FPT=${FP_TURN_DIR:-$FPT}; FPU=${FP_USED_DIR:-$FPU}; FP_TURN_UID_WANT=${FP_TURN_UID:-0}; FPL=${FP_LOCKED_MARK:-$FPL}
  fi
}

_fp_trim() { sed 's/^[[:space:]]*//;s/[[:space:]]*$//'; }

# whose page the open file names, by the same rule as service.py target(): no later line = owner; exactly one later line "cashier" = cashier
fp_open_target() {
  local f="$FPD/first-password-open" rest
  [ -f "$f" ] || return 1
  rest=$(tail -n +2 "$f" | _fp_trim | grep -v '^$')
  case "$rest" in
    "") echo owner;;
    cashier) echo cashier;;
    *) return 1;;
  esac
}

# the link's random part (first line), by the same rule as service.py page_path()
fp_open_token() {
  local t
  t=$(head -n 1 "$FPD/first-password-open" 2>/dev/null | _fp_trim)
  [[ "$t" =~ ^[A-Za-z0-9_-]{20,}$ ]] || return 1
  printf '%s' "$t"
}

_fp_not_writable_by_others() {      # $1 a path: not a link, owned by uid $2, no write bit for group or others
  [ -e "$1" ] && [ ! -L "$1" ] || return 1
  [ "$(stat -c %u "$1")" = "$2" ] || return 1
  local m; m=$(stat -c %a "$1")
  (( (8#$m & 8#022) == 0 ))
}

# prints the opening id when root's turn is for $1 now, else fails
fp_page_turn() {
  local who=$1 tf="$FPT/turn" l1="" l2="" l3="" now tok locked
  _fp_not_writable_by_others "$FPT" "$FP_TURN_UID_WANT" && [ -d "$FPT" ] || return 1
  _fp_not_writable_by_others "$tf" "$FP_TURN_UID_WANT" && [ -f "$tf" ] || return 1
  { IFS= read -r l1; IFS= read -r l2; IFS= read -r l3; } < "$tf"
  [ "$l1" = "$who" ] && [[ "$l2" =~ ^[0-9a-f]{64}$ ]] && [[ "$l3" =~ ^[0-9]{1,12}$ ]] || return 1
  now=$(date +%s)
  [ "$l3" -le $((now + 60)) ] && [ $((now - l3)) -lt 86400 ] || return 1
  # N2: only a turn made after the copy was last locked (a --rebuild writes the mark anew); no mark, or a link in its place, is no turn
  [ -f "$FPL" ] && [ ! -L "$FPL" ] || return 1
  locked=$(stat -c %Y "$FPL") && [[ "$locked" =~ ^[0-9]+$ ]] && [ "$l3" -gt "$locked" ] || return 1
  [ "$(fp_open_target)" = "$who" ] || return 1
  tok=$(fp_open_token) || return 1
  [ "$(printf '%s' "$tok" | sha256sum | cut -d' ' -f1)" = "$l2" ] || return 1
  printf '%s' "$l2"
}

# fp_guard owner|cashier: exits 2 (REFUSED) when the page's user is not allowed now; holds a lock until the tool ends (one use at a time)
fp_guard() {
  local who=$1 id um
  fp_guard_init
  FP_USED_MARK=""
  [ "${SUDO_USER:-}" = paris-fp ] || return 0
  id=$(fp_page_turn "$who") || { echo "REFUSED: it is not the $who page's turn (no $who page opened by the server's root for this link, or older than 24 hours)"; exit 2; }
  _fp_not_writable_by_others "$FPU" "$(id -u)" && [ -d "$FPU" ] || { echo "REFUSED: the folder of used openings is not this tool's own"; exit 2; }
  um=$(umask); umask 077
  exec 6>>"$FPU/.lock" || { umask "$um"; echo "REFUSED: no lock"; exit 2; }
  umask "$um"
  flock -w 60 6 || { echo "REFUSED: another save is still running"; exit 2; }
  if [ "$who" = owner ]; then
    if [ -e "$FPD/password-set" ] || [ -e "$FPU/owner" ]; then echo "REFUSED: the owner's password was already set through the page"; exit 2; fi
  fi
  FP_USED_MARK="$FPU/$who-$id"
  [ ! -e "$FP_USED_MARK" ] || { echo "REFUSED: this opening of the $who page was already used"; exit 2; }
  return 0
}

# N1, before the program is reached (the lock is still held): the opening counts as used from here on; a claim that cannot be written refuses
fp_claim() {
  [ -n "${FP_USED_MARK:-}" ] || return 0
  ( umask 022; : > "$FP_USED_MARK" && { [ "$1" != owner ] || : > "$FPU/owner"; } ) 2>/dev/null \
    || { echo "REFUSED: this opening could not be marked as used, so the password is not sent"; exit 2; }
  return 0
}

# N1: only when the run ends cleanly with nothing changed (the program is not running, or it answered FAILED): the opening may be tried again
fp_release() {
  [ -n "${FP_USED_MARK:-}" ] || return 0
  rm -f "$FP_USED_MARK"
  [ "$1" != owner ] || rm -f "$FPU/owner"
  return 0
}

# after DONE: the opening stays used (and, for the owner, his page stays closed until a rebuild or a lab reset); the claim already wrote both
fp_mark_used() {
  [ -n "${FP_USED_MARK:-}" ] || return 0
  ( umask 022; : > "$FP_USED_MARK" && { [ "$1" != owner ] || : > "$FPU/owner"; } ) 2>/dev/null \
    || echo "NOTE: the used mark could not be written"
  return 0
}
