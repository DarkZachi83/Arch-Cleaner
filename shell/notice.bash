# Arch Cleaner: raz dziennie pokazuje gotowe powiadomienie w pierwszej konsoli.
# Tylko czyta plik z dysku (bez sieci i podprocesow), wiec nie opoznia startu.
if [[ $- == *i* && -t 1 ]]; then
  __arch_cleaner_notice() {
    local dir="${XDG_CACHE_HOME:-$HOME/.cache}/arch-cleaner" today shown='' text=''
    [[ -s $dir/notice ]] || return 0
    printf -v today '%(%Y-%m-%d)T' -1
    [[ -r $dir/shown ]] && shown="$(<"$dir/shown")"
    [[ $shown == "$today" ]] && return 0
    text="$(<"$dir/notice")"
    printf '\e[1;34mArch:\e[0m %s\n' "$text"
    printf '%s\n' "$today" 2>/dev/null >| "$dir/shown"
    return 0
  }
  __arch_cleaner_notice
  unset -f __arch_cleaner_notice
fi
